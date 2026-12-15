from fastapi import APIRouter

from .. import service, views
from ..auth import CurrentOwner
from ..db import Db
from ..schemas import FreezeIn, Owner, OwnerUpdate
from ..service import Svc, in_db

router = APIRouter()


@router.get("/v1/owner", tags=["owner"], summary="Get the owner's settings")
def get_owner(owner: CurrentOwner) -> Owner:
    return views.owner(owner)


@router.patch("/v1/owner", tags=["owner"], summary="Change the limit for all agents")
def update_owner(body: OwnerUpdate, db: Db, s: Svc, owner: CurrentOwner) -> Owner:
    return views.owner(service.update_owner(db, s.settings, owner, body))


@router.put("/v1/owner/freeze", tags=["owner"], summary="Stop or restart every agent")
async def set_freeze(body: FreezeIn, s: Svc, owner: CurrentOwner) -> Owner:
    if body.frozen:
        return views.owner(await service.stop(s, owner.id, "phone"))
    return views.owner(await in_db(s, lambda db: service.restart(db, s.settings, owner.id, body.assertion)))
