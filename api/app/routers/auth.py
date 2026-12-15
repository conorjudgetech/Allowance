from fastapi import APIRouter, Response, Security
from sqlalchemy import delete
from sqlalchemy.orm import Session

from .. import passkeys
from ..auth import CurrentOwner, OptionalOwner, digest, end_session, session_cookie, start_session
from ..db import Db
from ..models import Owner, SessionRow
from ..schemas import CeremonyOptions, CredentialIn, Me, RegisterIn, RegisterOptionsIn
from ..schemas import Passkey as PasskeyOut
from ..service import Svc

router = APIRouter(tags=["auth"])


def me(db: Session, owner: Owner) -> Me:
    return Me(
        id=owner.id,
        display_name=owner.display_name,
        created_at=owner.created_at,
        passkeys=[
            PasskeyOut(id=passkeys.b64(k.credential_id), created_at=k.created_at, last_used_at=k.last_used_at)
            for k in passkeys.owners_keys(db, owner.id)
        ],
    )


@router.post("/v1/auth/register/options", summary="Start sign-up")
def register_options(body: RegisterOptionsIn, db: Db, s: Svc, owner: OptionalOwner) -> CeremonyOptions:
    return CeremonyOptions(public_key=passkeys.register_options(db, s.settings, owner, body.display_name))


@router.post("/v1/auth/register/verify", status_code=201, summary="Finish sign-up")
def register_verify(body: RegisterIn, response: Response, db: Db, s: Svc, owner: OptionalOwner) -> Me:
    if owner is not None:
        passkeys.step_up(db, s.settings, owner, body.assertion, "Adding a passkey")
    owner = passkeys.register(db, s.settings, owner, body.credential)
    start_session(db, response, owner)
    db.commit()
    return me(db, owner)


@router.post("/v1/auth/login/options", summary="Start sign-in")
def login_options(db: Db, s: Svc) -> CeremonyOptions:
    return CeremonyOptions(public_key=passkeys.request_options(db, s.settings, passkeys.issue(db, "login"), None))


@router.post("/v1/auth/login/verify", summary="Finish sign-in")
def login_verify(body: CredentialIn, response: Response, db: Db, s: Svc) -> Me:
    owner = passkeys.sign_in(db, s.settings, body.credential)
    start_session(db, response, owner)
    db.commit()
    return me(db, owner)


@router.post("/v1/auth/step-up/options", summary="Start a passkey check")
def step_up_options(db: Db, s: Svc, owner: CurrentOwner) -> CeremonyOptions:
    challenge = passkeys.issue(db, "step_up", owner_id=owner.id)
    return CeremonyOptions(public_key=passkeys.request_options(db, s.settings, challenge, owner.id))


@router.post("/v1/auth/logout", status_code=204, summary="Sign out")
def logout(response: Response, db: Db, owner: CurrentOwner, cookie: str | None = Security(session_cookie)) -> None:
    db.execute(delete(SessionRow).where(SessionRow.id_hash == digest(cookie or "")))
    db.commit()
    end_session(response)


@router.get("/v1/me", summary="Get the signed-in owner")
def get_me(db: Db, owner: CurrentOwner) -> Me:
    return me(db, owner)
