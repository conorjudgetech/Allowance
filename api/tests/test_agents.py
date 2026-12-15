from typing import Any

from allowance_rules import AgentPolicy, Policy
from fastapi.testclient import TestClient

from tests.authenticator import SoftPasskey
from tests.conftest import sign_up, step_up
from tests.helpers import RULES, ask, bearer, make_agent


def test_adding_an_agent_needs_face_id_and_gives_no_key_yet(client: TestClient, owner: SoftPasskey) -> None:
    r = client.post("/v1/agents", json={"name": "Claude Code", "rules": RULES})
    assert (r.status_code, r.json()["code"]) == (403, "STEP_UP_REQUIRED")
    assert client.get("/v1/agents").json() == []
    r = client.post("/v1/agents", json={"name": "Claude Code", "rules": RULES, "assertion": step_up(client)})
    assert r.status_code == 201
    agent = r.json()
    assert r.headers["location"] == f"/v1/agents/{agent['id']}"
    assert set(agent) == {"id", "name", "paused", "paused_reason", "rules", "created_at"}
    assert (agent["name"], agent["paused"], agent["paused_reason"], agent["rules"]) == (
        "Claude Code",
        False,
        None,
        RULES,
    )
    assert client.get("/v1/agents").json() == [agent] and client.get(f"/v1/agents/{agent['id']}").json() == agent


def test_a_key_comes_with_the_command_that_connects_claude_code(client: TestClient, owner: SoftPasskey) -> None:
    agent = make_agent(client)
    first = client.post(f"/v1/agents/{agent['id']}/token").json()
    assert set(first) == {"token", "command"} and first["token"].startswith("alw_") and len(first["token"]) > 40
    assert first["command"] == (
        "claude mcp add --transport http allowance http://localhost:8000/mcp "
        f'--header "Authorization: Bearer {first["token"]}"'
    )
    headers = {"Authorization": f"Bearer {first['token']}"}
    assert client.get("/v1/agent/resources", headers=headers).json() == []
    second = client.post(f"/v1/agents/{agent['id']}/token").json()
    assert client.get("/v1/agent/resources", headers=headers).status_code == 401
    assert client.get("/v1/agent/resources", headers={"Authorization": f"Bearer {second['token']}"}).status_code == 200
    assert first["token"] not in client.get(f"/v1/agents/{agent['id']}").text


def test_three_validation_layers(client: TestClient, owner: SoftPasskey) -> None:
    assertion = step_up(client)
    r = client.post(
        "/v1/agents", json={"name": "A", "rules": {**RULES, "monthly_limit_cents": -1}, "assertion": assertion}
    )
    assert (r.status_code, r.json()["code"]) == (422, "INVALID_INPUT")
    r = client.post("/v1/agents", json={"name": "A", "rules": {**RULES, "kinds": ["vm"]}, "assertion": assertion})
    assert (r.status_code, r.json()["code"]) == (422, "INVALID_INPUT")
    loose = {**RULES, "ask_above_cents": 3000}
    r = client.post("/v1/agents", json={"name": "A", "rules": loose, "assertion": assertion})
    assert (r.status_code, r.json()["code"]) == (422, "INVALID_RULES")
    agent = AgentPolicy("A", "A", 5000, 2000, 3000, frozenset({"server", "database"}))
    assert r.json()["errors"] == Policy(10_000, (agent,)).validate()
    assert client.get("/v1/agents").json() == []


def test_tightening_is_free_and_loosening_needs_face_id(client: TestClient, owner: SoftPasskey) -> None:
    agent = make_agent(client)
    url = f"/v1/agents/{agent['id']}/rules"
    tighter = {**RULES, "monthly_limit_cents": 4000, "kinds": ["database"], "lease_days": 3}
    r = client.put(url, json=tighter)
    assert r.status_code == 200 and r.json() == tighter
    for looser in ({**tighter, "kinds": ["database", "gpu"]}, {**tighter, "lease_days": 4}, RULES):
        r = client.put(url, json=looser)
        assert (r.status_code, r.json()["code"]) == (403, "STEP_UP_REQUIRED"), looser
    r = client.put(url, json={**RULES, "assertion": step_up(client)})
    assert r.status_code == 200 and client.get(f"/v1/agents/{agent['id']}").json()["rules"] == RULES


