from uuid import UUID

from fastapi import APIRouter, Query

from .. import views
from ..auth import CurrentOwner
from ..db import Db
from ..models import Request as RequestRow
from ..schemas import Request, Status

router = APIRouter(tags=["requests"])


@router.get("/v1/requests", summary="List requests, newest first")
def list_requests(
    db: Db,
    owner: CurrentOwner,
    status: Status | None = None,
    agent_id: UUID | None = None,
    limit: int = Query(100, ge=1, le=500),
) -> list[Request]:
    where = [RequestRow.owner_id == owner.id]
    if status is not None:
        where.append(RequestRow.status == status)
    if agent_id is not None:
        where.append(RequestRow.agent_id == agent_id)
    return views.requests(db, *where, limit=limit)


@router.get("/v1/requests/{request_id}", summary="Get a request")
def get_request(request_id: UUID, db: Db, owner: CurrentOwner) -> Request:
    return views.one_request(db, owner.id, request_id)
