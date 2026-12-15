from collections.abc import Sequence
from dataclasses import replace
from datetime import timedelta
from typing import Protocol
from uuid import UUID

from allowance_rules import AgentPolicy, Policy
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m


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
