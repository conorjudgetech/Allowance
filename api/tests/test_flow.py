from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.authenticator import SoftPasskey
from tests.conftest import sign_up
from tests.helpers import approve, ask, bearer, claude, make_agent, mine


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


def test_text_the_database_cannot_hold_is_refused_as_input(client: TestClient, owner: SoftPasskey) -> None:
    r = ask(client, claude(client), "database", "Basic", reason="A NUL \x00 character")
    assert (r.status_code, r.json()["code"]) == (422, "INVALID_INPUT")
