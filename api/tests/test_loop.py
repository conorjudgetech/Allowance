import threading
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app import loop
from app.config import Settings
from app.main import create_app
from app.service import Services
from tests.authenticator import SoftPasskey
from tests.helpers import ask, claude, mine, settle


def tick(services: Services, at: datetime) -> bool:
    return anyio.run(loop.tick, services, at)


def room(client: TestClient, agent: dict[str, str]) -> int:
    check = client.post("/v1/agent/price", json={"kind": "server", "size": "B1"}, headers=agent)
    return int(check.json()["room_left_cents"])


def events(engine: Engine, owner_id: str, kind: str) -> list[dict[str, Any]]:
    with engine.connect() as c:
        rows = c.execute(
            text("SELECT payload FROM events WHERE owner_id = :o AND kind = :k ORDER BY id"), {"o": owner_id, "k": kind}
        )
        return [r[0] for r in rows]


def running(client: TestClient, services: Services, agent: dict[str, str], name: str) -> dict[str, Any]:
    asked = ask(client, agent, "database", "Basic", name=name).json()
    settle(services)
    seen = mine(client, agent, asked["request_id"])
    resource = seen["resource"]
    assert resource["status"] == "RUNNING", seen
    return dict(resource)


def test_a_waiting_ask_expires_after_ten_minutes_and_frees_its_room(
    client: TestClient, owner: SoftPasskey, services: Services, app_engine: Engine
) -> None:
    agent = claude(client)
    asked = ask(client, agent, "database", "S0").json()
    assert room(client, agent) == 5000 - 1380
    assert tick(services, datetime.now(UTC) + timedelta(minutes=9)) is True
    assert mine(client, agent, asked["request_id"])["status"] == "PENDING"
    tick(services, datetime.now(UTC) + timedelta(minutes=10, seconds=1))
    assert mine(client, agent, asked["request_id"])["status"] == "EXPIRED"
    assert room(client, agent) == 5000
    me = client.get("/v1/me").json()["id"]
    assert events(app_engine, me, "request.expired") == [{"status": "EXPIRED"}]


def test_only_one_replica_runs_a_pass(
    client: TestClient, owner: SoftPasskey, services: Services, app_engine: Engine
) -> None:
    agent = claude(client)
    asked = ask(client, agent, "database", "S0").json()
    with app_engine.connect() as other:
        assert other.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": loop.LOCK}).scalar_one()
        try:
            assert tick(services, datetime.now(UTC) + timedelta(minutes=11)) is False
        finally:
            other.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": loop.LOCK})
    with app_engine.connect() as c:
        status = c.execute(text("SELECT status FROM requests WHERE id = :r"), {"r": asked["request_id"]}).scalar_one()
        assert status == "PENDING"
    assert tick(services, datetime.now(UTC) + timedelta(minutes=11)) is True
    with app_engine.connect() as c:
        status = c.execute(text("SELECT status FROM requests WHERE id = :r"), {"r": asked["request_id"]}).scalar_one()
        assert status == "EXPIRED"


def test_the_loop_starts_with_the_app(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    ticked = threading.Event()

    async def tick(s: Services, now: datetime) -> bool:
        ticked.set()
        return True

    monkeypatch.setattr(loop, "tick", tick)
    with TestClient(create_app(settings)):
        assert ticked.wait(5)
