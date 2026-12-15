import asyncio
import contextlib
import json
import logging
from collections import defaultdict
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import psycopg
from fastapi.encoders import jsonable_encoder
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from .models import Event


def emit(db: Session, owner_id: UUID, kind: str, /, request_id: UUID | None = None, **payload: Any) -> None:
    db.add(Event(owner_id=owner_id, kind=kind, request_id=request_id, payload=jsonable_encoder(payload)))


# See also: https://www.psycopg.org/psycopg3/docs/advanced/async.html#asynchronous-notifications
class Hub:
    def __init__(self, url: str) -> None:
        self.dsn = make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)
        self.queues: defaultdict[UUID, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    async def run(self) -> None:
        while True:
            try:
                async with await psycopg.AsyncConnection.connect(self.dsn, autocommit=True) as conn:
                    await conn.execute("LISTEN allowance")
                    async for note in conn.notifies():
                        event = json.loads(note.payload)
                        for queue in list(self.queues.get(UUID(event["owner_id"]), ())):
                            queue.put_nowait(event)
            except (psycopg.Error, OSError) as e:
                logging.getLogger("allowance").warning("LISTEN lost (%s); retrying", e)
                await asyncio.sleep(2)

    @contextlib.contextmanager
    def subscribe(self, owner_id: UUID) -> Iterator[asyncio.Queue[dict[str, Any]]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.queues[owner_id].add(queue)
        try:
            yield queue
        finally:
            self.queues[owner_id].discard(queue)
            if not self.queues[owner_id]:
                del self.queues[owner_id]
