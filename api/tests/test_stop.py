from typing import Any

from fastapi.testclient import TestClient

from app.provision import FakeProvisioner
from app.service import Services
from tests.authenticator import SoftPasskey
from tests.conftest import Hold, step_up
from tests.helpers import (
    approve,
    ask,
    claude,
    library_refuses_creating_while_stopped,
    library_says,
    mine,
    settle,
    unique,
)


def running_pair(client: TestClient, services: Services, agent: dict[str, str]) -> list[dict[str, Any]]:
    db = ask(client, agent, "database", "Basic", name=unique("stop-db")).json()
    server = ask(client, agent, "server", "B1", name=unique("stop-web")).json()
    assert server["status"] == "PENDING"
    assert approve(client, server["request_id"]).status_code == 200
    settle(services)
    made = [mine(client, agent, r["request_id"])["resource"] for r in (db, server)]
    assert [r["status"] for r in made] == ["RUNNING", "RUNNING"]
    return made


def test_stop_deletes_everything_running_and_nothing_more_can_happen(
    client: TestClient, owner: SoftPasskey, services: Services, fake: FakeProvisioner
) -> None:
    agent = claude(client)
    made = running_pair(client, services, agent)
    waiting = ask(client, agent, "database", "S0").json()
    stopped = client.put("/v1/owner/freeze", json={"frozen": True})
    assert stopped.status_code == 200 and stopped.json()["frozen"] is True and stopped.json()["frozen_at"]
    settle(services)
    assert not {r["azure_id"] for r in made} & set(fake.running)
    assert {r["status"] for r in client.get("/v1/resources").json()} == {"RELEASED"}
    refused = ask(client, agent, "database", "Basic").json()
    assert refused["outcome"] == "DENY" and refused["reasons"][0]["code"] == "FROZEN"
    assert refused["reasons"][0]["message"] == library_says(frozen=True, kind="database", size="Basic", cents=450)[0]
    r = approve(client, waiting["request_id"])
    assert (r.status_code, r.json()["code"]) == (409, "FROZEN")
    resource_id = client.get("/v1/resources").json()[0]["id"]
    assert client.post(f"/v1/resources/{resource_id}/keep").json()["code"] == "FROZEN"


def test_restarting_needs_face_id(client: TestClient, owner: SoftPasskey) -> None:
    agent = claude(client)
    client.put("/v1/owner/freeze", json={"frozen": True})
    r = client.put("/v1/owner/freeze", json={"frozen": False})
    assert (r.status_code, r.json()["code"]) == (403, "STEP_UP_REQUIRED")
    r = client.put("/v1/owner/freeze", json={"frozen": False, "assertion": step_up(client)})
    assert r.json()["frozen"] is False and r.json()["frozen_at"] is None
    assert ask(client, agent, "database", "Basic").json()["outcome"] == "ALLOW"


def test_a_used_step_up_cannot_be_used_again(client: TestClient, owner: SoftPasskey) -> None:
    assertion = step_up(client)
    client.put("/v1/owner/freeze", json={"frozen": True})
    assert client.put("/v1/owner/freeze", json={"frozen": False, "assertion": assertion}).status_code == 200
    client.put("/v1/owner/freeze", json={"frozen": True})
    assert client.put("/v1/owner/freeze", json={"frozen": False, "assertion": assertion}).status_code == 401


def test_the_stop_button_stops_everything_and_can_never_restart(
    client: TestClient, owner: SoftPasskey, services: Services, fake: FakeProvisioner
) -> None:
    agent = claude(client)
    made = running_pair(client, services, agent)
    created = client.post("/v1/devices", json={"name": "Raspberry Pi"})
    assert created.status_code == 201
    device, token = created.json()["device"], created.json()["token"]
    assert token.startswith("dev_") and set(device) == {"id", "name", "created_at", "last_seen_at"}
    pi = {"Authorization": f"Bearer {token}"}
    cookies = dict(client.cookies)
    client.cookies.clear()
    r = client.post("/v1/device/stop", headers=pi)
    assert r.status_code == 200 and r.json()["frozen"] is True
    settle(services)
    assert not {m["azure_id"] for m in made} & set(fake.running)
    assert client.put("/v1/owner/freeze", json={"frozen": False}, headers=pi).status_code == 401
    assert client.get("/v1/agent/resources", headers=pi).status_code == 401
    client.cookies.update(cookies)
    assert client.get("/v1/owner").json()["frozen"] is True
    [listed] = client.get("/v1/devices").json()
    assert listed["name"] == "Raspberry Pi" and listed["last_seen_at"]
    assert client.delete(f"/v1/devices/{device['id']}").status_code == 204
    assert client.post("/v1/device/stop", headers=pi).status_code == 401
    assert client.delete(f"/v1/devices/{device['id']}").status_code == 404


def test_what_is_being_created_when_you_stop_is_deleted(
    client: TestClient, owner: SoftPasskey, services: Services, fake: FakeProvisioner, hold: Hold
) -> None:
    agent = claude(client)
    asked = ask(client, agent, "database", "Basic", name=unique("in-flight")).json()
    assert hold.started.wait(10)
    client.put("/v1/owner/freeze", json={"frozen": True})
    hold.release()
    settle(services)
    failed = mine(client, agent, asked["request_id"])
    assert (failed["status"], failed["resource"]["status"]) == ("FAILED", "FAILED")
    assert failed["resource"]["azure_id"] not in fake.running
    assert failed["reasons"][-1]["message"] == library_refuses_creating_while_stopped()
