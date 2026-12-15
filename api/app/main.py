import logging
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import anyio
import httpx
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, DBAPIError
from sqlalchemy.orm import sessionmaker
from starlette.exceptions import HTTPException
from starlette.routing import Route

from . import __version__, loop
from .config import Settings
from .db import make_engine
from .errors import ERRORS, Refusal, refused_by_database
from .events import Hub
from .mcp_server import BearerAuth, build
from .prices import AzurePrices, PriceList
from .provision import AzureProvisioner, FakeProvisioner, Provisioner
from .push import Push
from .routers import agent_api, agents, auth, misc, owner, requests, resources
from .schemas import Problem
from .service import Services
from .tasks import Tasks

ALEMBIC_INI = str(Path(__file__).parents[1] / "alembic.ini")
DESCRIPTION = """Spending limits for AI agents on Azure.

Owners sign in with a passkey (session cookie). Agents use a bearer key, here or over MCP at `/mcp`. Stop buttons
use a device key that can only stop. Errors are a `Problem` with a `code` and a `message`."""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    s: Services = app.state.services
    async with anyio.create_task_group() as group:
        s.tasks.run_in(group)
        group.start_soon(s.hub.run)
        if app.state.background_loop:
            group.start_soon(loop.run, s)
        async with app.state.mcp.session_manager.run():
            yield
        group.cancel_scope.cancel()


def create_app(settings: Settings | None = None, *, background_loop: bool = True) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = make_engine(settings.sqlalchemy_url, settings.db_pool_size, settings.db_max_overflow)
    sessions = sessionmaker(engine, expire_on_commit=False)
    provisioner: Provisioner = (
        AzureProvisioner(settings) if settings.provisioner == "azure" else FakeProvisioner(delay=2.0)
    )
    services = Services(
        settings=settings,
        engine=engine,
        sessions=sessions,
        hub=Hub(settings.sqlalchemy_url),
        prices=PriceList(sessions, AzurePrices(httpx.AsyncClient(timeout=10), settings.agent_region)),
        provisioner=provisioner,
        push=Push(settings, sessions),
        tasks=Tasks(),
    )
    app = FastAPI(
        title="Allowance API", version=__version__, description=DESCRIPTION, responses=ERRORS, lifespan=lifespan
    )
    app.state.services, app.state.background_loop = services, background_loop
    app.state.mcp = build(services)
    plain_logs()
    sdk = app.state.mcp.streamable_http_app(
        streamable_http_path="/mcp", stateless_http=True, json_response=True, host="0.0.0.0"
    )
    app.router.routes.append(Route("/mcp", BearerAuth(sdk, services), methods=["GET", "POST", "DELETE"]))
    app.state.migration_head = ScriptDirectory.from_config(Config(ALEMBIC_INI)).get_current_head()
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.web_origin],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    for module in (auth, owner, agents, requests, resources, agent_api, misc):
        app.include_router(module.router)
    app.add_exception_handler(Refusal, _refusal)
    app.add_exception_handler(RequestValidationError, _invalid)
    app.add_exception_handler(HTTPException, _http)
    app.add_exception_handler(DBAPIError, _database)
    return app


def plain_logs() -> None:
    root = logging.getLogger()
    for handler in [h for h in root.handlers if type(h).__name__ == "RichHandler"]:
        root.removeHandler(handler)
    if not any(type(h) is logging.StreamHandler for h in root.handlers):
        plain = logging.StreamHandler()
        plain.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(plain)
    root.setLevel(logging.WARNING)


def _json(status: int, problem: dict[str, Any], headers: Mapping[str, str] | None = None) -> JSONResponse:
    return JSONResponse(problem, status_code=status, headers=headers)


async def _refusal(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, Refusal)
    return _json(exc.status, exc.problem(), exc.headers)


# See also: https://fastapi.tiangolo.com/tutorial/handling-errors/#override-request-validation-exceptions
async def _invalid(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    errors = [f"{'.'.join(str(p) for p in e['loc'][1:]) or e['loc'][0]}: {e['msg']}" for e in exc.errors()]
    return _json(422, Problem(code="INVALID_INPUT", message="The input is not valid.", errors=errors).model_dump())


async def _http(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, HTTPException)
    code = {400: "BAD_REQUEST", 404: "NOT_FOUND", 405: "METHOD_NOT_ALLOWED"}.get(exc.status_code, "HTTP_ERROR")
    return _json(exc.status_code, Problem(code=code, message=str(exc.detail)).model_dump(), exc.headers)


async def _database(request: Request, exc: Exception) -> JSONResponse:
    if (words := refused_by_database(exc)) is not None:
        return _json(409, Problem(code="REFUSED_BY_DATABASE", message=words).model_dump())
    orig = getattr(exc, "orig", None)
    state, said = getattr(orig, "sqlstate", None) or "", getattr(getattr(orig, "diag", None), "message_primary", "")
    if isinstance(exc, DataError):
        return _json(422, Problem(code="INVALID_INPUT", message=said or str(orig)).model_dump())
    logging.getLogger("allowance").error("database error %s: %s", state or type(orig).__name__, said or "-")
    return _json(500, Problem(code="INTERNAL", message="Internal error.").model_dump())
