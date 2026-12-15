import asyncio
import functools
import json
from collections.abc import AsyncIterator, Callable
from typing import Any
from uuid import UUID

import allowance_rules
import anyio
from fastapi import APIRouter, Request, Security
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from .. import __version__
from ..auth import bearer, device_for_token, owner_for_cookie, session_cookie
from ..db import Db
from ..decisions import now_utc
from ..errors import Refusal
from ..models import Owner
from ..models import Request as RequestRow
from ..schemas import Health, Ready, Version
from ..service import Svc

router = APIRouter()
KEEP_ALIVE = 15.0
FOR_DEVICES = ("status", "kind", "size", "monthly_cents")


def subscriber(sessions: sessionmaker[Session], cookie: str | None, token: str | None) -> tuple[UUID, bool] | None:
    with sessions() as db:
        if owner := owner_for_cookie(db, cookie):
            return owner.id, False
        device = device_for_token(db, token) if token else None
        if device is None:
            return None
        device.last_seen_at = now_utc()
        db.commit()
        return device.owner_id, True


def for_a_device(event: dict[str, Any]) -> dict[str, Any] | None:
    kind = event["kind"]
    if kind in ("owner.frozen", "owner.unfrozen"):
        return {"id": event["id"], "kind": kind}
    if kind.startswith("request."):
        payload = {k: v for k, v in event["payload"].items() if k in FOR_DEVICES}
        return {"id": event["id"], "kind": kind, "request_id": event["request_id"], "payload": payload}
    return None


def device_ready(sessions: sessionmaker[Session], owner_id: UUID) -> dict[str, Any]:
    with sessions() as db:
        owner = db.get_one(Owner, owner_id)
        now = now_utc()
        waiting = select(RequestRow.id).where(
            RequestRow.owner_id == owner_id, RequestRow.status == "PENDING", RequestRow.expires_at > now
        )
        return {"kind": "ready", "frozen": owner.frozen, "pending": [str(i) for i in db.scalars(waiting)]}


# See also: https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events#event_stream_format
async def stream(
    request: Request, caller: tuple[UUID, bool], still: Callable[[], object], ready: dict[str, Any]
) -> AsyncIterator[str]:
    owner_id, device = caller
    with request.app.state.services.hub.subscribe(owner_id) as queue:
        yield f"event: ready\ndata: {json.dumps(ready)}\n\n"
        while not await request.is_disconnected():
            try:
                event = await asyncio.wait_for(queue.get(), KEEP_ALIVE)
            except TimeoutError:
                if await anyio.to_thread.run_sync(still) != caller:
                    return
                yield ": still here\n\n"
                continue
            heard = for_a_device(event) if device else event
            if heard is not None:
                yield f"id: {event['id']}\nevent: {event['kind']}\ndata: {json.dumps(heard)}\n\n"


@router.get(
    "/v1/events",
    tags=["live"],
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "Server-sent events for this owner."}},
    summary="Live updates (server-sent events)",
)
async def events(
    request: Request,
    s: Svc,
    cookie: str | None = Security(session_cookie),
    creds: HTTPAuthorizationCredentials | None = Security(bearer),
) -> StreamingResponse:
    token = creds.credentials if creds else None
    caller = await anyio.to_thread.run_sync(subscriber, s.sessions, cookie, token)
    if caller is None:
        raise Refusal(401, "SIGN_IN", "Sign in or send a device key.")
    ready = await anyio.to_thread.run_sync(device_ready, s.sessions, caller[0]) if caller[1] else {"kind": "ready"}
    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    still = functools.partial(subscriber, s.sessions, cookie, token)
    return StreamingResponse(stream(request, caller, still, ready), media_type="text/event-stream", headers=headers)


@router.get("/healthz", tags=["ops"], summary="Health check")
def healthz() -> Health:
    return Health(status="ok")


@router.get("/readyz", tags=["ops"], summary="Readiness check")
def readyz(request: Request, db: Db) -> Ready:
    try:
        current = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    except SQLAlchemyError as e:
        raise Refusal(503, "NOT_READY", "Database unavailable.") from e
    head = request.app.state.migration_head
    if current != head:
        raise Refusal(503, "NOT_READY", f"Database at migration {current}, expected {head}.")
    return Ready(status="ok", migration=current)


@router.get("/version", tags=["ops"], summary="Running version")
def version(s: Svc) -> Version:
    commit = s.settings.git_commit
    return Version(
        api=__version__, allowance_rules=allowance_rules.__version__, commit=commit, image=f"sha-{commit[:7]}"
    )
