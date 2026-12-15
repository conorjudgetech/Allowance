from fastapi import APIRouter, Response
from sqlalchemy.orm import Session

from .. import passkeys
from ..auth import CurrentOwner, OptionalOwner, start_session
from ..db import Db
from ..models import Owner
from ..schemas import CeremonyOptions, Me, RegisterIn, RegisterOptionsIn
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
    owner = passkeys.register(db, s.settings, owner, body.credential)
    start_session(db, response, owner)
    db.commit()
    return me(db, owner)


@router.get("/v1/me", summary="Get the signed-in owner")
def get_me(db: Db, owner: CurrentOwner) -> Me:
    return me(db, owner)
