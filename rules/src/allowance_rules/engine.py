from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from types import MappingProxyType

from .clock import to_utc
from .model import WAITING, Decision, Event, Outcome, Policy, Reason, Record, Request, Result, State, Status, Submit
from .money import euro

TTL = timedelta(minutes=10)
STATUS_FOR: Mapping[Outcome, Status] = MappingProxyType(
    {Outcome.ALLOW: Status.APPROVED, Outcome.ASK: Status.PENDING, Outcome.DENY: Status.DENIED}
)
UNKNOWN = "This agent is not on your list."


def decide(policy: Policy, state: State, request: Request, now: datetime) -> Decision:
    now = to_utc(now)
    first = _find(state, request.agent_id, request.idempotency_key)
    if first is not None:
        return replace(first.decision, repeat=True)
    agent = policy.agent(request.agent_id)
    if agent is None:
        return Decision(Outcome.DENY, (Reason("UNKNOWN_AGENT", UNKNOWN),), 0)
    amount = request.monthly_cents
    line = f"the {euro(agent.ask_above_cents)} you set for asking first"
    if amount > agent.ask_above_cents:
        why = f"{euro(amount)} a month is over {line}, so it waits for your yes."
        return Decision(Outcome.ASK, (Reason("ASK_ABOVE", why),), amount)
    under = "under" if amount < agent.ask_above_cents else "not over"
    why = f"{euro(amount)} a month is {under} {line}, and within {agent.name}'s limits."
    return Decision(Outcome.ALLOW, (Reason("WITHIN_ALLOWANCE", why),), amount)


def apply_event(policy: Policy, state: State, event: Event, now: datetime) -> Result:
    now = to_utc(now)
    if isinstance(event, Submit):
        return _submit(policy, state, event, now)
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


def _find(state: State, agent_id: str, key: str) -> Record | None:
    return next(
        (r for r in state.records.values() if (r.request.agent_id, r.request.idempotency_key) == (agent_id, key)), None
    )


def _no(state: State, code: str, message: str) -> Result:
    return Result(state, False, Reason(code, message))


def _put(state: State, record: Record) -> State:
    return replace(state, records={**state.records, record.request_id: record})
