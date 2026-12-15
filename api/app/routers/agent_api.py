from fastapi import APIRouter, Response

from .. import service, views
from ..auth import CurrentAgent
from ..db import Db
from ..schemas import AgentRequest, AgentResource, AskIn
from ..service import Svc, in_db

router = APIRouter(tags=["agent"])


@router.post("/v1/agent/requests", status_code=201, summary="Ask for a resource")
async def ask(body: AskIn, response: Response, s: Svc, agent: CurrentAgent) -> AgentRequest:
    row, repeat = await service.ask(s, agent.id, body)
    if repeat:
        response.status_code = 200
    return await in_db(s, lambda db: views.agent_request(db, row, repeat))


@router.get("/v1/agent/resources", summary="List the agent's resources")
def resources(db: Db, agent: CurrentAgent) -> list[AgentResource]:
    return views.agent_resources(db, agent.id)
