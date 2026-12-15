import json
import threading
import time
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.routers import misc
from tests.authenticator import SoftPasskey
from tests.conftest import Live
from tests.helpers import approve, ask, claude, make_agent


def stream(url: str, headers: dict[str, str]) -> Iterator[tuple[str, dict[str, Any]]]:
    with (
        httpx.Client(trust_env=False, timeout=10) as http,
        http.stream("GET", f"{url}/v1/events", headers=headers) as r,
    ):
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        name = "message"
        for line in r.iter_lines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                yield name, json.loads(line[6:])


def cookie(client: TestClient) -> dict[str, str]:
    return {"Cookie": f"__Host-session={client.cookies['__Host-session']}"}


def later(seconds: float, work: Any, *args: Any) -> None:
    threading.Timer(seconds, work, args).start()


def test_the_owner_hears_each_ask_as_it_happens(live: Live, client: TestClient, owner: SoftPasskey) -> None:
    agent = claude(client)
    events = stream(live.url, cookie(client))
    assert next(events) == ("ready", {"kind": "ready"})
    later(0.3, ask, client, agent, "database", "S0")
    started = time.monotonic()
    name, event = next(events)
    assert name == event["kind"] == "request.created" and event["request_id"]
    assert (event["payload"]["outcome"], event["payload"]["status"], event["payload"]["size"]) == (
        "ASK",
        "PENDING",
        "S0",
    )
    assert time.monotonic() - started < 3


def test_the_stop_button_hears_the_switch_and_each_requests_status_only(
    live: Live, client: TestClient, owner: SoftPasskey
) -> None:
    agent = claude(client)
    waiting = ask(client, agent, "database", "S0").json()
    token = client.post("/v1/devices", json={"name": "Pi"}).json()["token"]
    events = stream(live.url, {"Authorization": f"Bearer {token}"})
    assert next(events) == ("ready", {"kind": "ready", "frozen": False, "pending": [waiting["request_id"]]})
    later(0.2, lambda: (make_agent(client, "Codex"), ask(client, agent, "database", "S0")))
    name, event = next(events)
    assert name == "request.created"
    assert event == {
        "id": event["id"],
        "kind": "request.created",
        "request_id": event["request_id"],
        "payload": {"status": "PENDING", "kind": "database", "size": "S0", "monthly_cents": 1380},
    }
    later(0.2, lambda: client.put("/v1/owner/freeze", json={"frozen": True}))
    name, event = next(events)
    assert (name, set(event)) == ("owner.frozen", {"id", "kind"})


@pytest.mark.parametrize("caller", ["device", "session"])
def test_a_stream_ends_when_its_caller_is_gone(
    live: Live, client: TestClient, owner: SoftPasskey, monkeypatch: pytest.MonkeyPatch, caller: str
) -> None:
    monkeypatch.setattr(misc, "KEEP_ALIVE", 0.3)
    device = client.post("/v1/devices", json={"name": "Pi"}).json()
    headers = {"Authorization": f"Bearer {device['token']}"} if caller == "device" else cookie(client)
    started, lines = time.monotonic(), 0
    with (
        httpx.Client(trust_env=False, timeout=10) as http,
        http.stream("GET", f"{live.url}/v1/events", headers=headers) as r,
    ):
        for _ in r.iter_lines():
            lines += 1
            if lines == 1:
                if caller == "device":
                    client.delete(f"/v1/devices/{device['device']['id']}")
                else:
                    client.post("/v1/auth/logout")
            assert time.monotonic() - started < 5, "the stream outlived its caller"


def test_a_stream_needs_a_session_or_a_device(live: Live, client: TestClient, owner: SoftPasskey) -> None:
    agent = claude(client)
    with httpx.Client(trust_env=False) as http:
        assert http.get(f"{live.url}/v1/events").status_code == 401
        assert http.get(f"{live.url}/v1/events", headers=agent).status_code == 401


def test_an_agent_waits_until_it_is_approved_and_created(live: Live, client: TestClient, owner: SoftPasskey) -> None:
    agent = claude(client)
    asked = ask(client, agent, "database", "S0").json()
    later(0.5, approve, client, asked["request_id"])
    started = time.monotonic()
    with httpx.Client(trust_env=False, timeout=30) as http:
        url = f"{live.url}/v1/agent/requests/{asked['request_id']}"
        r = http.get(url, params={"wait": 20}, headers=agent)
    assert r.json()["status"] == "CREATED" and r.json()["resource"]["status"] == "RUNNING"
    assert time.monotonic() - started < 5


def test_waiting_gives_up_after_the_seconds_asked(live: Live, client: TestClient, owner: SoftPasskey) -> None:
    agent = claude(client)
    asked = ask(client, agent, "database", "S0").json()
    started = time.monotonic()
    with httpx.Client(trust_env=False, timeout=30) as http:
        url = f"{live.url}/v1/agent/requests/{asked['request_id']}"
        r = http.get(url, params={"wait": 1}, headers=agent)
    assert r.json()["status"] == "PENDING" and 0.9 < time.monotonic() - started < 4
