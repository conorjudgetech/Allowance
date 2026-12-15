import json
from collections.abc import Awaitable, Callable
from uuid import UUID

import anyio
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError
from starlette.types import ASGIApp, Receive, Scope, Send

from . import __version__, service, views
from . import models as m
from .auth import CHALLENGE, agent_for_token
from .errors import Refusal
from .schemas import AgentRequest, AgentResource, AgentResources, AskIn, Kind, PriceCheck, PriceIn, Problem
from .service import Services, in_db

INSTRUCTIONS = (
    "Create Azure servers and databases within your owner's limits. Use `price` to check a size, `request` to ask "
    "for one and `wait` for the result. Requests are created, sent to your owner for approval, or refused with "
    "reasons. Resources are deleted after a set time; use `release` when you are done. Repeated requests for the "
    "same thing pause you. Do not try to get round a refusal."
)
SIZES = (
    "Sizes, small to large: server B1, B2, P1v3 (App Service plans, Linux); database Basic, S0, S2 (Azure SQL); "
    "gpu NC4as_T4_v3, NC24ads_A100_v4."
)


# See also: https://github.com/modelcontextprotocol/python-sdk#a-server-in-15-lines
def build(s: Services) -> MCPServer:
    mcp = MCPServer("allowance", title="Allowance", instructions=INSTRUCTIONS, version=__version__)

    async def calling[T](ctx: Context, work: Callable[[m.Agent], Awaitable[T]]) -> T:
        agent_id = ctx.request_context.request.state.agent_id  # type: ignore[union-attr]
        try:
            return await work(await in_db(s, lambda db: db.get_one(m.Agent, agent_id)))
        except Refusal as e:
            raise ToolError(f"{e.code}: {e.message}") from e
        except DBAPIError as e:
            raise ToolError(str(getattr(getattr(e.orig, "diag", None), "message_primary", e))) from e
        except ValidationError as e:
            raise ToolError(str(e)) from e

    @mcp.tool(
        description="The monthly and daily price of a size, and the outcome a request would get now: ALLOW, ASK "
        f"or DENY with reasons. Nothing is created. {SIZES}"
    )
    async def price(ctx: Context, kind: Kind, size: str) -> PriceCheck:
        return await calling(ctx, lambda agent: service.price_check(s, agent.id, PriceIn(kind=kind, size=size)))

    @mcp.tool(
        description=f"""Request a resource. {SIZES}
name: lowercase letters, digits and hyphens; agt- is added. reason: one sentence for your owner.
idempotency_key: a unique string; send the same key when retrying to get the first answer.
Outcomes: ALLOW (APPROVED, being created), ASK (PENDING, sent to your owner) or DENY (DENIED, with reasons).
After ALLOW or ASK, call wait with the request_id. Prices are looked up by Allowance."""
    )
    async def request(
        ctx: Context, kind: Kind, size: str, name: str, reason: str, idempotency_key: str
    ) -> AgentRequest:
        async def work(agent: m.Agent) -> AgentRequest:
            body = AskIn(kind=kind, size=size, name=name, reason=reason[:500], idempotency_key=idempotency_key)
            row, repeat = await service.ask(s, agent.id, body)
            return await in_db(s, lambda db: views.agent_request(db, row, repeat))

        return await calling(ctx, work)

    @mcp.tool(
        description=f"""Wait up to {service.WAIT:.0f} seconds for a request to be decided and created.
Returns when the status is CREATED (resource holds the name, size and Azure ID) or DENIED, DECLINED, EXPIRED or
FAILED (with reasons). If the status is still PENDING or APPROVED, call wait again."""
    )
    async def wait(ctx: Context, request_id: str) -> AgentRequest:
        async def work(agent: m.Agent) -> AgentRequest:
            row = await service.wait(s, agent, uuid(request_id), service.WAIT)
            return await in_db(s, lambda db: views.agent_request(db, row))

        return await calling(ctx, work)

    @mcp.tool(
        description="List your resources that are running or being created, with their size, monthly price, Azure ID "
        "and deletion date."
    )
    async def my_resources(ctx: Context) -> AgentResources:
        async def work(agent: m.Agent) -> AgentResources:
            return AgentResources(resources=await in_db(s, lambda db: views.agent_resources(db, agent.id)))

        return await calling(ctx, work)

    @mcp.tool(
        description="Delete one of your running resources by name. Its cost stops at once and it no longer counts "
        "against your limits."
    )
    async def release(ctx: Context, name: str) -> AgentResource:
        async def work(agent: m.Agent) -> AgentResource:
            resource = await in_db(s, lambda db: service.agents_resource(db, agent.id, name))
            return views.agent_resource(await service.release(s, resource.id, "released"))

        return await calling(ctx, work)

    return mcp


def uuid(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as e:
        raise Refusal(404, "NOT_FOUND", "Request not found.") from e


class BearerAuth:
    def __init__(self, app: ASGIApp, s: Services) -> None:
        self.app, self.s = app, s

    def agent_id(self, token: str) -> UUID | None:
        with self.s.sessions() as db:
            agent = agent_for_token(db, token)
            return agent.id if agent else None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            auth = dict(scope["headers"]).get(b"authorization", b"").decode()
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            agent_id = await anyio.to_thread.run_sync(self.agent_id, token) if token else None
            if agent_id is None:
                problem = Problem(code="TOKEN", message="Missing or invalid agent key.")
                headers = [(b"content-type", b"application/json")] + [
                    (k.lower().encode(), v.encode()) for k, v in CHALLENGE.items()
                ]
                await send({"type": "http.response.start", "status": 401, "headers": headers})
                await send({"type": "http.response.body", "body": json.dumps(problem.model_dump()).encode()})
                return
            scope = {**scope, "state": {**scope.get("state", {}), "agent_id": agent_id}}
        await self.app(scope, receive, send)
