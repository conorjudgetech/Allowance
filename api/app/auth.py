import hashlib
from typing import Annotated

from fastapi import Depends, Request, Security
from fastapi.security import APIKeyCookie
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .db import Db
from .errors import Refusal
from .models import Owner, SessionRow

# See also: https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie#cookie_prefixes
COOKIE = "__Host-session"
session_cookie = APIKeyCookie(name=COOKIE, auto_error=False, description="Set by passkey sign-in.")


def digest(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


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


OptionalOwner = Annotated[Owner | None, Depends(optional_owner)]
