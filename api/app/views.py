from allowance_rules import per_day

from . import models as m
from .catalogue import Item
from .prices import Price
from .schemas import Agent, Owner, Rules, Size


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
