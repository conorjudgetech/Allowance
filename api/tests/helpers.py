from datetime import UTC, datetime, time, timedelta
from typing import Any
from uuid import uuid4

from allowance_rules import DUBLIN, AgentPolicy, Created, Freeze, Policy, Request, State, Submit, apply_event, decide
from fastapi.testclient import TestClient

from app.service import Services
from tests.authenticator import SoftPasskey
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


def unique(name: str) -> str:
    return f"{name}-{uuid4().hex[:6]}"


def ask(
    client: TestClient,
    agent: dict[str, str],
    kind: str = "database",
    size: str = "Basic",
    name: str | None = None,
    key: str | None = None,
    reason: str = "For the integration tests.",
) -> Any:
    body = {"kind": kind, "size": size, "name": name or f"{kind}-{uuid4().hex[:8]}", "reason": reason}
    return client.post("/v1/agent/requests", json={**body, "idempotency_key": key or uuid4().hex}, headers=agent)


def approve(client: TestClient, request_id: str, size: str | None = None, key: SoftPasskey | None = None) -> Any:
    r = client.post(f"/v1/requests/{request_id}/approval/options")
    if r.status_code != 200:
        return r
    assertion = (key or client.passkey).get(r.json()["public_key"])  # type: ignore[attr-defined]
    body = {"assertion": assertion, **({"size": size} if size else {})}
    return client.post(f"/v1/requests/{request_id}/approval", json=body)


def settle(services: Services) -> None:
    assert services.tasks.idle(10), "background work did not finish"


def mine(client: TestClient, agent: dict[str, str], request_id: str) -> dict[str, Any]:
    return dict(client.get(f"/v1/agent/requests/{request_id}", headers=agent).json())


def library_says(**ask: Any) -> list[str]:
    frozen, kind, size, cents = ask.get("frozen", False), ask["kind"], ask["size"], ask["cents"]
    agent = AgentPolicy("claude", "Claude Code", 5000, 2000, 1000, frozenset({"server", "database"}))
    request = Request("claude", kind, size, "northeurope", "agt-x", cents, "k")
    now = datetime.now(UTC)
    return [r.message for r in decide(Policy(10_000, (agent,)), State(frozen=frozen), request, now).reasons]


def library_refuses_creating_while_stopped() -> str:
    policy, now = (
        Policy(10_000, (AgentPolicy("claude", "Claude Code", 5000, 2000, 1000, frozenset({"database"})),)),
        datetime.now(UTC),
    )
    allowed = apply_event(
        policy, State(), Submit(Request("claude", "database", "Basic", "northeurope", "agt-x", 450, "k"), "r"), now
    )
    stopped = apply_event(policy, allowed.state, Freeze(), now).state
    result = apply_event(policy, stopped, Created("r", "database", "Basic", "northeurope", 450), now)
    assert result.reason is not None
    return result.reason.message


def next_morning(now: datetime) -> datetime:
    local = now.astimezone(DUBLIN)
    eight = datetime.combine(local.date(), time(8), tzinfo=DUBLIN)
    return (eight if local < eight - timedelta(hours=1) else eight + timedelta(days=1)).astimezone(UTC)
