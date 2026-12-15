from datetime import UTC, datetime, timedelta

import anyio
import pytest
from allowance_rules import DUBLIN
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app import decisions, loop
from app.provision import FakeProvisioner
from app.service import Services
from tests.authenticator import SoftPasskey
from tests.conftest import Hold, sign_up
from tests.helpers import approve, ask, bearer, claude, library_says, make_agent, mine, settle, unique


def test_a_small_database_is_created_at_once(
    client: TestClient, owner: SoftPasskey, services: Services, fake: FakeProvisioner
) -> None:
    agent, name = claude(client), unique("test-db")
    r = ask(client, agent, "database", "Basic", name=name)
    assert r.status_code == 201
    asked = r.json()
    assert (asked["outcome"], asked["status"], asked["monthly_cents"], asked["name"]) == (
        "ALLOW",
        "APPROVED",
        450,
        f"agt-{name}",
    )
    assert asked["reasons"][0]["code"] == "WITHIN_ALLOWANCE"
    settle(services)
    done = mine(client, agent, asked["request_id"])
    assert done["status"] == "CREATED" and done["resource"]["status"] == "RUNNING"
    assert done["resource"]["azure_id"] in fake.running
    assert done["resource"]["azure_id"].endswith(
        f"/providers/Microsoft.Sql/servers/sql-allowance-agents/databases/agt-{name}"
    )
    [resource] = client.get("/v1/resources").json()
    assert (resource["name"], resource["size"], resource["size_label"], resource["status"]) == (
        f"agt-{name}",
        "Basic",
        "Small database",
        "RUNNING",
    )
    assert resource["agent_name"] == "Claude Code" and resource["cost_so_far_cents"] == 0
    lease = datetime.fromisoformat(resource["lease_until"]) - datetime.now(UTC)
    assert timedelta(days=6, hours=23) < lease <= timedelta(days=7)
    [request] = client.get("/v1/requests").json()
    assert (request["status"], request["resource_id"]) == ("CREATED", resource["id"])


