from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import step_up

RULES: dict[str, Any] = {
    "monthly_limit_cents": 5000,
    "per_resource_limit_cents": 2000,
    "ask_above_cents": 1000,
    "kinds": ["server", "database"],
    "lease_days": 7,
    "max_per_hour": 10,
}


def make_agent(client: TestClient, name: str = "Claude Code", **rules: Any) -> dict[str, Any]:
    body = {"name": name, "rules": {**RULES, **rules}, "assertion": step_up(client)}
    r = client.post("/v1/agents", json=body)
    assert r.status_code == 201, r.text
    return dict(r.json())


def bearer(client: TestClient, agent_id: str) -> dict[str, str]:
    r = client.post(f"/v1/agents/{agent_id}/token")
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def claude(client: TestClient, **rules: Any) -> dict[str, str]:
    return bearer(client, make_agent(client, **rules)["id"])
