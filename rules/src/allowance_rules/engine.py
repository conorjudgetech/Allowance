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
UNKNOWN = "Unknown agent."
NO_CURRENCY = "Prices must be in euro."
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
    if amount > agent.ask_above_cents:
        why = f"Requests over {euro(agent.ask_above_cents)} a month need your approval."
        return Decision(Outcome.ASK, (Reason("ASK_ABOVE", why),), amount)
    why = f"{euro(amount)} a month is within the limits."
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
        return _no(state, "UNKNOWN_REQUEST", f"Request {event.request_id} not found.")
    status = record.status
    match event:
        case Approve(_, size, cents):
            if state.frozen:
                return _no(state, "FROZEN", "All agents are stopped.")
            if status is Status.EXPIRED:
                return _no(state, "EXPIRED", "This request has expired.")
            if status is not Status.PENDING:
                return _no(state, "NOT_PENDING", f"This request is already {status.lower()}.")
            asked = record.request
            if size is not None or cents is not None:
                if size is None or type(cents) is not int or not 0 < cents < asked.monthly_cents:
                    limit = euro(asked.monthly_cents)
                    return _no(state, "NOT_SMALLER", f"Choose a smaller size, under {limit} a month.")
                record = replace(record, approved=replace(asked, size=size, monthly_cents=cents))
            if (no := _no_longer(policy, state, record, now)) is not None:
                return Result(state, False, no)
            return _ok(state, replace(record, status=Status.APPROVED, expires_at=now + TTL))
        case Created(_, kind, size, region, amount):
            if state.frozen:
                return _no(state, "FROZEN", "All agents are stopped.")
            if status is Status.EXPIRED:
                return _no(state, "EXPIRED", "This request has expired.")
            if status is not Status.APPROVED:
                return _no(state, "NOT_APPROVED", "This request is not approved.")
            r = record.terms
            if (kind, size, region, amount) != (r.kind, r.size, r.region, r.monthly_cents):
                made, approved = _terms(kind, size, region, amount), _terms(r.kind, r.size, r.region, r.monthly_cents)
                return _no(state, "CREATE_MISMATCH", f"Created {made}, not the approved {approved}.")
            if (no := _no_longer(policy, state, record, now)) is not None:
                return Result(state, False, no)
            lease_until = now + _lease(policy, r.agent_id)
            return _ok(state, replace(record, status=Status.CREATED, expires_at=None, lease_until=lease_until))
        case Failed():
            if status is not Status.APPROVED:
                return _no(state, "NOT_APPROVED", "This request is not being created.")
            return _ok(state, replace(record, status=Status.FAILED, expires_at=None))
        case Released():
            if status is not Status.CREATED:
                return _no(state, "NOT_RUNNING", "This resource is not running.")
            return _ok(state, replace(record, status=Status.RELEASED, lease_until=None))
        case Keep():
            if state.frozen:
                return _no(state, "FROZEN", "All agents are stopped.")
            if status is not Status.CREATED:
                return _no(state, "NOT_RUNNING", "This resource is not running.")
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
        return _no(state, "DUPLICATE_ID", f"Request ID {rid} is already used.")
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
        return Reason("ASK_ABOVE", f"Requests over {euro(ask)} a month now need your approval.")
    return None


def _refusals(policy: Policy, agent: AgentPolicy, state: State, request: Request, now: datetime) -> list[Reason]:
    amount, no = request.monthly_cents, []
    if state.frozen:
        no.append(Reason("FROZEN", "All agents are stopped."))
    if agent.agent_id in state.paused:
        no.append(Reason("AGENT_PAUSED", f"{agent.name} is paused."))
    if agent.valid_until is not None and now >= agent.valid_until:
        no.append(Reason("AGENT_EXPIRED", f"{agent.name}'s rules have expired."))
    if request.currency != CURRENCY:
        no.append(
            Reason("CURRENCY", f"Prices must be in euro, not {request.currency}." if request.currency else NO_CURRENCY)
        )
    whole = type(amount) is int
    if not whole:
        no.append(Reason("BAD_AMOUNT", "The price must be a whole number of cents."))
    elif amount <= 0:
        no.append(Reason("BAD_AMOUNT", "The price must be at least 1 cent."))
    if request.kind not in agent.kinds:
        what = KIND_WORDS.get(request.kind, request.kind)
        no.append(Reason("KIND_NOT_ALLOWED", f"{what[:1].upper() + what[1:]} are not allowed for {agent.name}."))
    if whole and amount > agent.per_resource_limit_cents:
        limit = euro(agent.per_resource_limit_cents)
        no.append(Reason("OVER_PER_RESOURCE", f"{euro(amount)} a month is over the {limit} limit per resource."))
    if whole:
        left = max(0, agent.monthly_limit_cents - _holding(state, agent.agent_id))
        if amount > left:
            limit = euro(agent.monthly_limit_cents)
            why = f"Over {agent.name}'s monthly limit: {euro(left)} of {limit} left."
            no.append(Reason("OVER_AGENT_LIMIT", why))
        left = max(0, policy.monthly_cap_cents - _holding(state))
        if amount > left:
            cap = euro(policy.monthly_cap_cents)
            why = f"Over your monthly cap: {euro(left)} of {cap} left."
            no.append(Reason("OVER_OWNER_CAP", why))
    return no


def _asking_too_much(agent: AgentPolicy, state: State, request: Request, now: datetime) -> list[Reason]:
    no = []
    since = now - timedelta(hours=1)
    recent = sum(
        1 for r in state.records.values() if r.request.agent_id == agent.agent_id and since < r.created_at <= now
    )
    if recent >= agent.max_per_hour:
        no.append(Reason("RATE_LIMIT", f"Limit reached: {count(agent.max_per_hour, 'request')} an hour."))
    earlier = similar_asks(state, agent, request.kind, request.size, now)
    if earlier + 1 >= agent.loop_limit:
        no.append(Reason("LOOP", "Paused: it kept asking for the same thing."))
    return no


def _lease(policy: Policy, agent_id: str) -> timedelta:
    agent = policy.agent(agent_id)
    return agent.lease if agent is not None else DEFAULT_LEASE


def count(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def listed(words: Iterable[str]) -> str:
    *rest, last = sorted(words) or [""]
    return f"{', '.join(rest)} and {last}" if rest else last
