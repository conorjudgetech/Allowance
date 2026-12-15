from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import AwareDatetime

from .. import money, service, views
from ..auth import CurrentOwner
from ..db import Db
from ..decisions import now_utc
from ..models import Resource as ResourceRow
from ..schemas import Resource, ResourceStatus, Size, Spending, Summary
from ..service import Svc, in_db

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


@router.post("/v1/resources/{resource_id}/keep", tags=["resources"], summary="Keep a resource for another period")
def keep(resource_id: UUID, db: Db, owner: CurrentOwner) -> Resource:
    service.keep(db, owner.id, resource_id)
    return views.resources(db, ResourceRow.id == resource_id)[0]


@router.post("/v1/resources/{resource_id}/release", tags=["resources"], summary="Delete a resource")
async def release(resource_id: UUID, s: Svc, owner: CurrentOwner) -> Resource:
    await in_db(s, lambda db: service.owners_resource(db, owner.id, resource_id))
    await service.release(s, resource_id, "released")
    return (await in_db(s, lambda db: views.resources(db, ResourceRow.id == resource_id)))[0]


@router.get("/v1/spending", tags=["spending"], summary="Get this month's spending")
def get_spending(db: Db, owner: CurrentOwner) -> Spending:
    return money.spending(db, owner, now_utc())


@router.get("/v1/summary", tags=["spending"], summary="Get a summary since a time")
def get_summary(since: AwareDatetime, db: Db, owner: CurrentOwner) -> Summary:
    return money.summary(db, owner, since, now_utc())
