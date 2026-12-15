from fastapi import APIRouter

from .. import service, views
from ..auth import CurrentOwner
from ..db import Db
from ..schemas import Owner, OwnerUpdate
from ..service import Svc

router = APIRouter()


@router.get("/v1/owner", tags=["owner"], summary="Get the owner's settings")
def get_owner(owner: CurrentOwner) -> Owner:
    return views.owner(owner)


@router.patch("/v1/owner", tags=["owner"], summary="Change the limit for all agents")
def update_owner(body: OwnerUpdate, db: Db, s: Svc, owner: CurrentOwner) -> Owner:
    return views.owner(service.update_owner(db, s.settings, owner, body))
