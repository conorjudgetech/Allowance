import json
from pathlib import Path
from typing import Any

import pytest
import requests
import schemathesis
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, settings
from schemathesis.checks import not_a_server_error
from schemathesis.specs.openapi.checks import (
    content_type_conformance,
    response_schema_conformance,
    status_code_conformance,
)

from app.config import Settings
from app.main import create_app
from tests.conftest import Live, sign_up
from tests.helpers import claude

CHECKS = [not_a_server_error, status_code_conformance, content_type_conformance, response_schema_conformance]
OPERATIONS = {
    "POST /v1/auth/register/options",
    "POST /v1/auth/register/verify",
    "POST /v1/auth/login/options",
    "POST /v1/auth/login/verify",
    "POST /v1/auth/step-up/options",
    "POST /v1/auth/logout",
    "GET /v1/me",
    "GET /v1/owner",
    "PATCH /v1/owner",
    "PUT /v1/owner/freeze",
    "GET /v1/agents",
    "POST /v1/agents",
    "GET /v1/agents/{agent_id}",
    "PATCH /v1/agents/{agent_id}",
    "DELETE /v1/agents/{agent_id}",
    "POST /v1/agents/{agent_id}/token",
    "PUT /v1/agents/{agent_id}/rules",
    "POST /v1/agents/{agent_id}/resume",
    "GET /v1/catalogue",
    "GET /v1/requests",
    "GET /v1/requests/{request_id}",
    "GET /v1/requests/{request_id}/context",
    "POST /v1/requests/{request_id}/approval/options",
    "POST /v1/requests/{request_id}/approval",
    "POST /v1/requests/{request_id}/decline",
    "GET /v1/resources",
    "POST /v1/resources/{resource_id}/keep",
    "POST /v1/resources/{resource_id}/release",
    "GET /v1/spending",
    "GET /v1/summary",
    "GET /v1/events",
    "GET /v1/push/vapid-public-key",
    "POST /v1/push-subscriptions",
    "GET /v1/devices",
    "POST /v1/devices",
    "DELETE /v1/devices/{device_id}",
    "POST /v1/device/stop",
    "GET /v1/agent/catalogue",
    "POST /v1/agent/price",
    "POST /v1/agent/requests",
    "GET /v1/agent/requests/{request_id}",
    "GET /v1/agent/resources",
    "POST /v1/agent/resources/{name}/release",
    "GET /healthz",
    "GET /readyz",
    "GET /version",
}
COMMITTED = Path(__file__).parents[1] / "openapi.json"


def operations(spec: dict[str, Any]) -> set[str]:
    return {f"{method.upper()} {path}" for path, ops in spec["paths"].items() for method in ops}


@pytest.fixture(scope="module")
def served() -> dict[str, Any]:
    return create_app(Settings(), background_loop=False).openapi()


def test_the_app_serves_these_operations_and_no_others(served: dict[str, Any]) -> None:
    assert operations(served) == OPERATIONS


def test_the_committed_openapi_json_is_what_the_app_serves(served: dict[str, Any]) -> None:
    assert json.loads(COMMITTED.read_text()) == served, (
        "stale: run `PYTHONPATH=. uv run python scripts/export_openapi.py`"
    )


def test_the_shapes_have_these_fields(served: dict[str, Any]) -> None:
    shapes = {
        "Agent": "id name paused paused_reason rules created_at",
        "Rules": "monthly_limit_cents per_resource_limit_cents ask_above_cents kinds lease_days max_per_hour",
        "Owner": "id display_name frozen monthly_cap_cents credit_cents",
        "Size": "kind size label specs monthly_cents per_day_cents hourly_micro price_source price_checked_at",
        "Request": "id agent_id agent_name kind size size_label region name monthly_cents reason outcome status "
        "reasons created_at expires_at decided_at resource_id",
        "Context": "request per_day_cents cheaper room_left_cents share_of_room_pct lease_days expires_on",
        "Cheaper": "size size_label monthly_cents per_day_cents",
        "Resource": "id request_id agent_id agent_name name kind size size_label region monthly_cents status "
        "created_at released_at lease_until cost_so_far_cents",
        "Spending": "month spent_cents running_monthly_cents cap_cents credit_cents month_end_forecast_cents "
        "credit_runs_out_on per_agent days",
        "AgentSpending": "agent_id name spent_cents running_monthly_cents",
        "DaySpending": "date spent_cents",
        "Summary": "since created asked refused released spent_cents",
    }
    schemas = served["components"]["schemas"]
    for name, names in shapes.items():
        assert set(names.split()) <= set(schemas[name]["properties"]), name
    extra = {name: set(schemas[name]["properties"]) - set(names.split()) for name, names in shapes.items()}
    assert {k: v for k, v in extra.items() if v} == {"Owner": {"frozen_at"}}


def test_every_error_is_one_documented_shape(served: dict[str, Any]) -> None:
    for op in (op for ops in served["paths"].values() for op in ops.values()):
        for status, response in op["responses"].items():
            if status.startswith(("4", "5")):
                assert response["content"]["application/json"]["schema"] == {"$ref": "#/components/schemas/Problem"}


@pytest.fixture(scope="session")
def caller(session_client: TestClient) -> dict[str, str]:
    session_client.cookies.clear()
    sign_up(session_client, "Contract")
    agent = claude(session_client)
    return {"Cookie": f"__Host-session={session_client.cookies['__Host-session']}", **agent}


@pytest.fixture
def api(app: FastAPI) -> Any:
    return schemathesis.openapi.from_dict(app.openapi()).exclude(path_regex=r"^/v1/(events|auth/logout|me$)")


@pytest.fixture(scope="session")
def http() -> requests.Session:
    session = requests.Session()
    session.trust_env = False
    return session


# See also: https://schemathesis.readthedocs.io/en/stable/explanations/pytest/
schema = schemathesis.pytest.from_fixture("api")


@schema.parametrize()
@settings(max_examples=10, deadline=None, suppress_health_check=list(HealthCheck))
def test_no_operation_fails_or_breaks_its_contract(
    case: Any, caller: dict[str, str], live: Live, http: requests.Session
) -> None:
    case.call_and_validate(base_url=live.url, session=http, headers=caller, checks=CHECKS)
