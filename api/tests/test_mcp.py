import json
import threading
import time
from typing import Any

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from tests.authenticator import SoftPasskey
from tests.conftest import Live
from tests.helpers import approve, bearer, claude, make_agent, unique

TOOLS = {"price", "request", "wait", "my_resources", "release"}


def mcp(url: str, agent: dict[str, str] | None) -> Client:
    http = httpx2.AsyncClient(headers=agent or {}, trust_env=False, timeout=40)
    return Client(streamable_http_client(f"{url}/mcp", http_client=http))


def data(result: Any) -> dict[str, Any]:
    assert not result.is_error, result.content
    return dict(result.structured_content or json.loads(result.content[0].text))


def asking(kind: str, size: str, name: str, key: str) -> dict[str, str]:
    return {"kind": kind, "size": size, "name": name, "reason": "For the tests.", "idempotency_key": key}


@pytest.mark.anyio
async def test_every_tool_is_listed_for_an_ai_reader(live: Live, client: TestClient, owner: SoftPasskey) -> None:
    async with mcp(live.url, claude(client)) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
    assert set(tools) == TOOLS
    assert all(len(t.description or "") > 100 for t in tools.values())
    asked = tools["request"].input_schema
    assert set(asked["required"]) == {"kind", "size", "name", "reason", "idempotency_key"}
    assert asked["properties"]["kind"]["enum"] == ["server", "database", "gpu"]
    assert "monthly_cents" not in asked["properties"]
    assert tools["request"].output_schema["properties"]["outcome"]["enum"] == ["ALLOW", "ASK", "DENY"]
    assert tools["release"].input_schema["required"] == ["name"]


@pytest.mark.anyio
async def test_price_request_wait_list_and_release(live: Live, client: TestClient, owner: SoftPasskey) -> None:
    async with mcp(live.url, claude(client)) as c:
        price = data(await c.call_tool("price", {"kind": "database", "size": "Basic"}))
        assert (price["monthly_cents"], price["outcome"], price["room_left_cents"]) == (450, "ALLOW", 5000)
        assert client.get("/v1/requests").json() == []
        name = unique("mcp-db")
        asked = data(await c.call_tool("request", asking("database", "Basic", name, "first")))
        assert (asked["outcome"], asked["status"], asked["name"]) == ("ALLOW", "APPROVED", f"agt-{name}")
        done = data(await c.call_tool("wait", {"request_id": asked["request_id"]}))
        assert (done["status"], done["resource"]["status"]) == ("CREATED", "RUNNING")
        assert done["resource"]["azure_id"] in live.services.provisioner.running  # type: ignore[attr-defined]
        [running] = data(await c.call_tool("my_resources", {}))["resources"]
        assert running["name"] == f"agt-{name}"
        released = data(await c.call_tool("release", {"name": name}))
        assert released["status"] == "RELEASED"
        assert data(await c.call_tool("my_resources", {}))["resources"] == []
        again = data(await c.call_tool("request", asking("gpu", "NC24ads_A100_v4", "whatever", "first")))
        assert again["repeat"] is True and again["request_id"] == asked["request_id"]


@pytest.mark.anyio
async def test_the_owner_approves_on_another_replica_while_the_agent_waits(
    live: Live, client: TestClient, owner: SoftPasskey
) -> None:
    async with mcp(live.url, claude(client)) as c:
        asked = data(await c.call_tool("request", asking("database", "S0", unique("mcp-staging"), "s0")))
        assert (asked["outcome"], asked["status"]) == ("ASK", "PENDING")
        threading.Timer(0.5, approve, (client, asked["request_id"], "Basic")).start()
        started = time.monotonic()
        done = data(await c.call_tool("wait", {"request_id": asked["request_id"]}))
        assert time.monotonic() - started < 5
        assert (done["status"], done["resource"]["size"]) == ("CREATED", "Basic")
        assert done["reasons"][-1]["code"] == "APPROVED_SMALLER"


@pytest.mark.anyio
async def test_refusals_come_back_as_tool_errors_an_agent_can_read(
    live: Live, client: TestClient, owner: SoftPasskey
) -> None:
    async with mcp(live.url, claude(client)) as c:
        refused = data(await c.call_tool("request", asking("gpu", "NC4as_T4_v3", "gpu", "gpu")))
        assert refused["outcome"] == "DENY" and refused["reasons"][0]["code"] == "KIND_NOT_ALLOWED"
        gone = await c.call_tool("release", {"name": "never-made"})
        assert gone.is_error and "NOT_FOUND" in gone.content[0].text
        unknown = await c.call_tool("request", asking("database", "XL", "db", "xl"))
        assert unknown.is_error and "UNKNOWN_SIZE" in unknown.content[0].text
        nonsense = await c.call_tool("wait", {"request_id": "not-a-request"})
        assert nonsense.is_error and "NOT_FOUND" in nonsense.content[0].text


@pytest.mark.anyio
async def test_one_agent_cannot_touch_another_agents_request(
    live: Live, client: TestClient, owner: SoftPasskey
) -> None:
    claude_key, codex_key = claude(client), bearer(client, make_agent(client, "Codex")["id"])
    async with mcp(live.url, claude_key) as c:
        asked = data(await c.call_tool("request", asking("database", "S0", unique("mine"), "mine")))
    async with mcp(live.url, codex_key) as c:
        result = await c.call_tool("wait", {"request_id": asked["request_id"]})
        assert result.is_error and "Request not found." in result.content[0].text


@pytest.mark.anyio
@pytest.mark.parametrize("token", [None, "alw_not-a-real-key"])
async def test_no_key_or_a_wrong_one_is_refused_with_401(live: Live, token: str | None) -> None:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    with pytest.raises(BaseException) as refused:  # noqa: PT011
        async with mcp(live.url, headers) as c:
            await c.list_tools()
    assert "401" in repr(refused.value) or "error response" in repr(refused.value)
    with httpx.Client(trust_env=False) as http:
        r = http.post(f"{live.url}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers)
    assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer")
