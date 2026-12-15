from uuid import UUID

from allowance_rules import DUBLIN, euro, per_day
from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from . import catalogue, decisions, money
from . import models as m
from .catalogue import Item
from .errors import not_found
from .prices import Price
from .schemas import Agent, AgentRequest, AgentResource, Owner, Reason, Request, Resource, Rules, Size

NEXT = {
    "PENDING": "Waiting for your owner. Call wait.",
    "APPROVED": "Approved and being created. Call wait.",
    "CREATED": "Running. Release it when you are done.",
    "DENIED": "Refused. Do not ask again; tell your owner the reasons.",
    "DECLINED": "Declined by your owner.",
    "EXPIRED": "Expired. Nothing was created.",
    "CANCELLED": "Cancelled. Nothing was created.",
    "FAILED": "Azure could not create it. See the reasons.",
    "RELEASED": "Deleted.",
}


def size(item: Item, price: Price) -> Size:
    return Size(
        kind=item.kind,
        size=item.size,
        label=item.label,
        specs=item.specs,
        monthly_cents=price.monthly_cents,
        per_day_cents=per_day(price.monthly_cents),
        hourly_micro=price.hourly_micro,
        price_source=price.source,
        price_checked_at=price.checked_at,
    )


def owner(o: m.Owner) -> Owner:
    return Owner(
        id=o.id,
        display_name=o.display_name,
        frozen=o.frozen,
        frozen_at=o.frozen_at,
        monthly_cap_cents=o.monthly_cap_cents,
        credit_cents=o.credit_cents,
    )


def agent(a: m.Agent) -> Agent:
    rules = Rules(
        monthly_limit_cents=a.monthly_limit_cents,
        per_resource_limit_cents=a.per_resource_limit_cents,
        ask_above_cents=a.ask_above_cents,
        kinds=[k for k in ("server", "database", "gpu") if k in a.kinds],
        lease_days=a.lease_days,
        max_per_hour=a.max_per_hour,
    )
    return Agent(
        id=a.id,
        name=a.name,
        paused=a.paused_at is not None,
        paused_reason=a.paused_reason,
        rules=rules,
        created_at=a.created_at,
    )


def notes(r: m.Request, approved: tuple[str, int] | None) -> list[Reason]:
    said = [Reason(code=x["code"], message=x["message"]) for x in r.reasons]
    if approved is not None and approved[0] != r.size:
        size, cents = approved
        what = f"{catalogue.label(r.kind, size)} ({size}) at {euro(cents)} a month"
        said.append(Reason(code="APPROVED_SMALLER", message=f"Approved as {what} instead of {r.size}."))
    if r.failure:
        said.append(Reason(code="CREATE_FAILED", message=r.failure))
    return said


def requests(db: Session, *where: ColumnElement[bool], limit: int = 100) -> list[Request]:
    rows = db.execute(
        select(m.Request, m.Agent.name, m.Resource.id, m.Approval.size, m.Approval.monthly_cents)
        .join(m.Agent, m.Agent.id == m.Request.agent_id)
        .outerjoin(m.Resource, m.Resource.request_id == m.Request.id)
        .outerjoin(m.Approval, m.Approval.request_id == m.Request.id)
        .where(*where)
        .order_by(m.Request.created_at.desc(), m.Request.id)
        .limit(limit)
    ).tuples()
    now = decisions.now_utc()
    return [
        Request(
            id=r.id,
            agent_id=r.agent_id,
            agent_name=name,
            kind=r.kind,
            size=r.size,
            size_label=catalogue.label(r.kind, r.size),
            region=r.region,
            name=r.name,
            monthly_cents=r.monthly_cents,
            reason=r.reason,
            outcome=r.outcome,
            status=decisions.status_of(r, now),
            reasons=notes(r, (size, cents) if size is not None and cents is not None else None),
            created_at=r.created_at,
            expires_at=r.expires_at,
            decided_at=r.decided_at,
            resource_id=resource_id,
        )
        for r, name, resource_id, size, cents in rows
    ]


def resources(db: Session, *where: ColumnElement[bool], limit: int = 100) -> list[Resource]:
    rows = db.execute(
        select(m.Resource, m.Agent.name)
        .join(m.Agent, m.Agent.id == m.Resource.agent_id)
        .where(*where)
        .order_by(m.Resource.created_at.desc(), m.Resource.id)
        .limit(limit)
    ).tuples()
    now = decisions.now_utc()
    return [
        Resource(
            id=r.id,
            request_id=r.request_id,
            agent_id=r.agent_id,
            agent_name=name,
            name=r.name,
            kind=r.kind,
            size=r.size,
            size_label=catalogue.label(r.kind, r.size),
            region=r.region,
            monthly_cents=r.monthly_cents,
            status=r.status,
            created_at=r.created_at,
            released_at=r.released_at,
            lease_until=r.lease_until,
            cost_so_far_cents=money.cost_so_far(r, now),
        )
        for r, name in rows
    ]


def agent_resource(r: m.Resource) -> AgentResource:
    return AgentResource(
        request_id=r.request_id,
        name=r.name,
        kind=r.kind,
        size=r.size,
        size_label=catalogue.label(r.kind, r.size),
        region=r.region,
        monthly_cents=r.monthly_cents,
        status=r.status,
        azure_id=r.azure_id,
        lease_until=r.lease_until,
    )


def agent_resources(db: Session, agent_id: UUID) -> list[AgentResource]:
    live = select(m.Resource).where(m.Resource.agent_id == agent_id, m.Resource.status.in_(m.LIVE))
    return [agent_resource(r) for r in db.scalars(live.order_by(m.Resource.created_at))]


def agent_request(db: Session, r: m.Request, repeat: bool = False) -> AgentRequest:
    now = decisions.now_utc()
    status = decisions.status_of(r, now)
    resource = db.scalars(select(m.Resource).where(m.Resource.request_id == r.id)).one_or_none()
    approval = db.get(m.Approval, r.id)
    next_ = NEXT[status]
    if status == "CREATED" and resource is not None:
        expires = resource.lease_until.astimezone(DUBLIN)
        next_ = (
            f"{resource.name} is running. It expires {expires:%a %d %b %H:%M} Dublin time unless your owner keeps it."
        )
    return AgentRequest(
        request_id=r.id,
        kind=r.kind,
        size=r.size,
        name=r.name,
        monthly_cents=r.monthly_cents,
        outcome=r.outcome,
        status=status,
        reasons=notes(r, (approval.size, approval.monthly_cents) if approval else None),
        repeat=repeat,
        expires_at=r.expires_at,
        resource=agent_resource(resource) if resource is not None else None,
        next=next_,
    )


def one_request(db: Session, owner_id: UUID, request_id: UUID) -> Request:
    found = requests(db, m.Request.id == request_id, m.Request.owner_id == owner_id, limit=1)
    if not found:
        raise not_found("request")
    return found[0]
