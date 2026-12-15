import asyncio
import logging
import re
from dataclasses import fields

import allowance_rules
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app import main
from app.config import Settings
from app.main import create_app
from tests.conftest import COMMIT, ROOT


def test_healthy(client: TestClient) -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


def test_ready_when_the_database_answers_and_is_at_head(client: TestClient) -> None:
    assert client.get("/readyz").json() == {"status": "ok", "migration": "0001"}


def test_not_ready_without_a_database() -> None:
    app = create_app(Settings(database_url="postgresql+psycopg://nobody@127.0.0.1:9/none"), background_loop=False)
    with TestClient(app) as c:
        r = c.get("/readyz")
    assert (r.status_code, r.json()["code"]) == (503, "NOT_READY")


def test_version_names_the_commit_the_image_and_the_rules_library(client: TestClient) -> None:
    assert client.get("/version").json() == {
        "api": "1.0.0",
        "allowance_rules": allowance_rules.__version__,
        "commit": COMMIT,
        "image": f"sha-{COMMIT[:7]}",
    }


def test_env_example_lists_exactly_the_settings_the_code_reads() -> None:
    listed = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", (ROOT / ".env.example").read_text(), re.MULTILINE))
    read = {f.name.upper() for f in fields(Settings)} | {"APP_DB_PASSWORD"}
    assert listed == read


def test_settings_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WEB_ORIGIN", "https://app.example")
    monkeypatch.setenv("RP_ID", "example")
    monkeypatch.setenv("VAPID_PRIVATE_KEY", "unset")
    monkeypatch.setenv("CREDIT_CENTS", "15000")
    monkeypatch.setenv("DATABASE_URL", "postgresql://app:pw@db.example:5432/allowance?sslmode=require")
    settings = Settings.from_env()
    assert (settings.vapid_private_key, settings.credit_cents, settings.provisioner) == ("", 15_000, "fake")
    assert (settings.agent_resource_group, settings.agent_region) == ("rg-allowance-agents", "northeurope")
    assert settings.sqlalchemy_url == "postgresql+psycopg://app:pw@db.example:5432/allowance?sslmode=require"


def test_bad_settings_refuse_to_start(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DATABASE_URL", "WEB_ORIGIN", "RP_ID", "DEVELOPMENT", "PROVISIONER"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(SystemExit, match="DATABASE_URL, WEB_ORIGIN, RP_ID"):
        Settings.from_env()
    monkeypatch.setenv("DEVELOPMENT", "true")
    assert Settings.from_env().rp_id == "localhost"
    monkeypatch.setenv("PROVISIONER", "aws")
    with pytest.raises(SystemExit, match="PROVISIONER must be fake or azure"):
        Settings.from_env()
    monkeypatch.setenv("PROVISIONER", "azure")
    with pytest.raises(SystemExit, match="AZURE_SUBSCRIPTION_ID, SQL_SERVER_NAME"):
        Settings.from_env()


def test_secrets_stay_out_of_the_settings_repr() -> None:
    secrets = {"database_url": "postgresql://app:db-password@db/allowance", "vapid_private_key": "vapid-secret"}
    shown = repr(Settings(**secrets))
    assert not [name for name, value in secrets.items() if value in shown]


def test_logs_are_plain_and_short(app_engine: Engine, caplog: pytest.LogCaptureFixture) -> None:
    root = logging.getLogger()
    saved = root.handlers[:], root.level
    root.handlers, root.level = [], logging.NOTSET
    try:
        create_app(Settings(database_url="postgresql+psycopg://nobody@127.0.0.1:9/none"), background_loop=False)
        handlers, level = [type(h) for h in root.handlers], root.level
    finally:
        root.handlers, root.level = saved
    assert (handlers, level) == ([logging.StreamHandler], logging.WARNING)
    with app_engine.connect() as c:
        try:
            c.execute(text("SET LOCAL statement_timeout = 1; SELECT pg_sleep(1)"))
        except DBAPIError as e:
            error = e
    with caplog.at_level(logging.WARNING, logger="allowance"):
        assert asyncio.run(main._database(None, error)).status_code == 500  # type: ignore[arg-type]
    [record] = caplog.records
    assert "57014" in record.getMessage() and record.exc_info is None and len(record.getMessage()) < 300
