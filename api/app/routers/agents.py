from uuid import UUID

from fastapi import APIRouter, Response

from .. import decisions, service, views
from ..auth import CurrentOwner
from ..db import Db
from ..schemas import Agent, AgentIn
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