def test_rename_and_a_name_in_use(client: TestClient, owner: SoftPasskey) -> None:
    agent, other = make_agent(client), make_agent(client, "Codex")
    assert client.patch(f"/v1/agents/{agent['id']}", json={"name": "Claude"}).json()["name"] == "Claude"
    r = client.patch(f"/v1/agents/{other['id']}", json={"name": "Claude"})
    assert (r.status_code, r.json()["code"]) == (409, "NAME_TAKEN")
    r = client.post("/v1/agents", json={"name": "Codex", "rules": RULES, "assertion": step_up(client)})
    assert (r.status_code, r.json()["code"]) == (409, "NAME_TAKEN")


def test_removing_an_agent_stops_its_key_and_cancels_what_waits(client: TestClient, owner: SoftPasskey) -> None:
    agent = make_agent(client)
    key = bearer(client, agent["id"])
    waiting = ask(client, key, "database", "S0").json()
    assert client.delete(f"/v1/agents/{agent['id']}").status_code == 204
    assert client.get("/v1/agent/resources", headers=key).status_code == 401
    assert client.get(f"/v1/requests/{waiting['request_id']}").json()["status"] == "CANCELLED"
    assert client.get("/v1/agents").json() == [] and client.get(f"/v1/agents/{agent['id']}").status_code == 404
    assert client.delete(f"/v1/agents/{agent['id']}").status_code == 404
    make_agent(client)


def test_another_owners_agent_does_not_exist_for_you(client: TestClient, owner: SoftPasskey) -> None:
    agent = make_agent(client)
    client.cookies.clear()
    sign_up(client, "Someone else")
    calls: list[tuple[str, str, Any]] = [
        ("GET", "", None),
        ("PATCH", "", {"name": "Mine"}),
        ("DELETE", "", None),
        ("POST", "/token", None),
        ("PUT", "/rules", RULES),
        ("POST", "/resume", {"assertion": None}),
    ]
    for method, path, body in calls:
        assert client.request(method, f"/v1/agents/{agent['id']}{path}", json=body).status_code == 404, path


def test_the_owner_sees_the_cap_and_the_credit(client: TestClient, owner: SoftPasskey) -> None:
    me = client.get("/v1/owner").json()
    assert set(me) == {"id", "display_name", "frozen", "frozen_at", "monthly_cap_cents", "credit_cents"}
    assert (me["display_name"], me["frozen"], me["monthly_cap_cents"], me["credit_cents"]) == (
        "Conor",
        False,
        10_000,
        13_000,
    )


def test_lowering_the_cap_is_free_and_raising_it_needs_face_id(client: TestClient, owner: SoftPasskey) -> None:
    assert client.patch("/v1/owner", json={"monthly_cap_cents": 6000}).json()["monthly_cap_cents"] == 6000
    r = client.patch("/v1/owner", json={"monthly_cap_cents": 9000})
    assert (r.status_code, r.json()["code"]) == (403, "STEP_UP_REQUIRED")
    r = client.patch("/v1/owner", json={"monthly_cap_cents": 9000, "assertion": step_up(client)})
    assert r.json()["monthly_cap_cents"] == 9000
    assert client.patch("/v1/owner", json={"credit_cents": 5000}).json()["credit_cents"] == 5000
    assert client.patch("/v1/owner", json={"monthly_cap_cents": 100_001}).status_code == 422


def test_the_cap_holds_across_agents(client: TestClient, owner: SoftPasskey) -> None:
    client.patch("/v1/owner", json={"monthly_cap_cents": 1000})
    claude, codex = bearer(client, make_agent(client)["id"]), bearer(client, make_agent(client, "Codex")["id"])
    assert ask(client, claude, "database", "Basic").json()["outcome"] == "ALLOW"
    refused = ask(client, codex, "database", "S0").json()
    assert refused["outcome"] == "DENY" and [r["code"] for r in refused["reasons"]] == ["OVER_OWNER_CAP"]
