from uuid import UUID

import anyio
from fastapi import APIRouter
from sqlalchemy import delete, select

from .. import service, views
from ..auth import CurrentDevice, CurrentOwner, digest, new_token
from ..db import Db
from ..decisions import now_utc
from ..errors import Refusal, not_found
from ..models import DeviceRow, PushSubscriptionRow
from ..schemas import (
    Device,
    DeviceIn,
    DeviceToken,
    FreezeIn,
    Owner,
    OwnerUpdate,
    PushSubscription,
    PushSubscriptionIn,
    Stopped,
    VapidKey,
)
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


def device_view(d: DeviceRow) -> Device:
    return Device(id=d.id, name=d.name, created_at=d.created_at, last_seen_at=d.last_seen_at)


@router.get("/v1/devices", tags=["devices"], summary="List stop buttons")
def list_devices(db: Db, owner: CurrentOwner) -> list[Device]:
    rows = db.scalars(select(DeviceRow).where(DeviceRow.owner_id == owner.id).order_by(DeviceRow.created_at))
    return [device_view(d) for d in rows]


@router.post("/v1/devices", status_code=201, tags=["devices"], summary="Add a stop button")
def create_device(body: DeviceIn, db: Db, owner: CurrentOwner) -> DeviceToken:
    token = new_token("dev_")
    device = DeviceRow(owner_id=owner.id, name=body.name, token_hash=digest(token))
    db.add(device)
    db.commit()
    return DeviceToken(device=device_view(device), token=token)


@router.delete("/v1/devices/{device_id}", status_code=204, tags=["devices"], summary="Remove a stop button")
def delete_device(device_id: UUID, db: Db, owner: CurrentOwner) -> None:
    mine = (DeviceRow.id == device_id, DeviceRow.owner_id == owner.id)
    if db.scalars(delete(DeviceRow).where(*mine).returning(DeviceRow.id)).first() is None:
        raise not_found("stop button")
    db.commit()


@router.post("/v1/device/stop", tags=["devices"], summary="Stop every agent from a stop button")
async def device_stop(s: Svc, device: CurrentDevice) -> Stopped:
    await anyio.to_thread.run_sync(touch, s, device.id)
    owner = await service.stop(s, device.owner_id, "button")
    return Stopped(frozen=owner.frozen, frozen_at=owner.frozen_at)


def touch(s: service.Services, device_id: UUID) -> None:
    with s.sessions() as db:
        db.get_one(DeviceRow, device_id).last_seen_at = now_utc()
        db.commit()


@router.get("/v1/push/vapid-public-key", tags=["push"], summary="Get the push key")
def vapid_public_key(s: Svc) -> VapidKey:
    return VapidKey(key=s.push.public_key())


@router.post(
    "/v1/push-subscriptions", status_code=201, tags=["push"], summary="Turn on push notifications for a browser"
)
def subscribe(body: PushSubscriptionIn, db: Db, owner: CurrentOwner) -> PushSubscription:
    query = select(PushSubscriptionRow).where(PushSubscriptionRow.endpoint == body.endpoint)
    row = db.scalars(query).one_or_none() or PushSubscriptionRow(endpoint=body.endpoint, owner_id=owner.id)
    if row.owner_id != owner.id and (row.p256dh, row.auth) != (body.keys.p256dh, body.keys.auth):
        raise Refusal(409, "PUSH_ENDPOINT_TAKEN", "This push subscription belongs to another account.")
    row.owner_id, row.p256dh, row.auth = owner.id, body.keys.p256dh, body.keys.auth
    db.add(row)
    db.commit()
    return PushSubscription(id=row.id, endpoint=row.endpoint, created_at=row.created_at)
