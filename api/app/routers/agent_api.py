from uuid import UUID

from fastapi import APIRouter, Query, Response

from .. import service, views
from ..auth import CurrentAgent
from ..db import Db
from ..schemas import AgentRequest, AgentResource, AskIn, PriceCheck, PriceIn, Size
from ..service import Svc, in_db

router = APIRouter(tags=["agent"])


@router.get("/v1/agent/catalogue", summary="List sizes and prices for agents")
async def catalogue(s: Svc, agent: CurrentAgent) -> list[Size]:
    return [views.size(item, price) for item, price in (await s.prices.all()).items()]


@router.post("/v1/agent/price", summary="Price a size")
async def price(body: PriceIn, s: Svc, agent: CurrentAgent) -> PriceCheck:
    return await service.price_check(s, agent.id, body)


@router.post("/v1/agent/requests", status_code=201, summary="Ask for a resource")
async def ask(body: AskIn, response: Response, s: Svc, agent: CurrentAgent) -> AgentRequest:
    row, repeat = await service.ask(s, agent.id, body)
    if repeat:
        response.status_code = 200
    return await in_db(s, lambda db: views.agent_request(db, row, repeat))


@router.get("/v1/agent/requests/{request_id}", summary="Get a request")
async def get_request(
    request_id: UUID,
    s: Svc,
    agent: CurrentAgent,
    wait: float = Query(0, ge=0, le=service.WAIT, description="Seconds to wait until it is decided and created."),
) -> AgentRequest:
    row = await service.wait(s, agent, request_id, wait)
    return await in_db(s, lambda db: views.agent_request(db, row))


@router.get("/v1/agent/resources", summary="List the agent's resources")
def resources(db: Db, agent: CurrentAgent) -> list[AgentResource]:
    return views.agent_resources(db, agent.id)


@router.post("/v1/agent/resources/{name}/release", summary="Delete a resource")
async def release(name: str, s: Svc, agent: CurrentAgent) -> AgentResource:
    resource = await in_db(s, lambda db: service.agents_resource(db, agent.id, name))
    return views.agent_resource(await service.release(s, resource.id, "released"))
