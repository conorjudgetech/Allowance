import logging
from datetime import datetime

import anyio
from sqlalchemy import Connection, Engine, func, select
from sqlalchemy.orm import Session

from . import models as m
from . import service
from .decisions import now_utc
from .service import Services, in_db

LOCK = 0x616C6F70
EVERY = 30.0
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
