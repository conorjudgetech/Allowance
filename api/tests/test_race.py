import hashlib
import os
import secrets
import threading
from collections.abc import Callable
from uuid import uuid4

import httpx
import psycopg
import pytest
from sqlalchemy.engine import make_url

from app.service import Services
from tests.conftest import Live
from tests.helpers import settle

RUNS = int(os.environ.get("RACE_RUNS", "5"))
N, ROOM_FOR, BASIC = 50, 5, 450
HOLD = """INSERT INTO requests (owner_id, agent_id, idempotency_key, kind, size, region, name, monthly_cents, currency,
    outcome, status, created_at, expires_at)
    VALUES (%s, %s, %s, 'database', 'Basic', 'northeurope', %s, 450, 'EUR', 'ALLOW', 'APPROVED', now(),
            now() + interval '10 minutes')"""


def dsn(url: str) -> str:
    return make_url(url).set(drivername="postgresql").render_as_string(False)


def owner_with_agents(url: str, agents: int) -> tuple[str, list[tuple[str, str]]]:
    with psycopg.connect(dsn(url), autocommit=True) as c:
        owner = c.execute(
            "INSERT INTO owners (display_name, monthly_cap_cents) VALUES ('Race', %s) RETURNING id", (ROOM_FOR * BASIC,)
        ).fetchone()[0]
        made = []
        for i in range(agents):
            key = f"alw_{secrets.token_urlsafe(32)}"
            agent = c.execute(
                "INSERT INTO agents (owner_id, name, token_hash, monthly_limit_cents, per_resource_limit_cents,"
                " ask_above_cents, kinds, max_per_hour) VALUES (%s, %s, %s, 100000, 1000, 1000, '{database}', 1000)"
                " RETURNING id",
                (owner, f"Agent {i}", hashlib.sha256(key.encode()).digest()),
            ).fetchone()[0]
            made.append((str(agent), key))
        return str(owner), made


def at_once(work: Callable[[int], str]) -> list[str]:
    barrier, said, lock = threading.Barrier(N), [], threading.Lock()

    def one(i: int) -> None:
        barrier.wait()
        outcome = work(i)
        with lock:
            said.append(outcome)

    threads = [threading.Thread(target=one, args=(i,)) for i in range(N)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return said


def race_in_the_database(url: str) -> tuple[int, int]:
    owner, [(agent, _)] = owner_with_agents(url, 1)

    def insert(i: int) -> str:
        with psycopg.connect(dsn(url), autocommit=True) as conn:
            try:
                conn.execute(HOLD, (owner, agent, f"race-{i}-{uuid4()}", f"agt-race-{uuid4().hex[:12]}"))
                return "through"
            except psycopg.Error as e:
                return "refused" if "refused by the database" in str(e) else f"error: {e}"

    said = at_once(insert)
    assert [s for s in said if s.startswith("error")] == []
    with psycopg.connect(dsn(url)) as c:
        held = c.execute("SELECT held_cents(%s)", (owner,)).fetchone()[0]
    return said.count("through"), held


@pytest.mark.parametrize("run", range(RUNS))
def test_exactly_five_of_fifty_get_through_the_database(database: dict[str, str], run: int) -> None:
    assert race_in_the_database(database["app"]) == (ROOM_FOR, ROOM_FOR * BASIC)


def test_with_the_trigger_dropped_more_than_five_get_through(throwaway_database: dict[str, str]) -> None:
    with psycopg.connect(dsn(throwaway_database["owner"]), autocommit=True) as c:
        c.execute("DROP TRIGGER trg_requests_guard ON requests")
    through, held = race_in_the_database(throwaway_database["app"])
    assert through > ROOM_FOR and held > ROOM_FOR * BASIC


@pytest.mark.parametrize("run", range(RUNS))
def test_through_the_api_exactly_five_are_allowed(database: dict[str, str], live: Live, run: int) -> None:
    _, agents = owner_with_agents(database["app"], N)

    def ask(i: int) -> str:
        agent, key = agents[i]
        body = {"kind": "database", "size": "Basic", "name": f"race-{uuid4().hex[:12]}", "idempotency_key": agent}
        with httpx.Client(trust_env=False, timeout=60) as http:
            r = http.post(f"{live.url}/v1/agent/requests", json=body, headers={"Authorization": f"Bearer {key}"})
        assert r.status_code == 201, r.text
        return f"{r.json()['outcome']} {r.json()['reasons'][0]['code']}"

    said = at_once(ask)
    assert (said.count("ALLOW WITHIN_ALLOWANCE"), said.count("DENY OVER_OWNER_CAP")) == (ROOM_FOR, N - ROOM_FOR)
    services: Services = live.services
    settle(services)
