from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Protocol
from uuid import UUID

from allowance_rules import (
    WAITING,
    AgentPolicy,
    Decision,
    Event,
    Outcome,
    Policy,
    Reason,
    Record,
    Request,
    State,
    Status,
    apply_event,
    decide,
    room,
)
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from . import models as m
from .errors import Refusal

LOOK_BACK = timedelta(hours=1)


class Rules(Protocol):
    @property
    def monthly_limit_cents(self) -> int: ...
    @property
    def per_resource_limit_cents(self) -> int: ...
    @property
    def ask_above_cents(self) -> int: ...
    @property
    def kinds(self) -> Sequence[str]: ...
    @property
    def max_per_hour(self) -> int: ...
    @property
    def lease_days(self) -> int: ...


def agent_policy(agent_id: UUID, name: str, rules: Rules) -> AgentPolicy:
    return AgentPolicy(
        agent_id=str(agent_id),
        name=name,
        monthly_limit_cents=rules.monthly_limit_cents,
        per_resource_limit_cents=rules.per_resource_limit_cents,
        ask_above_cents=rules.ask_above_cents,
        kinds=frozenset(rules.kinds),
        max_per_hour=rules.max_per_hour,
        lease=timedelta(days=rules.lease_days),
    )


def live_agents(db: Session, owner_id: UUID) -> list[m.Agent]:
    stmt = select(m.Agent).where(m.Agent.owner_id == owner_id, m.Agent.archived_at.is_(None))
    return list(db.scalars(stmt.order_by(m.Agent.created_at, m.Agent.name).execution_options(populate_existing=True)))


def policy_for(db: Session, owner: m.Owner, change: AgentPolicy | None = None, cap: int | None = None) -> Policy:
    agents = {str(a.id): agent_policy(a.id, a.name, a) for a in live_agents(db, owner.id)}
    if change is not None:
        agents[change.agent_id] = change
    return Policy(owner.monthly_cap_cents if cap is None else cap, tuple(agents.values()))


def mistakes(policy: Policy) -> list[str]:
    return Policy(policy.monthly_cap_cents, tuple(replace(a, agent_id=a.name) for a in policy.agents)).validate()


def state_for(db: Session, owner: m.Owner, now: datetime, ids: Iterable[UUID] = ()) -> State:
    which = or_(
        m.Request.status.in_(("PENDING", "APPROVED", "CREATED")),
        m.Request.created_at > now - LOOK_BACK,
        m.Request.id.in_(list(ids)),
    )
    rows = db.execute(
        select(m.Request, m.Approval.size, m.Approval.monthly_cents)
        .outerjoin(m.Approval, m.Approval.request_id == m.Request.id)
        .where(m.Request.owner_id == owner.id, which)
        .execution_options(populate_existing=True)
    ).tuples()
    records = {str(r.id): record(r, size, cents) for r, size, cents in rows}
    paused = db.scalars(select(m.Agent.id).where(m.Agent.owner_id == owner.id, m.Agent.paused_at.is_not(None)))
    return State(frozen=owner.frozen, paused=frozenset(map(str, paused)), records=MappingProxyType(records))


def record(r: m.Request, approved_size: str | None, approved_cents: int | None) -> Record:
    outcome, status = Outcome(r.outcome), Status(r.status)
    request = Request(
        str(r.agent_id), r.kind, r.size, r.region, r.name, r.monthly_cents, r.idempotency_key, r.currency, r.reason
    )
    approved = None
    if approved_size is not None and approved_cents is not None and approved_size != r.size:
        approved = replace(request, size=approved_size, monthly_cents=approved_cents)
    hold = 0 if outcome is Outcome.DENY else (approved or request).monthly_cents
    decision = Decision(outcome, tuple(Reason(x["code"], x["message"]) for x in r.reasons), hold)
    expires = r.expires_at if status in WAITING else None
    return Record(str(r.id), request, decision, status, r.created_at, expires, approved=approved)


def answer(db: Session, owner: m.Owner, request: Request, now: datetime) -> tuple[Decision, State]:
    state = state_for(db, owner, now)
    return decide(policy_for(db, owner), state, request, now), state


def check(db: Session, owner: m.Owner, event: Event, now: datetime) -> None:
    rid = getattr(event, "request_id", None)
    state = state_for(db, owner, now, ids=[UUID(rid)] if rid else [])
    result = apply_event(policy_for(db, owner), state, event, now)
    if result.reason is not None:
        raise Refusal(409, result.reason.code, result.reason.message)


def room_left(db: Session, owner: m.Owner, agent_id: UUID, now: datetime, leave_out: UUID | None = None) -> int:
    state = state_for(db, owner, now)
    if leave_out is not None:
        state = replace(state, records={k: v for k, v in state.records.items() if k != str(leave_out)})
    return room(policy_for(db, owner), state, str(agent_id), now)


def now_utc() -> datetime:
    return datetime.now(UTC)


def status_of(r: m.Request, now: datetime) -> str:
    late = r.status in WAITING and r.expires_at is not None and r.expires_at <= now
    return "EXPIRED" if late else r.status


def reasons(decision: Decision) -> list[dict[str, str]]:
    return [{"code": r.code, "message": r.message} for r in decision.reasons]
