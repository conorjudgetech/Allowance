import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import anyio
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app import loop, service
from app.config import Settings
from app.main import create_app
from app.provision import FakeProvisioner, ProvisionError
from app.service import Services
from tests.authenticator import SoftPasskey
from tests.helpers import approve, ask, claude, mine, settle, unique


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


def test_what_expires_is_deleted_and_its_room_freed(
    client: TestClient, owner: SoftPasskey, services: Services, fake: FakeProvisioner, app_engine: Engine
) -> None:
    agent, name = claude(client), unique("expire-me")
    resource = running(client, services, agent, name)
    assert room(client, agent) == 5000 - 450
    lease = datetime.fromisoformat(resource["lease_until"])
    tick(services, lease - timedelta(seconds=1))
    assert resource["azure_id"] in fake.running
    tick(services, lease)
    assert resource["azure_id"] not in fake.running
    [gone] = client.get("/v1/resources").json()
    assert gone["status"] == "RELEASED" and gone["released_at"]
    assert mine(client, agent, resource["request_id"])["status"] == "RELEASED"
    assert room(client, agent) == 5000
    me = client.get("/v1/me").json()["id"]
    assert [e["name"] for e in events(app_engine, me, "resource.expired")] == [f"agt-{name}"]


def test_a_stopped_owners_leftovers_are_deleted_by_the_loop(
    client: TestClient, owner: SoftPasskey, services: Services, fake: FakeProvisioner, owner_engine: Engine
) -> None:
    agent = claude(client)
    resource = running(client, services, agent, unique("left-over"))
    me = client.get("/v1/me").json()["id"]
    with owner_engine.begin() as c:
        c.execute(text("UPDATE owners SET frozen_at = now() WHERE id = :o"), {"o": me})
    tick(services, datetime.now(UTC))
    assert resource["azure_id"] not in fake.running
    assert client.get("/v1/resources").json()[0]["status"] == "RELEASED"


def test_a_creation_that_never_finished_is_cleaned_up(
    client: TestClient, owner: SoftPasskey, services: Services, fake: FakeProvisioner, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = claude(client)

    async def never(s: Services, request_id: UUID) -> None:
        return None

    monkeypatch.setattr(service, "create", never)
    asked = ask(client, agent, "database", "Basic", name=unique("half-made")).json()
    with services.sessions() as db:
        spec = service.begin(db, fake, UUID(asked["request_id"]), 6163)
    fake.running[fake.azure_id(spec)] = spec
    tick(services, datetime.now(UTC) + timedelta(minutes=14))
    assert client.get("/v1/resources").json()[0]["status"] == "CREATING"
    tick(services, datetime.now(UTC) + timedelta(minutes=16))
    [resource] = client.get("/v1/resources").json()
    assert resource["status"] == "FAILED" and fake.azure_id(spec) not in fake.running
    assert mine(client, agent, asked["request_id"])["status"] == "EXPIRED"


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


def test_an_approved_smaller_one_expires_on_its_own_lease(
    client: TestClient, owner: SoftPasskey, services: Services, fake: FakeProvisioner
) -> None:
    agent = claude(client)
    asked = ask(client, agent, "database", "S0", name=unique("smaller")).json()
    approve(client, asked["request_id"], size="Basic")
    settle(services)
    resource = mine(client, agent, asked["request_id"])["resource"]
    tick(services, datetime.fromisoformat(resource["lease_until"]))
    assert resource["azure_id"] not in fake.running
    assert room(client, agent) == 5000


def test_what_azure_could_not_delete_yet_is_deleted_by_the_loop(
    client: TestClient, owner: SoftPasskey, services: Services, fake: FakeProvisioner, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = claude(client)
    attempts: list[str] = []

    async def unreachable(azure_id: str) -> None:
        attempts.append(azure_id)
        if len(attempts) < 3:
            raise ProvisionError("Azure is not answering.")

    monkeypatch.setattr(fake, "fail_with", "Azure is not answering.")
    monkeypatch.setattr(fake, "delete", unreachable)
    asked = ask(client, agent, "database", "Basic", name=unique("stuck")).json()
    settle(services)
    assert client.get("/v1/resources").json()[0]["status"] == "CREATING" and len(attempts) == 1
    tick(services, datetime.now(UTC) + timedelta(minutes=16))
    assert client.get("/v1/resources").json()[0]["status"] == "CREATING" and len(attempts) == 2
    tick(services, datetime.now(UTC) + timedelta(minutes=17))
    assert client.get("/v1/resources").json()[0]["status"] == "FAILED" and len(attempts) == 3
    assert mine(client, agent, asked["request_id"])["status"] == "EXPIRED"


def test_the_loop_starts_with_the_app(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    ticked = threading.Event()

    async def tick(s: Services, now: datetime) -> bool:
        ticked.set()
        return True

    monkeypatch.setattr(loop, "tick", tick)
    with TestClient(create_app(settings)):
        assert ticked.wait(5)
