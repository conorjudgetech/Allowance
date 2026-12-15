from dataclasses import dataclass
from typing import Annotated
from uuid import UUID, uuid4

from allowance_rules import Policy
from fastapi import Depends
from fastapi import Request as HttpRequest
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from . import decisions, passkeys
from . import models as m
from .config import Settings
from .errors import Refusal, not_found
from .events import emit
from .schemas import AgentIn, Rules


@dataclass
class Services:
    settings: Settings
    engine: Engine
    sessions: sessionmaker[Session]


def get_services(request: HttpRequest) -> Services:
    services: Services = request.app.state.services
    return services


Svc = Annotated[Services, Depends(get_services)]


def owned_agent(db: Session, owner_id: UUID, agent_id: UUID) -> m.Agent:
    agent = db.get(m.Agent, agent_id)
    if agent is None or agent.owner_id != owner_id or agent.archived_at is not None:
        raise not_found("agent")
    return agent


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
