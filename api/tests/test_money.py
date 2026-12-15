from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient

from app import models as m
from app import money
from app.service import Services
from tests.authenticator import SoftPasskey
from tests.helpers import ask, claude, settle


def ran(hourly: int, start: datetime, end: datetime | None = None) -> m.Resource:
    return m.Resource(hourly_micro=hourly, running_at=start, released_at=end, monthly_cents=1, status="RUNNING")


def test_cost_is_running_time_times_the_hourly_price() -> None:
    t = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
    b1 = ran(17_000, t)
    assert money.cents(money.raw_cost(b1, t, t + timedelta(hours=10))) == 17
    assert money.cents(money.raw_cost(b1, t - timedelta(days=1), t + timedelta(minutes=30))) == 1
    assert money.raw_cost(b1, t - timedelta(days=1), t) == 0
    gone = ran(17_000, t, t + timedelta(hours=2))
    assert money.cents(money.raw_cost(gone, t, t + timedelta(days=30))) == 3
    assert money.cost_so_far(ran(17_000, t), t + timedelta(days=730 / 24)) == 1241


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
