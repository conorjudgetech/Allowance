import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, Request, Response, Security
from fastapi.security import APIKeyCookie, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import Db
from .errors import Refusal
from .models import Agent, DeviceRow, Owner, SessionRow

# See also: https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie#cookie_prefixes
COOKIE = "__Host-session"
SESSION_TTL = timedelta(days=14)
session_cookie = APIKeyCookie(name=COOKIE, auto_error=False, description="Set by passkey sign-in.")
# See also: https://fastapi.tiangolo.com/reference/security/#fastapi.security.HTTPBearer
bearer = HTTPBearer(auto_error=False, description="An agent's key, or a device's stop-only key.")
CHALLENGE = {"WWW-Authenticate": 'Bearer realm="allowance"'}


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


def new_token(prefix: str) -> str:
    return prefix + secrets.token_urlsafe(32)


def start_session(db: Session, response: Response, owner: Owner) -> None:
    token = new_token("ses_")
    db.add(SessionRow(id_hash=digest(token), owner_id=owner.id, expires_at=datetime.now(UTC) + SESSION_TTL))
    response.set_cookie(
        COOKIE, token, max_age=int(SESSION_TTL.total_seconds()), secure=True, httponly=True, samesite="strict", path="/"
    )


def end_session(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")


def owner_for_cookie(db: Session, cookie: str | None) -> Owner | None:
    if not cookie:
        return None
    return db.scalars(
        select(Owner)
        .join(SessionRow, SessionRow.owner_id == Owner.id)
        .where(SessionRow.id_hash == digest(cookie), SessionRow.expires_at > func.now())
    ).one_or_none()


def from_the_app(request: Request) -> None:
    settings, origin = request.app.state.services.settings, request.headers.get("origin")
    ours = (settings.web_origin, settings.public_api_url)
    if origin and request.method not in ("GET", "HEAD") and origin not in ours:
        raise Refusal(403, "ORIGIN", f"Changes must come from {settings.web_origin}.")


def optional_owner(request: Request, db: Db, cookie: str | None = Security(session_cookie)) -> Owner | None:
    owner = owner_for_cookie(db, cookie)
    if owner is not None:
        from_the_app(request)
    return owner


def current_owner(request: Request, db: Db, cookie: str | None = Security(session_cookie)) -> Owner:
    owner = owner_for_cookie(db, cookie)
    if owner is None:
        raise Refusal(401, "SIGN_IN", "Sign in first.")
    from_the_app(request)
    return owner


def agent_for_token(db: Session, token: str) -> Agent | None:
    return db.scalars(select(Agent).where(Agent.token_hash == digest(token), Agent.archived_at.is_(None))).one_or_none()


def current_agent(db: Db, creds: HTTPAuthorizationCredentials | None = Security(bearer)) -> Agent:
    agent = agent_for_token(db, creds.credentials) if creds else None
    if agent is None:
        raise Refusal(401, "TOKEN", "Missing or invalid agent key.", headers=CHALLENGE)
    return agent


def device_for_token(db: Session, token: str) -> DeviceRow | None:
    return db.scalars(select(DeviceRow).where(DeviceRow.token_hash == digest(token))).one_or_none()


def current_device(db: Db, creds: HTTPAuthorizationCredentials | None = Security(bearer)) -> DeviceRow:
    device = device_for_token(db, creds.credentials) if creds else None
    if device is None:
        raise Refusal(401, "TOKEN", "Missing or invalid device key.", headers=CHALLENGE)
    return device


OptionalOwner = Annotated[Owner | None, Depends(optional_owner)]
CurrentOwner = Annotated[Owner, Depends(current_owner)]
CurrentAgent = Annotated[Agent, Depends(current_agent)]
CurrentDevice = Annotated[DeviceRow, Depends(current_device)]
