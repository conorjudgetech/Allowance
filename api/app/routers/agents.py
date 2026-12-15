from uuid import UUID

from fastapi import APIRouter, Response

from .. import decisions, service, views
from ..auth import CurrentOwner
from ..db import Db
from ..events import emit
from ..schemas import Agent, AgentIn, AgentKey, AgentUpdate, Rules, RulesIn, StepUpIn
from ..service import Svc

router = APIRouter(tags=["agents"])


@router.get("/v1/agents", summary="List agents")
def list_agents(db: Db, owner: CurrentOwner) -> list[Agent]:
    return [views.agent(a) for a in decisions.live_agents(db, owner.id)]


@router.post("/v1/agents", status_code=201, summary="Add an agent with its rules")
def add_agent(body: AgentIn, response: Response, db: Db, s: Svc, owner: CurrentOwner) -> Agent:
    agent = service.add_agent(db, s.settings, owner, body)
    response.headers["Location"] = f"/v1/agents/{agent.id}"
    return views.agent(agent)


@router.get("/v1/agents/{agent_id}", summary="Get an agent")
def get_agent(agent_id: UUID, db: Db, owner: CurrentOwner) -> Agent:
    return views.agent(service.owned_agent(db, owner.id, agent_id))


@router.patch("/v1/agents/{agent_id}", summary="Rename an agent")
def rename_agent(agent_id: UUID, body: AgentUpdate, db: Db, owner: CurrentOwner) -> Agent:
    agent = service.owned_agent(db, owner.id, agent_id)
    if body.name != agent.name:
        service.name_free(db, owner.id, body.name)
        agent.name = body.name
        emit(db, owner.id, "agent.updated", agent_id=agent.id, name=agent.name)
        db.commit()
    return views.agent(agent)


@router.delete("/v1/agents/{agent_id}", status_code=204, summary="Remove an agent")
def remove_agent(agent_id: UUID, db: Db, owner: CurrentOwner) -> None:
    service.remove_agent(db, owner.id, agent_id)


@router.post("/v1/agents/{agent_id}/token", summary="Give an agent a new key")
def new_key(agent_id: UUID, db: Db, s: Svc, owner: CurrentOwner) -> AgentKey:
    return service.new_key(db, s.settings, owner.id, agent_id)


@router.put("/v1/agents/{agent_id}/rules", tags=["rules"], summary="Replace an agent's rules")
def put_rules(agent_id: UUID, body: RulesIn, db: Db, s: Svc, owner: CurrentOwner) -> Rules:
    return views.agent(service.put_rules(db, s.settings, owner, agent_id, body)).rules


@router.post("/v1/agents/{agent_id}/resume", summary="Resume a paused agent")
def resume(agent_id: UUID, body: StepUpIn, db: Db, s: Svc, owner: CurrentOwner) -> Agent:
    return views.agent(service.resume(db, s.settings, owner, agent_id, body.assertion))
