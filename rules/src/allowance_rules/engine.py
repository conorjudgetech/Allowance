from collections.abc import Iterable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from types import MappingProxyType
from typing import NamedTuple

from .clock import to_utc
from .model import (
    DEFAULT_LEASE,
    HOLDING,
    WAITING,
    AgentPolicy,
    Approve,
    Cancel,
    Created,
    Decision,
    Decline,
    Event,
    Failed,
    Freeze,
    Keep,
    Outcome,
    Pause,
    Policy,
    Reason,
    Record,
    Released,
    Request,
    Result,
    Resume,
    State,
    Status,
    Submit,
    Unfreeze,
)
from .money import euro

CURRENCY = "EUR"
TTL = timedelta(minutes=10)
STATUS_FOR: Mapping[Outcome, Status] = MappingProxyType(
    {Outcome.ALLOW: Status.APPROVED, Outcome.ASK: Status.PENDING, Outcome.DENY: Status.DENIED}
)
UNKNOWN = "This agent is not on your list."
NO_CURRENCY = "Prices must be in euro; this ask gave no currency."
KIND_WORDS: Mapping[str, str] = MappingProxyType({"server": "servers", "database": "databases", "gpu": "GPU machines"})


class Usage(NamedTuple):
    running_cents: int
    waiting_cents: int


def usage(state: State, now: datetime, agent_id: str | None = None) -> Usage:
    state = _expire(state, to_utc(now))
    running = waiting = 0
    for r in state.records.values():
        if agent_id in (None, r.request.agent_id):
            if r.status is Status.CREATED:
                running += r.terms.monthly_cents
            elif r.status in WAITING:
                waiting += r.terms.monthly_cents
    return Usage(running, waiting)


def room(policy: Policy, state: State, agent_id: str, now: datetime) -> int:
    agent = policy.agent(agent_id)
    if agent is None:
        return 0
    state = _expire(state, to_utc(now))
    own = agent.monthly_limit_cents - _holding(state, agent_id)
    return max(0, min(own, policy.monthly_cap_cents - _holding(state)))


def decide(policy: Policy, state: State, request: Request, now: datetime) -> Decision:
    now = to_utc(now)
    first = _find(state, request.agent_id, request.idempotency_key)
    if first is not None:
        return replace(first.decision, repeat=True)
    agent = policy.agent(request.agent_id)
    if agent is None:
        return Decision(Outcome.DENY, (Reason("UNKNOWN_AGENT", UNKNOWN),), 0)
    state = _expire(state, now)
    refusals = _refusals(policy, agent, state, request, now) + _asking_too_much(agent, state, request, now)
    amount = request.monthly_cents
    if refusals:
        return Decision(Outcome.DENY, tuple(refusals), 0)
    line = f"the {euro(agent.ask_above_cents)} you set for asking first"
    if amount > agent.ask_above_cents:
        why = f"{euro(amount)} a month is over {line}, so it waits for your yes."
        return Decision(Outcome.ASK, (Reason("ASK_ABOVE", why),), amount)
    under = "under" if amount < agent.ask_above_cents else "not over"
    why = f"{euro(amount)} a month is {under} {line}, and within {agent.name}'s limits."
    return Decision(Outcome.ALLOW, (Reason("WITHIN_ALLOWANCE", why),), amount)


def similar_asks(state: State, agent: AgentPolicy, kind: str, size: str, now: datetime) -> int:
    since = to_utc(now) - agent.loop_window
    return sum(
        1
        for r in state.records.values()
        if r.request.agent_id == agent.agent_id
        and (r.request.kind, r.request.size) == (kind, size)
        and since < r.created_at <= to_utc(now)
    )


