from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from tests.authenticator import SoftPasskey
from tests.helpers import ask, bearer, claude, make_agent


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
