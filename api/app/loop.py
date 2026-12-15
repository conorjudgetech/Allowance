import logging
from datetime import datetime, timedelta
from functools import partial

import anyio
from sqlalchemy import Connection, Engine, func, select
from sqlalchemy.orm import Session

from . import models as m
from . import service
from .decisions import now_utc
from .provision import ProvisionError
from .service import Services, in_db, let_go

LOCK = 0x616C6F70
EVERY = 30.0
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
        running = select(m.Resource.id).join(m.Owner, m.Owner.id == m.Resource.owner_id)
        due = running.where(m.Resource.status == "RUNNING", m.Resource.lease_until <= now)
        for rid in await in_db(s, lambda db: list(db.scalars(due))):
            await let_go(s, rid, "expired")
        stopped = running.where(m.Resource.status == "RUNNING", m.Owner.frozen_at.is_not(None))
        for rid in await in_db(s, lambda db: list(db.scalars(stopped))):
            await let_go(s, rid, "stopped")
        await clean_up(s, now)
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
