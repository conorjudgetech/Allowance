from uuid import UUID

from fastapi import APIRouter, Query

from .. import service, views
from ..auth import CurrentOwner
from ..db import Db
from ..models import Request as RequestRow
from ..schemas import ApprovalIn, ApprovalOptions, Context, Request, Status
from ..service import Svc, in_db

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


@router.get("/v1/requests/{request_id}/context", summary="Preview an approval")
async def get_context(request_id: UUID, s: Svc, owner: CurrentOwner) -> Context:
    return await service.context(s, owner.id, request_id)


@router.post("/v1/requests/{request_id}/approval/options", summary="Start approving a request")
async def approval_options(request_id: UUID, s: Svc, owner: CurrentOwner) -> ApprovalOptions:
    return await service.approval_options(s, owner.id, request_id)


@router.post("/v1/requests/{request_id}/approval", summary="Approve a request with a passkey")
async def approve(request_id: UUID, body: ApprovalIn, s: Svc, owner: CurrentOwner) -> Request:
    await service.approve(s, owner.id, request_id, body)
    return await in_db(s, lambda db: views.one_request(db, owner.id, request_id))


@router.post("/v1/requests/{request_id}/decline", summary="Decline a request")
def decline(request_id: UUID, db: Db, owner: CurrentOwner) -> Request:
    service.decline(db, owner.id, request_id)
    return views.one_request(db, owner.id, request_id)
