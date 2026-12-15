import json
import os
import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import anyio
import http_ece
import pytest
from allowance_rules import DUBLIN
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from py_vapid import Vapid
from sqlalchemy import Engine, text

from app import loop
from app.config import Settings
from app.main import create_app
from app.service import Services
from tests.authenticator import b64
from tests.conftest import sign_up, with_fakes
from tests.helpers import ask, claude, mine, next_morning, settle, unique


class PushService:
    def __init__(self) -> None:
        self.status, self.sent = 201, []

    def post(self, url: str, data: bytes, headers: dict[str, str], timeout: float, **_: Any) -> SimpleNamespace:
        self.sent.append((url, data, headers))
        return SimpleNamespace(status_code=self.status, reason="", text="", headers={})


Phone = tuple[TestClient, PushService, Vapid, Services]


@pytest.fixture
def phone(settings: Settings) -> Iterator[Phone]:
    vapid = Vapid()
    vapid.generate_keys()
    private = b64(vapid.private_key.private_numbers().private_value.to_bytes(32, "big"))
    app = with_fakes(
        create_app(
            replace(settings, vapid_private_key=private, public_api_url="https://api.allowance.example"),
            background_loop=False,
        )
    )
    services: Services = app.state.services
    services.push.http = PushService()
    with TestClient(app, base_url="https://testserver") as client:
        yield client, services.push.http, vapid, services


def subscribe(client: TestClient) -> tuple[ec.EllipticCurvePrivateKey, bytes, dict[str, Any]]:
    key, auth = ec.generate_private_key(ec.SECP256R1()), os.urandom(16)
    point = key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    endpoint = f"https://web.push.apple.com/{uuid.uuid4().hex}"
    body = {"endpoint": endpoint, "keys": {"p256dh": b64(point), "auth": b64(auth)}}
    r = client.post("/v1/push-subscriptions", json=body)
    assert r.status_code == 201
    return key, auth, {**r.json(), "keys": body["keys"]}


def read(sent: tuple[str, bytes, dict[str, str]], key: ec.EllipticCurvePrivateKey, auth: bytes) -> dict[str, Any]:
    return dict(json.loads(http_ece.decrypt(sent[1], private_key=key, auth_secret=auth, version="aes128gcm")))


def test_the_public_key_is_derived_from_the_private_one(phone: Phone) -> None:
    client, _, vapid, _ = phone
    point = vapid.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    assert client.get("/v1/push/vapid-public-key").json() == {"key": b64(point)}


def test_no_key_means_push_is_off(client: TestClient) -> None:
    assert client.get("/v1/push/vapid-public-key").json() == {"key": None}


def test_an_ask_buzzes_the_phone_and_what_is_allowed_does_not(phone: Phone) -> None:
    client, service, _, services = phone
    sign_up(client)
    key, auth, subscription = subscribe(client)
    agent = claude(client)
    ask(client, agent, "database", "Basic")
    settle(services)
    assert service.sent == []
    asked = ask(client, agent, "database", "S0", reason="Staging database for the API tests.").json()
    settle(services)
    [sent] = service.sent
    url, _, headers = sent
    assert url == subscription["endpoint"]
    assert (headers["Urgency"], headers["TTL"], headers["Topic"]) == (
        "high",
        "600",
        asked["request_id"].replace("-", ""),
    )
    assert headers["Authorization"].startswith("vapid t=")
    assert read(sent, key, auth) == {
        "title": "Approve a database for Claude Code?",
        "body": "S0, €13.80 a month. Staging database for the API tests.",
        "url": f"/approve/{asked['request_id']}",
        "request_id": asked["request_id"],
    }


def test_a_loop_is_pushed(phone: Phone) -> None:
    client, service, _, services = phone
    sign_up(client)
    key, auth, _ = subscribe(client)
    agent = claude(client)
    for i in (1, 2, 3):
        ask(client, agent, "database", "Basic", name=unique(f"loop-{i}"))
        settle(services)
    [sent] = service.sent
    assert read(sent, key, auth) == {
        "title": "Claude Code is paused",
        "body": "Claude Code asked for the same database 3 times in 1 minute. It looks stuck, so it's paused.",
        "url": "/agents",
    }


def test_the_day_before_it_expires_and_the_morning_summary(phone: Phone) -> None:
    client, service, _, services = phone
    sign_up(client)
    key, auth, subscription = subscribe(client)
    agent = claude(client)
    name = unique("tomorrow")
    asked = ask(client, agent, "database", "Basic", name=name).json()
    settle(services)
    resource = mine(client, agent, asked["request_id"])["resource"]
    lease = datetime.fromisoformat(resource["lease_until"])
    anyio.run(loop.tick, services, lease - timedelta(hours=20))
    anyio.run(loop.tick, services, lease - timedelta(hours=19))

    def pushed(url: str) -> list[dict[str, Any]]:
        said = [read(s, key, auth) for s in service.sent if s[0] == subscription["endpoint"]]
        return [m for m in said if m["url"] == url]

    [reminder] = pushed("/resources")
    when = lease.astimezone(DUBLIN)
    assert reminder == {
        "title": f"agt-{name} expires tomorrow",
        "body": f"Deleted on {when:%a %d %b} at {when:%H:%M} unless you keep it.",
        "url": "/resources",
        "request_id": asked["request_id"],
    }
    anyio.run(loop.tick, services, next_morning(datetime.now(UTC)))
    summary = pushed("/")[-1]
    assert summary["title"] == "Daily summary"
    assert summary["body"].startswith("1 created, 0 needed approval, 0 refused, 0 deleted, €")


def test_a_subscription_the_push_service_has_forgotten_is_deleted(phone: Phone, owner_engine: Engine) -> None:
    client, service, _, services = phone
    sign_up(client)
    _, _, subscription = subscribe(client)
    service.status = 410
    ask(client, claude(client), "database", "S0")
    settle(services)
    with owner_engine.connect() as c:
        gone = c.execute(text("SELECT count(*) FROM push_subscriptions WHERE id = :s"), {"s": subscription["id"]})
        assert gone.scalar_one() == 0


def test_only_a_browsers_push_service_and_only_from_its_own_browser(client: TestClient) -> None:
    sign_up(client)
    _, _, alices = subscribe(client)
    keys = {"p256dh": "BPeer", "auth": "secret"}
    for endpoint in (
        "https://attacker.example/push",
        "https://169.254.169.254/metadata",
        "https://web.push.apple.com.attacker.example/push",
        "http://web.push.apple.com/push",
    ):
        r = client.post("/v1/push-subscriptions", json={"endpoint": endpoint, "keys": keys})
        assert r.status_code == 422, endpoint
    for endpoint in (
        "https://fcm.googleapis.com/fcm/send/abc:def",
        "https://updates.push.services.mozilla.com/wpush/v2/gAAAA",
        "https://wns2-db5p.notify.windows.com/w/?token=BQYAAA",
    ):
        endpoint += uuid.uuid4().hex
        assert client.post("/v1/push-subscriptions", json={"endpoint": endpoint, "keys": keys}).status_code == 201
    client.cookies.clear()
    sign_up(client, "Carol")
    r = client.post("/v1/push-subscriptions", json={"endpoint": alices["endpoint"], "keys": keys})
    assert (r.status_code, r.json()["code"]) == (409, "PUSH_ENDPOINT_TAKEN")
    moved = client.post("/v1/push-subscriptions", json={"endpoint": alices["endpoint"], "keys": alices["keys"]})
    assert moved.status_code == 201 and moved.json()["id"] == alices["id"]
