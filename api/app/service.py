from dataclasses import dataclass
from typing import Annotated
from uuid import UUID, uuid4

from allowance_rules import Policy, is_tighter
from fastapi import Depends
from fastapi import Request as HttpRequest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from . import decisions, passkeys
from . import models as m
from .auth import digest, new_token
from .config import Settings
from .errors import Refusal, not_found
from .events import emit
from .prices import PriceList
from .schemas import AgentIn, AgentKey, OwnerUpdate, Rules, RulesIn


@dataclass
class Services:
    settings: Settings
    engine: Engine
    sessions: sessionmaker[Session]
    prices: PriceList


def get_services(request: HttpRequest) -> Services:
    services: Services = request.app.state.services
    return services


Svc = Annotated[Services, Depends(get_services)]


def lock_owner(db: Session, owner_id: UUID) -> m.Owner:
    query = select(m.Owner).where(m.Owner.id == owner_id).with_for_update().execution_options(populate_existing=True)
    return db.scalars(query).one()


def owned_agent(db: Session, owner_id: UUID, agent_id: UUID) -> m.Agent:
    agent = db.get(m.Agent, agent_id)
    if agent is None or agent.owner_id != owner_id or agent.archived_at is not None:
        raise not_found("agent")
    return agent


def update_owner(db: Session, settings: Settings, owner: m.Owner, body: OwnerUpdate) -> m.Owner:
    owner = lock_owner(db, owner.id)
    if body.monthly_cap_cents is not None:
        new = decisions.policy_for(db, owner, cap=body.monthly_cap_cents)
        if not is_tighter(decisions.policy_for(db, owner), new):
            passkeys.step_up(db, settings, owner, body.assertion, "Raising the cap")
        owner.monthly_cap_cents = body.monthly_cap_cents
    if body.credit_cents is not None:
        owner.credit_cents = body.credit_cents
    emit(db, owner.id, "owner.updated", monthly_cap_cents=owner.monthly_cap_cents, credit_cents=owner.credit_cents)
    db.commit()
    return owner


def checked_rules(db: Session, owner: m.Owner, agent_id: UUID, name: str, rules: Rules) -> Policy:
    policy = decisions.policy_for(db, owner, change=decisions.agent_policy(agent_id, name, rules))
    if errors := decisions.mistakes(policy):
        raise Refusal(422, "INVALID_RULES", "Invalid rules.", errors)
    return policy


def name_free(db: Session, owner_id: UUID, name: str) -> None:
    taken = select(m.Agent.id).where(m.Agent.owner_id == owner_id, m.Agent.name == name, m.Agent.archived_at.is_(None))
    if db.scalar(taken) is not None:
        raise Refusal(409, "NAME_TAKEN", f"An agent called {name} already exists.")


def add_agent(db: Session, settings: Settings, owner: m.Owner, body: AgentIn) -> m.Agent:
    agent_id = uuid4()
    name_free(db, owner.id, body.name)
    checked_rules(db, owner, agent_id, body.name, body.rules)
    passkeys.step_up(db, settings, owner, body.assertion, "Adding an agent")
    agent = m.Agent(id=agent_id, owner_id=owner.id, name=body.name, **rules_columns(body.rules))
    db.add(agent)
    emit(db, owner.id, "agent.created", agent_id=agent.id, name=agent.name)
    db.commit()
    return agent


def rules_columns(rules: Rules) -> dict[str, object]:
    return rules.model_dump(include=set(Rules.model_fields))


def put_rules(db: Session, settings: Settings, owner: m.Owner, agent_id: UUID, body: RulesIn) -> m.Agent:
    agent = owned_agent(db, owner.id, agent_id)
    rules = Rules.model_validate(body.model_dump(include=set(Rules.model_fields)))
    new = checked_rules(db, owner, agent.id, agent.name, rules)
    if not is_tighter(decisions.policy_for(db, owner), new):
        passkeys.step_up(db, settings, owner, body.assertion, f"Loosening {agent.name}'s rules")
    for column, value in rules_columns(rules).items():
        setattr(agent, column, value)
    emit(db, owner.id, "rules.changed", agent_id=agent.id)
    db.commit()
    return agent


def new_key(db: Session, settings: Settings, owner_id: UUID, agent_id: UUID) -> AgentKey:
    agent, token = owned_agent(db, owner_id, agent_id), new_token("alw_")
    agent.token_hash = digest(token)
    emit(db, owner_id, "agent.token_rotated", agent_id=agent.id)
    db.commit()
    url = f"{settings.public_api_url}/mcp"
    command = f'claude mcp add --transport http allowance {url} --header "Authorization: Bearer {token}"'
    return AgentKey(token=token, command=command)