def apply_event(policy: Policy, state: State, event: Event, now: datetime) -> Result:
    now = to_utc(now)
    if isinstance(event, Submit):
        return _submit(policy, state, event, now)
    state = _expire(state, now)
    if isinstance(event, Freeze | Unfreeze):
        return Result(replace(state, frozen=isinstance(event, Freeze)), True)
    if isinstance(event, Pause | Resume):
        if policy.agent(event.agent_id) is None:
            return _no(state, "UNKNOWN_AGENT", UNKNOWN)
        on = isinstance(event, Pause)
        paused = state.paused | {event.agent_id} if on else state.paused - {event.agent_id}
        return Result(replace(state, paused=frozenset(paused)), True)
    record = state.records.get(event.request_id)
    if record is None:
        return _no(state, "UNKNOWN_REQUEST", f"There is no request {event.request_id}.")
    status = record.status
    match event:
        case Approve(_, size, cents):
            if state.frozen:
                return _no(state, "FROZEN", "Everything is stopped. Restart before approving.")
            if status is Status.EXPIRED:
                return _no(state, "EXPIRED", "This request expired before it was approved. Nothing was created.")
            if status is not Status.PENDING:
                return _no(state, "NOT_PENDING", f"This request is {status.lower()}, not waiting for you.")
            asked = record.request
            if size is not None or cents is not None:
                if size is None or type(cents) is not int or not 0 < cents < asked.monthly_cents:
                    limit = euro(asked.monthly_cents)
                    return _no(
                        state,
                        "NOT_SMALLER",
                        f"Only a smaller size can be approved instead, for less than {limit} a month.",
                    )
                record = replace(record, approved=replace(asked, size=size, monthly_cents=cents))
            if (no := _no_longer(policy, state, record, now)) is not None:
                return Result(state, False, no)
            return _ok(state, replace(record, status=Status.APPROVED, expires_at=now + TTL))
        case Created(_, kind, size, region, amount):
            if state.frozen:
                return _no(state, "FROZEN", "Everything is stopped. Nothing can be created.")
            if status is Status.EXPIRED:
                return _no(state, "EXPIRED", "This request expired before it was created. Delete what was made.")
            if status is not Status.APPROVED:
                return _no(
                    state, "NOT_APPROVED", f"Only an approved request can be created; this one is {status.lower()}."
                )
            r = record.terms
            if (kind, size, region, amount) != (r.kind, r.size, r.region, r.monthly_cents):
                made, approved = _terms(kind, size, region, amount), _terms(r.kind, r.size, r.region, r.monthly_cents)
                return _no(
                    state, "CREATE_MISMATCH", f"What was created ({made}) is not what was approved ({approved})."
                )
            if (no := _no_longer(policy, state, record, now)) is not None:
                return Result(state, False, no)
            lease_until = now + _lease(policy, r.agent_id)
            return _ok(state, replace(record, status=Status.CREATED, expires_at=None, lease_until=lease_until))
        case Failed():
            if status is not Status.APPROVED:
                return _no(
                    state, "NOT_APPROVED", f"Only a request being created can fail; this one is {status.lower()}."
                )
            return _ok(state, replace(record, status=Status.FAILED, expires_at=None))
        case Released():
            if status is not Status.CREATED:
                return _no(
                    state, "NOT_RUNNING", f"Only a running resource can be released; this one is {status.lower()}."
                )
            return _ok(state, replace(record, status=Status.RELEASED, lease_until=None))
        case Keep():
            if state.frozen:
                return _no(state, "FROZEN", "Everything is stopped. Restart before keeping anything.")
            if status is not Status.CREATED:
                return _no(state, "NOT_RUNNING", f"Only a running resource can be kept; this one is {status.lower()}.")
            return _ok(state, replace(record, lease_until=now + _lease(policy, record.request.agent_id)))
        case Decline() | Cancel():
            to, allowed = (
                (Status.DECLINED, {Status.PENDING}) if isinstance(event, Decline) else (Status.CANCELLED, WAITING)
            )
            if status not in allowed:
                return _no(state, "NOT_ALLOWED_NOW", f"This request is already {status.lower()}.")
            return _ok(state, replace(record, status=to, expires_at=None))
    raise TypeError(f"not an event: {event!r}")  # pragma: no cover  # pragma: no mutate


def _submit(policy: Policy, state: State, event: Submit, now: datetime) -> Result:
    d = decide(policy, state, event.request, now)
    if d.repeat:
        return Result(state, True, decision=d)
    state, rid = _expire(state, now), event.request_id
    if rid in state.records:
        return _no(state, "DUPLICATE_ID", f"The request id {rid} is already used.")
    d = replace(d, request_id=rid)
    status = STATUS_FOR[d.outcome]
    expires = None if status is Status.DENIED else now + TTL
    return Result(_put(state, Record(rid, event.request, d, status, now, expires)), True, decision=d)


def _expire(state: State, now: datetime) -> State:
    late = {
        rid: replace(r, status=Status.EXPIRED, expires_at=None)
        for rid, r in state.records.items()
        if r.status in WAITING and r.expires_at is not None and now >= r.expires_at
    }
    return replace(state, records={**state.records, **late})


def _holding(state: State, agent_id: str | None = None) -> int:
    return sum(
        r.terms.monthly_cents
        for r in state.records.values()
        if r.status in HOLDING and agent_id in (None, r.request.agent_id)
    )


def _find(state: State, agent_id: str, key: str) -> Record | None:
    return next(
        (r for r in state.records.values() if (r.request.agent_id, r.request.idempotency_key) == (agent_id, key)), None
    )


def _terms(kind: str, size: str, region: str, amount: int) -> str:
    return f"{kind} {size} in {region} at {euro(amount)} a month"


