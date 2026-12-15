from fastapi import APIRouter, Query

from .. import views
from ..auth import CurrentOwner
from ..db import Db
from ..models import Resource as ResourceRow
from ..schemas import Resource, ResourceStatus, Size
from ..service import Svc

router = APIRouter()


@router.get("/v1/catalogue", tags=["catalogue"], summary="List sizes and prices")
async def get_catalogue(s: Svc) -> list[Size]:
    return [views.size(item, price) for item, price in (await s.prices.all()).items()]


@router.get("/v1/resources", tags=["resources"], summary="List resources, newest first")
def list_resources(
    db: Db, owner: CurrentOwner, status: ResourceStatus | None = None, limit: int = Query(100, ge=1, le=500)
) -> list[Resource]:
    where = [ResourceRow.owner_id == owner.id]
    if status is not None:
        where.append(ResourceRow.status == status)
    return views.resources(db, *where, limit=limit)
