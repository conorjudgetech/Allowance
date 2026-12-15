from uuid import uuid4

from fastapi.testclient import TestClient

from app.service import Services
from tests.authenticator import SoftPasskey
from tests.helpers import ask, claude, settle


def test_the_slip_counts_the_room_left_without_its_own_hold(
    client: TestClient, owner: SoftPasskey, services: Services
) -> None:
    agent = claude(client)
    ask(client, agent, "database", "Basic", name=f"slip-{uuid4().hex[:6]}")
    settle(services)
    waiting = ask(client, agent, "database", "S0").json()
    slip = client.get(f"/v1/requests/{waiting['request_id']}/context").json()
    assert (slip["room_left_cents"], slip["share_of_room_pct"]) == (5000 - 450, 30)
    refused = ask(client, agent, "server", "P1v3").json()
    slip = client.get(f"/v1/requests/{refused['request_id']}/context").json()
    assert (slip["room_left_cents"], slip["share_of_room_pct"]) == (5000 - 450 - 1380, 328)
    assert slip["cheaper"]["size"] == "B2" and slip["request"]["status"] == "DENIED"
    smallest = ask(client, agent, "server", "B1").json()
    assert client.get(f"/v1/requests/{smallest['request_id']}/context").json()["cheaper"] is None