def _no(state: State, code: str, message: str) -> Result:
    return Result(state, False, Reason(code, message))


def _ok(state: State, record: Record) -> Result:
    return Result(_put(state, record), True)


def _put(state: State, record: Record) -> State:
    return replace(state, records={**state.records, record.request_id: record})


def _no_longer(policy: Policy, state: State, record: Record, now: datetime) -> Reason | None:
    request = record.terms
    agent = policy.agent(request.agent_id)
    if agent is None:
        return Reason("UNKNOWN_AGENT", UNKNOWN)
    others = replace(state, records={k: v for k, v in state.records.items() if k != record.request_id})
    no = _refusals(policy, agent, others, request, now)
    if no:
        return no[0]
    amount, ask = request.monthly_cents, agent.ask_above_cents
    if record.decision.outcome is Outcome.ALLOW and amount > ask:
        why = f"{euro(amount)} a month is now over the {euro(ask)} you set for asking first"
        return Reason("ASK_ABOVE", f"{why}, so {agent.name} must ask again for your yes.")
    return None


def _refusals(policy: Policy, agent: AgentPolicy, state: State, request: Request, now: datetime) -> list[Reason]:
    amount, no = request.monthly_cents, []
    if state.frozen:
        no.append(Reason("FROZEN", "Every agent is stopped. Nothing can be created until you restart."))
    if agent.agent_id in state.paused:
        no.append(Reason("AGENT_PAUSED", f"{agent.name} is paused until you resume it."))
    if agent.valid_until is not None and now >= agent.valid_until:
        no.append(Reason("AGENT_EXPIRED", f"{agent.name}'s allowance has ended. Renew it to let it ask again."))
    if request.currency != CURRENCY:
        no.append(
            Reason("CURRENCY", f"Prices must be in euro, not {request.currency}." if request.currency else NO_CURRENCY)
        )
    whole = type(amount) is int
    if not whole:
        no.append(Reason("BAD_AMOUNT", "The price must be a whole number of cents, at least one."))
    elif amount <= 0:
        no.append(Reason("BAD_AMOUNT", "The price must be at least one cent."))
    if request.kind not in agent.kinds:
        allowed = listed(KIND_WORDS[k] for k in agent.kinds) or "nothing"
        what = KIND_WORDS.get(request.kind, request.kind)
        no.append(
            Reason(
                "KIND_NOT_ALLOWED", f"{what[:1].upper() + what[1:]} are not on {agent.name}'s list (only {allowed})."
            )
        )
    if whole and amount > agent.per_resource_limit_cents:
        limit = euro(agent.per_resource_limit_cents)
        no.append(Reason("OVER_PER_RESOURCE", f"{euro(amount)} a month is over the {limit} limit for any one thing."))
    if whole:
        left = max(0, agent.monthly_limit_cents - _holding(state, agent.agent_id))
        if amount > left:
            limit = euro(agent.monthly_limit_cents)
            why = f"{euro(amount)} a month is more than the {euro(left)} left of {agent.name}'s {limit} a month."
            no.append(Reason("OVER_AGENT_LIMIT", why))
        left = max(0, policy.monthly_cap_cents - _holding(state))
        if amount > left:
            cap = euro(policy.monthly_cap_cents)
            why = f"{euro(amount)} a month is more than the {euro(left)} left under your {cap} cap for all agents."
            no.append(Reason("OVER_OWNER_CAP", why))
    return no


def _asking_too_much(agent: AgentPolicy, state: State, request: Request, now: datetime) -> list[Reason]:
    no = []
    since = now - timedelta(hours=1)
    recent = sum(
        1 for r in state.records.values() if r.request.agent_id == agent.agent_id and since < r.created_at <= now
    )
    if recent >= agent.max_per_hour:
        no.append(Reason("RATE_LIMIT", f"{agent.name} may ask at most {count(agent.max_per_hour, 'time')} an hour."))
    earlier = similar_asks(state, agent, request.kind, request.size, now)
    if earlier + 1 >= agent.loop_limit:
        minutes = agent.loop_window // timedelta(minutes=1)
        why = (
            f"{agent.name} has asked for this {request.size} {earlier + 1} times in {count(minutes, 'minute')}. "
            "It looks stuck in a loop, so it is paused."
        )
        no.append(Reason("LOOP", why))
    return no


def _lease(policy: Policy, agent_id: str) -> timedelta:
    agent = policy.agent(agent_id)
    return agent.lease if agent is not None else DEFAULT_LEASE


def count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def listed(words: Iterable[str]) -> str:
    *rest, last = sorted(words) or [""]
    return f"{', '.join(rest)} and {last}" if rest else last
