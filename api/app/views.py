from . import models as m
from .schemas import Agent, Owner, Rules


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
