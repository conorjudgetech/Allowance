from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
from typing import Any
from uuid import uuid4

from allowance_rules import DUBLIN
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app import models as m
from app import money
from app.service import Services
from tests.authenticator import SoftPasskey
from tests.helpers import approve, ask, claude, mine, settle


def half_up(x: Fraction) -> int:
    return int(x + Fraction(1, 2)) if x >= 0 else -int(-x + Fraction(1, 2))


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


def test_months_and_days_are_dublins() -> None:
    assert money.month_of(datetime(2026, 12, 14, 9, tzinfo=UTC)) == (
        datetime(2026, 12, 1, tzinfo=UTC),
        datetime(2027, 1, 1, tzinfo=UTC),
    )
    assert money.month_of(datetime(2026, 3, 31, 23, 30, tzinfo=UTC)) == (
        datetime(2026, 3, 31, 23, tzinfo=UTC),
        datetime(2026, 4, 30, 23, tzinfo=UTC),
    )


def test_the_day_the_credit_runs_out() -> None:
    now, end = datetime(2026, 12, 10, 12, tzinfo=UTC), datetime(2027, 1, 1, tzinfo=UTC)
    unit, days = money.UNIT, [(date(2026, 12, d), 40 * money.UNIT) for d in range(1, 11)]
    assert money.runs_out_on(300, days, 400 * unit, 0, now, end) == date(2026, 12, 8)
    assert money.runs_out_on(0, days, 400 * unit, 10**6, now, end) is None
    assert money.runs_out_on(10_000, days, 400 * unit, 0, now, end) is None
    rate = 1_000_000
    assert money.runs_out_on(1000, days, 400 * unit, rate, now, end) == date(2026, 12, 10)
    assert money.runs_out_on(1000 + 12 * 100, days, 400 * unit, rate, now, end) == date(2026, 12, 11)
    assert money.runs_out_on(100_000, days, 400 * unit, rate, now, end) is None


def resources(engine: Engine, owner_id: str) -> list[dict[str, Any]]:
    with engine.connect() as c:
        rows = c.execute(text("SELECT * FROM resources WHERE owner_id = :o ORDER BY created_at"), {"o": owner_id})
        return [dict(r._mapping) for r in rows]


def test_spending_month_to_date_per_agent_and_per_day(
    client: TestClient, owner: SoftPasskey, services: Services, app_engine: Engine
) -> None:
    agent = claude(client)
    ask(client, agent, "database", "Basic", name=f"spend-{uuid4().hex[:6]}")
    server = ask(client, agent, "server", "B1", name=f"spend-{uuid4().hex[:6]}").json()
    approve(client, server["request_id"])
    settle(services)
    me = client.get("/v1/me").json()["id"]
    made = resources(app_engine, me)
    at = max(r["running_at"] for r in made) + timedelta(hours=50)
    start, end = money.month_of(at)
    with services.sessions() as db:
        spending = money.spending(db, db.get_one(m.Owner, me), at)

    def cost(until: datetime) -> Fraction:
        return sum(
            (
                Fraction(r["hourly_micro"] * int((until - max(start, r["running_at"])).total_seconds() * 10**6), 3600)
                / 10**6
                / 10_000
                for r in made
                if until > max(start, r["running_at"])
            ),
            Fraction(0),
        )

    assert spending.month == f"{at.astimezone(DUBLIN):%Y-%m}"
    assert abs(spending.spent_cents - half_up(cost(at))) <= 1
    assert spending.running_monthly_cents == 450 + 1241 and (spending.cap_cents, spending.credit_cents) == (
        10_000,
        13_000,
    )
    assert abs(spending.month_end_forecast_cents - half_up(cost(end))) <= 1
    assert spending.credit_runs_out_on is None
    [claude_code] = spending.per_agent
    assert (claude_code.name, claude_code.spent_cents, claude_code.running_monthly_cents) == (
        "Claude Code",
        spending.spent_cents,
        1691,
    )
    days = [d.date for d in spending.days]
    assert days[0] == start.astimezone(DUBLIN).date() and days[-1] == at.astimezone(DUBLIN).date()
    assert days == [days[0] + timedelta(days=i) for i in range(len(days))]
    assert abs(sum(d.spent_cents for d in spending.days) - spending.spent_cents) <= len(days)
    shown = client.get("/v1/spending").json()
    assert (shown["spent_cents"], shown["running_monthly_cents"]) == (0, 1691)
    assert shown["per_agent"][0]["name"] == "Claude Code"


def test_the_summary_since_a_time(client: TestClient, owner: SoftPasskey, services: Services) -> None:
    since = datetime.now(UTC) - timedelta(seconds=1)
    agent = claude(client)
    first = ask(client, agent, "database", "Basic", name=f"sum-{uuid4().hex[:6]}").json()
    ask(client, agent, "database", "S0")
    ask(client, agent, "gpu", "NC4as_T4_v3")
    settle(services)
    resource_id = client.get("/v1/resources").json()[0]["id"]
    client.post(f"/v1/resources/{resource_id}/release")
    summary = client.get("/v1/summary", params={"since": since.isoformat()}).json()
    assert {k: summary[k] for k in ("created", "asked", "refused", "released")} == {
        "created": 1,
        "asked": 1,
        "refused": 1,
        "released": 1,
    }
    assert summary["spent_cents"] == 0 and mine(client, agent, first["request_id"])["status"] == "RELEASED"
    assert client.get("/v1/summary", params={"since": "2026-12-01T00:00:00"}).status_code == 422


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
