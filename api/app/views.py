from uuid import UUID

from allowance_rules import per_day
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import catalogue
from . import models as m
from .catalogue import Item
from .prices import Price
from .schemas import Agent, AgentResource, Owner, Rules, Size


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
