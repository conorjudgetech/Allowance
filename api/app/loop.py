import logging
from datetime import datetime, time, timedelta
from functools import partial
from uuid import UUID

import anyio
from allowance_rules import DUBLIN, euro
from sqlalchemy import Connection, Engine, exists, func, select
from sqlalchemy.orm import Session

from . import models as m
from . import money, service
from .decisions import now_utc
from .events import emit
from .provision import ProvisionError
from .service import Services, in_db, let_go

LOCK = 0x616C6F70
EVERY = 30.0
DAY = timedelta(days=1)
MORNING = time(8)
GRACE = timedelta(minutes=5)
log = logging.getLogger("allowance")


async def run(s: Services, every: float = EVERY) -> None:
    while True:
        try:
            await tick(s, now_utc())
        except Exception:
            log.exception("the background loop failed; it runs again in %s seconds", every)
        await anyio.sleep(every)


async def tick(s: Services, now: datetime) -> bool:
    held = await anyio.to_thread.run_sync(take_lock, s.engine)
    if held is None:
        return False
    try:
        await in_db(s, lambda db: expire(db, now))
        for owner_id, message in await in_db(s, lambda db: remind(db, now)):
            await anyio.to_thread.run_sync(s.push.send, owner_id, message)
        running = select(m.Resource.id).join(m.Owner, m.Owner.id == m.Resource.owner_id)
        due = running.where(m.Resource.status == "RUNNING", m.Resource.lease_until <= now)
        for rid in await in_db(s, lambda db: list(db.scalars(due))):
            await let_go(s, rid, "expired")
        stopped = running.where(m.Resource.status == "RUNNING", m.Owner.frozen_at.is_not(None))
        for rid in await in_db(s, lambda db: list(db.scalars(stopped))):
            await let_go(s, rid, "stopped")
        await clean_up(s, now)
        for owner_id, message in await in_db(s, lambda db: summaries(db, now)):
            await anyio.to_thread.run_sync(s.push.send, owner_id, message)
    finally:
        await anyio.to_thread.run_sync(drop_lock, held)
    return True


# See also: https://www.postgresql.org/docs/current/explicit-locking.html#ADVISORY-LOCKS
def take_lock(engine: Engine) -> Connection | None:
    connection = engine.connect().execution_options(isolation_level="AUTOCOMMIT")
    if connection.scalar(select(func.pg_try_advisory_lock(LOCK))):
        return connection
    connection.close()
    return None


def drop_lock(connection: Connection) -> None:
    try:
        connection.scalar(select(func.pg_advisory_unlock(LOCK)))
    finally:
        connection.close()


def expire(db: Session, now: datetime) -> None:
    late = (m.Request.status.in_(m.WAITING), m.Request.expires_at <= now)
    for owner_id in db.scalars(select(m.Request.owner_id).where(*late).distinct()).all():
        service.lock_owner(db, owner_id)
        service.sweep(db, owner_id, now)
        db.commit()


def remind(db: Session, now: datetime) -> list[tuple[UUID, dict[str, str]]]:
    soon = (
        m.Resource.status == "RUNNING",
        m.Resource.reminded_at.is_(None),
        m.Resource.lease_until > now,
        m.Resource.lease_until <= now + DAY,
    )
    messages = []
    for owner_id in db.scalars(select(m.Resource.owner_id).where(*soon).distinct()).all():
        service.lock_owner(db, owner_id)
        rows = db.scalars(
            select(m.Resource).where(m.Resource.owner_id == owner_id, *soon).execution_options(populate_existing=True)
        )
        for r in rows:
            r.reminded_at = now
            emit(db, owner_id, "resource.expiring", r.request_id, resource_id=r.id, lease_until=r.lease_until)
            when = r.lease_until.astimezone(DUBLIN)
            messages.append(
                (
                    owner_id,
                    {
                        "title": f"{r.name} expires tomorrow",
                        "body": f"Deleted on {when:%a %d %b} at {when:%H:%M} unless you keep it.",
                        "url": "/resources",
                        "request_id": str(r.request_id),
                    },
                )
            )
        db.commit()
    return messages


async def clean_up(s: Services, now: datetime) -> None:
    stale = (
        select(m.Resource)
        .join(m.Request, m.Request.id == m.Resource.request_id)
        .where(m.Resource.status == "CREATING", m.Request.expires_at <= now - GRACE)
    )
    why = "Creation timed out."
    for r in await in_db(s, lambda db: list(db.scalars(stale))):
        try:
            await s.provisioner.delete(r.azure_id)
        except ProvisionError as e:
            log.warning("%s was not deleted yet: %s", r.name, e)
            continue
        await in_db(s, partial(service.failed, request_id=r.request_id, why=why))


def summaries(db: Session, now: datetime) -> list[tuple[UUID, dict[str, str]]]:
    local = now.astimezone(DUBLIN)
    if local.time() < MORNING:
        return []
    today = local.date().isoformat()
    sent = select(m.Event.id).where(
        m.Event.owner_id == m.Owner.id, m.Event.kind == "summary", m.Event.payload["date"].astext == today
    )
    messages = []
    for owner in db.scalars(select(m.Owner).where(~exists(sent))).all():
        night = money.summary(db, owner, now - DAY, now)
        emit(db, owner.id, "summary", date=today, **night.model_dump(mode="json"))
        if night.created or night.asked or night.refused or night.released or night.spent_cents:
            body = (
                f"{night.created} created, {night.asked} needed approval, {night.refused} refused, "
                f"{night.released} deleted, {euro(night.spent_cents)} spent."
            )
            messages.append((owner.id, {"title": "Daily summary", "body": body, "url": "/"}))
    db.commit()
    return messages