def test_a_database_over_the_ask_line_waits_for_your_yes(
    client: TestClient, owner: SoftPasskey, services: Services
) -> None:
    agent = claude(client)
    asked = ask(client, agent, "database", "S0", reason="Staging database for the API tests.").json()
    assert (asked["outcome"], asked["status"], asked["monthly_cents"]) == ("ASK", "PENDING", 1380)
    assert asked["reasons"][0]["code"] == "ASK_ABOVE"
    slip = client.get(f"/v1/requests/{asked['request_id']}/context").json()
    assert slip["request"]["reason"] == "Staging database for the API tests."
    assert (slip["per_day_cents"], slip["room_left_cents"], slip["share_of_room_pct"], slip["lease_days"]) == (
        45,
        5000,
        28,
        7,
    )
    assert slip["cheaper"] == {
        "size": "Basic",
        "size_label": "Small database",
        "monthly_cents": 450,
        "per_day_cents": 15,
    }
    assert slip["expires_on"] == str((datetime.now(UTC) + timedelta(days=7)).astimezone(DUBLIN).date())
    r = approve(client, asked["request_id"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "APPROVED"
    settle(services)
    done = mine(client, agent, asked["request_id"])
    assert (done["status"], done["resource"]["size"], done["resource"]["monthly_cents"]) == ("CREATED", "S0", 1380)


def test_approve_the_smaller_one(client: TestClient, owner: SoftPasskey, services: Services) -> None:
    agent = claude(client)
    asked = ask(client, agent, "database", "S0", name=unique("staging")).json()
    options = client.post(f"/v1/requests/{asked['request_id']}/approval/options").json()
    assert [(c["size"], c["monthly_cents"]) for c in options["terms"]["choices"]] == [("S0", 1380), ("Basic", 450)]
    r = approve(client, asked["request_id"], size="Basic")
    assert r.status_code == 200, r.text
    settle(services)
    done = mine(client, agent, asked["request_id"])
    assert (done["status"], done["size"], done["monthly_cents"]) == ("CREATED", "S0", 1380)
    assert (done["resource"]["size"], done["resource"]["monthly_cents"]) == ("Basic", 450)
    note = done["reasons"][-1]
    assert note == {
        "code": "APPROVED_SMALLER",
        "message": "Approved as Small database (Basic) at €4.50 a month instead of S0.",
    }
    assert client.get(f"/v1/requests/{asked['request_id']}").json()["reasons"][-1] == note
    price = client.post("/v1/agent/price", json={"kind": "server", "size": "B1"}, headers=agent).json()
    assert price["room_left_cents"] == 5000 - 450


def test_an_ask_approved_smaller_counts_as_what_was_asked_for_the_loop(
    client: TestClient, owner: SoftPasskey, services: Services
) -> None:
    agent = claude(client)
    asked = ask(client, agent, "database", "S0", name=unique("staging")).json()
    assert approve(client, asked["request_id"], size="Basic").status_code == 200
    settle(services)
    for name in ("one", "two"):
        again = ask(client, agent, "database", "Basic", name=unique(name)).json()
        assert again["outcome"] == "ALLOW", again
        settle(services)


def test_only_the_sizes_signed_for_can_be_approved(client: TestClient, owner: SoftPasskey) -> None:
    agent = claude(client)
    asked = ask(client, agent, "database", "S0").json()
    for size in ("S2", "B1"):
        r = approve(client, asked["request_id"], size=size)
        assert (r.status_code, r.json()["code"]) == (422, "NOT_SMALLER"), size
    assert client.get(f"/v1/requests/{asked['request_id']}").json()["status"] == "PENDING"


def test_declining_frees_the_room(client: TestClient, owner: SoftPasskey) -> None:
    agent = claude(client)
    asked = ask(client, agent, "database", "S0").json()
    room = client.post("/v1/agent/price", json={"kind": "server", "size": "B1"}, headers=agent).json()[
        "room_left_cents"
    ]
    assert room == 5000 - 1380
    declined = client.post(f"/v1/requests/{asked['request_id']}/decline")
    assert declined.json()["status"] == "DECLINED"
    room = client.post("/v1/agent/price", json={"kind": "server", "size": "B1"}, headers=agent).json()[
        "room_left_cents"
    ]
    assert room == 5000
    assert mine(client, agent, asked["request_id"])["next"] == "Declined by your owner."
    assert approve(client, asked["request_id"]).status_code == 409


def test_a_leaked_key_asking_for_a_gpu_machine_is_refused_and_nothing_is_created(
    client: TestClient, owner: SoftPasskey, fake: FakeProvisioner, services: Services
) -> None:
    agent = claude(client)
    before = set(fake.running)
    refused = ask(client, agent, "gpu", "NC24ads_A100_v4").json()
    assert (refused["outcome"], refused["status"], refused["resource"]) == ("DENY", "DENIED", None)
    codes = [r["code"] for r in refused["reasons"]]
    assert codes == ["KIND_NOT_ALLOWED", "OVER_PER_RESOURCE", "OVER_AGENT_LIMIT", "OVER_OWNER_CAP"]
    assert [r["message"] for r in refused["reasons"]] == library_says(kind="gpu", size="NC24ads_A100_v4", cents=247000)
    settle(services)
    assert set(fake.running) == before and client.get("/v1/resources").json() == []


def test_the_same_key_gets_the_first_answer(client: TestClient, owner: SoftPasskey) -> None:
    agent = claude(client)
    first = ask(client, agent, "database", "Basic", key="once")
    again = ask(client, agent, "gpu", "NC24ads_A100_v4", key="once")
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["request_id"] == first.json()["request_id"] and again.json()["repeat"] is True
    assert again.json()["size"] == "Basic"
    assert len(client.get("/v1/requests").json()) == 1


def test_an_agent_never_sends_a_price_and_names_what_exists(client: TestClient, owner: SoftPasskey) -> None:
    agent = claude(client)
    body = {"kind": "database", "size": "Basic", "name": "db", "reason": "", "idempotency_key": "k"}
    r = client.post("/v1/agent/requests", json={**body, "monthly_cents": 1}, headers=agent)
    assert (r.status_code, r.json()["code"]) == (422, "INVALID_INPUT")
    r = ask(client, agent, "database", "XL")
    assert (r.status_code, r.json()["code"]) == (422, "UNKNOWN_SIZE")
    assert r.json()["message"] == "Unknown database size XL. Sizes: Basic, S0, S2."
    r = ask(client, agent, "database", "Basic", name="Not_A_Name!")
    assert (r.status_code, r.json()["code"]) == (422, "INVALID_NAME")
    assert client.get("/v1/requests").json() == []


def test_one_agent_cannot_see_another_agents_requests(client: TestClient, owner: SoftPasskey) -> None:
    claude_key, codex_key = claude(client), bearer(client, make_agent(client, "Codex")["id"])
    asked = ask(client, claude_key, "database", "S0").json()
    assert client.get(f"/v1/agent/requests/{asked['request_id']}", headers=codex_key).status_code == 404
    assert client.get("/v1/agent/requests/not-a-uuid", headers=codex_key).status_code == 422


def test_a_name_already_running_fails_without_touching_it(
    client: TestClient, owner: SoftPasskey, services: Services, fake: FakeProvisioner
) -> None:
    agent, shared = claude(client), unique("shared")
    first = ask(client, agent, "database", "Basic", name=shared).json()
    settle(services)
    second = ask(client, agent, "database", "S0", name=shared).json()
    assert second["status"] == "PENDING"
    approve(client, second["request_id"])
    settle(services)
    failed = mine(client, agent, second["request_id"])
    assert failed["status"] == "FAILED" and failed["resource"] is None
    assert failed["reasons"][-1] == {"code": "CREATE_FAILED", "message": f"agt-{shared} is already in use."}
    kept = mine(client, agent, first["request_id"])["resource"]
    assert (kept["status"], fake.running[kept["azure_id"]].size) == ("RUNNING", "Basic")


def test_when_azure_fails_nothing_runs_and_the_room_is_free(
    client: TestClient, owner: SoftPasskey, services: Services, fake: FakeProvisioner, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent = claude(client)
    why = "Azure could not create agt-nope: the subscription's quota for this region is used up."
    monkeypatch.setattr(fake, "fail_with", why)
    asked = ask(client, agent, "database", "Basic", name=unique("nope")).json()
    settle(services)
    failed = mine(client, agent, asked["request_id"])
    assert (failed["status"], failed["resource"]["status"]) == ("FAILED", "FAILED")
    assert failed["reasons"][-1]["message"].endswith("quota for this region is used up.")
    assert failed["resource"]["azure_id"] not in fake.running
    [resource] = client.get("/v1/resources").json()
    assert resource["status"] == "FAILED"
    room = client.post("/v1/agent/price", json={"kind": "server", "size": "B1"}, headers=agent).json()[
        "room_left_cents"
    ]
    assert room == 5000


@pytest.mark.parametrize(
    ("rules", "stop", "asks", "words"),
    [
        ({}, False, [("gpu", "NC24ads_A100_v4")], "above the ask-first amount, only the owner can approve"),
        ({"ask_above_cents": 2000, "kinds": ["database"]}, False, [("server", "B1")], "server is not a kind"),
        ({}, True, [("database", "Basic")], "every agent is stopped"),
        (
            {"monthly_limit_cents": 800, "per_resource_limit_cents": 800, "ask_above_cents": 800},
            False,
            [("database", "Basic"), ("database", "Basic")],
            "this would take the agent over its monthly limit",
        ),
    ],
)
def test_with_the_engine_switched_off_the_database_still_refuses(
    client: TestClient,
    owner: SoftPasskey,
    services: Services,
    monkeypatch: pytest.MonkeyPatch,
    rules: dict[str, object],
    stop: bool,
    asks: list[tuple[str, str]],
    words: str,
) -> None:
    agent = claude(client, **rules)
    if stop:
        client.put("/v1/owner/freeze", json={"frozen": True})
    allow = decisions.Decision(decisions.Outcome.ALLOW, (decisions.Reason("WITHIN_ALLOWANCE", "Fine."),), 0)
    monkeypatch.setattr(decisions, "decide", lambda *args: allow)
    *first, last = asks
    for kind, size in first:
        assert ask(client, agent, kind, size).status_code == 201
    r = ask(client, agent, *last)
    assert (r.status_code, r.json()["code"]) == (409, "REFUSED_BY_DATABASE")
    assert r.json()["message"] == f"refused by the database: {words}" or words in r.json()["message"]
    assert len(client.get("/v1/requests").json()) == len(first)
    settle(services)


def test_an_approval_signed_for_another_request_or_replayed_is_refused(client: TestClient, owner: SoftPasskey) -> None:
    agent = claude(client)
    first, second = ask(client, agent, "database", "S0").json(), ask(client, agent, "database", "S0").json()
    other = client.post(f"/v1/requests/{second['request_id']}/approval/options").json()
    r = client.post(f"/v1/requests/{first['request_id']}/approval", json={"assertion": owner.get(other["public_key"])})
    assert (r.status_code, r.json()["code"]) == (403, "PASSKEY_REFUSED")
    options = client.post(f"/v1/requests/{first['request_id']}/approval/options").json()
    signed = {"assertion": owner.get(options["public_key"])}
    assert client.post(f"/v1/requests/{first['request_id']}/approval", json=signed).status_code == 200
    replay = client.post(f"/v1/requests/{first['request_id']}/approval", json=signed)
    assert replay.status_code == 401 and replay.json()["code"] == "PASSKEY_REFUSED"


def test_another_accounts_passkey_cannot_approve(client: TestClient) -> None:
    mallory = sign_up(client, "Mallory")
    client.cookies.clear()
    sign_up(client, "Alice")
    asked = ask(client, claude(client), "database", "S0").json()
    r = approve(client, asked["request_id"], key=mallory)
    assert (r.status_code, r.json()["code"]) == (403, "PASSKEY_REFUSED")
    assert client.get(f"/v1/requests/{asked['request_id']}").json()["status"] == "PENDING"


def test_an_expired_ask_can_no_longer_be_approved(client: TestClient, owner: SoftPasskey, services: Services) -> None:
    agent = claude(client)
    asked = ask(client, agent, "database", "S0").json()
    anyio.run(loop.tick, services, datetime.now(UTC) + timedelta(minutes=11))
    assert client.get(f"/v1/requests/{asked['request_id']}").json()["status"] == "EXPIRED"
    r = approve(client, asked["request_id"])
    assert (r.status_code, r.json()["code"]) == (409, "EXPIRED")


def test_a_price_check_stores_nothing(client: TestClient, owner: SoftPasskey, app_engine: Engine) -> None:
    agent = claude(client)
    check = client.post("/v1/agent/price", json={"kind": "database", "size": "S0"}, headers=agent).json()
    assert (check["monthly_cents"], check["per_day_cents"], check["price_source"]) == (1380, 45, "azure")
    assert (check["outcome"], check["reasons"][0]["code"], check["room_left_cents"]) == ("ASK", "ASK_ABOVE", 5000)
    assert client.get("/v1/requests").json() == []


def test_the_catalogue_is_priced_from_azures_list(client: TestClient, owner: SoftPasskey) -> None:
    sizes = client.get("/v1/catalogue").json()
    assert [(s["kind"], s["size"], s["monthly_cents"]) for s in sizes] == [
        ("server", "B1", 1241),
        ("server", "B2", 2482),
        ("server", "P1v3", 10400),
        ("database", "Basic", 450),
        ("database", "S0", 1380),
        ("database", "S2", 6900),
        ("gpu", "NC4as_T4_v3", 35500),
        ("gpu", "NC24ads_A100_v4", 247000),
    ]
    b1 = sizes[0]
    assert (b1["label"], b1["specs"], b1["hourly_micro"], b1["per_day_cents"]) == (
        "Small server",
        "1 core, 1.75 GB",
        17000,
        41,
    )
    assert {s["price_source"] for s in sizes} == {"azure"} and all(s["price_checked_at"] for s in sizes)
    agent = claude(client)
    assert client.get("/v1/agent/catalogue", headers=agent).json() == sizes


def test_the_record_lists_newest_first_and_filters(client: TestClient, owner: SoftPasskey, app_engine: Engine) -> None:
    agent = claude(client)
    ask(client, agent, "database", "Basic")
    ask(client, agent, "database", "S0")
    ask(client, agent, "gpu", "NC4as_T4_v3")
    every = client.get("/v1/requests").json()
    assert [r["size"] for r in every] == ["NC4as_T4_v3", "S0", "Basic"]
    assert [r["size"] for r in client.get("/v1/requests", params={"status": "DENIED"}).json()] == ["NC4as_T4_v3"]
    agent_id = every[0]["agent_id"]
    assert len(client.get("/v1/requests", params={"agent_id": agent_id, "limit": 2}).json()) == 2
    with app_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM requests WHERE agent_id = :a"), {"a": agent_id}).scalar_one() == 3


def test_a_flood_of_asks_ends_in_429_and_leaves_no_more_rows(
    client: TestClient, owner: SoftPasskey, app_engine: Engine
) -> None:
    agent = claude(client, max_per_hour=1)
    first = ask(client, agent, "database", "Basic", key="first").json()
    answers = [ask(client, agent, "server", "B1").status_code for _ in range(11)]
    assert answers == [201] * 10 + [429]
    r = ask(client, agent, "server", "B1")
    assert (r.status_code, r.json()["code"]) == (429, "RATE_LIMIT")
    again = ask(client, agent, "database", "Basic", key="first")
    assert (again.status_code, again.json()["request_id"]) == (200, first["request_id"])
    assert len(client.get("/v1/requests").json()) == 11
    assert client.put("/v1/owner/freeze", json={"frozen": True}).json()["frozen"] is True


def test_another_owner_sees_none_of_it(client: TestClient, owner: SoftPasskey, services: Services) -> None:
    agent = claude(client)
    waiting = ask(client, agent, "database", "S0").json()["request_id"]
    ask(client, agent, "database", "Basic")
    settle(services)
    resource = client.get("/v1/resources").json()[0]["id"]
    client.cookies.clear()
    sign_up(client, "Someone else")
    for method, path in (
        ("GET", f"/v1/requests/{waiting}"),
        ("GET", f"/v1/requests/{waiting}/context"),
        ("POST", f"/v1/requests/{waiting}/approval/options"),
        ("POST", f"/v1/requests/{waiting}/decline"),
        ("POST", f"/v1/resources/{resource}/keep"),
        ("POST", f"/v1/resources/{resource}/release"),
    ):
        assert client.request(method, path).status_code == 404, path
    assert client.get("/v1/requests").json() == [] and client.get("/v1/resources").json() == []


def test_text_the_database_cannot_hold_is_refused_as_input(client: TestClient, owner: SoftPasskey) -> None:
    r = ask(client, claude(client), "database", "Basic", reason="A NUL \x00 character")
    assert (r.status_code, r.json()["code"]) == (422, "INVALID_INPUT")


def test_with_the_engine_switched_off_the_database_refuses_to_run_it(
    client: TestClient,
    owner: SoftPasskey,
    services: Services,
    fake: FakeProvisioner,
    hold: Hold,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    agent = claude(client)
    monkeypatch.setattr(decisions, "check", lambda *args, **kwargs: None)
    asked = ask(client, agent, "database", "Basic", name=unique("paused")).json()
    assert hold.started.wait(10)
    agent_id = client.get("/v1/agents").json()[0]["id"]
    with owner_engine.begin() as c:
        c.execute(text("UPDATE agents SET paused_at = now(), paused_reason = 'stuck' WHERE id = :a"), {"a": agent_id})
    hold.release()
    settle(services)
    failed = mine(client, agent, asked["request_id"])
    assert (failed["status"], failed["resource"]["status"]) == ("FAILED", "FAILED")
    assert failed["reasons"][-1]["message"] == "refused by the database: this agent is paused"
    assert failed["resource"]["azure_id"] not in fake.running
