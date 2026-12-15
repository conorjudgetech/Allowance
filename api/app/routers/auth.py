from fastapi import APIRouter

from .. import passkeys
from ..auth import OptionalOwner
from ..db import Db
from ..schemas import CeremonyOptions, RegisterOptionsIn
from ..service import Svc

router = APIRouter(tags=["auth"])


@router.post("/v1/auth/register/options", summary="Start sign-up")
def register_options(body: RegisterOptionsIn, db: Db, s: Svc, owner: OptionalOwner) -> CeremonyOptions:
    return CeremonyOptions(public_key=passkeys.register_options(db, s.settings, owner, body.display_name))
