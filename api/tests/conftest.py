import os
import secrets
import shutil
import socket
import subprocess
import tempfile
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
import psycopg
import pytest
import uvicorn
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url

from app.config import Settings
from app.main import create_app
from app.prices import AzurePrices, PriceList
from app.provision import FakeProvisioner, Spec
from app.service import Services
from tests.authenticator import ORIGIN, SoftPasskey
from tests.azure_prices import FakePriceList

ROOT = Path(__file__).parents[1]
ROLES = ("allowance_owner", "allowance_app")
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def alembic_config(url: str) -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.attributes["url"] = url
    return cfg


def _pg_bin(name: str) -> str:
    found = shutil.which(name) or max(Path("/usr/lib/postgresql").glob(f"*/bin/{name}"), default=None)
    if found is None:
        pytest.exit("PostgreSQL is not installed: install it, or set ALLOWANCE_TEST_ADMIN_URL")
    return str(found)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="session")
def admin_url() -> Iterator[str]:
    if url := os.environ.get("ALLOWANCE_TEST_ADMIN_URL"):
        yield url
        return
    tmp = Path(tempfile.mkdtemp(prefix="allowance-pg-"))
    as_pg = ["runuser", "-u", "postgres", "--"] if os.geteuid() == 0 else []
    if as_pg:
        shutil.chown(tmp, "postgres")
    port, data, quiet = free_port(), str(tmp / "data"), {"check": True, "capture_output": True}
    subprocess.run([*as_pg, _pg_bin("initdb"), "-D", data, "-A", "trust", "-U", "postgres", "--no-sync"], **quiet)
    options = f"-p {port} -k {tmp} -c listen_addresses=127.0.0.1 -c fsync=off -c max_connections=300"
    subprocess.run([*as_pg, _pg_bin("pg_ctl"), "-D", data, "-o", options, "-l", f"{tmp}/log", "-w", "start"], **quiet)
    try:
        yield f"postgresql://postgres@127.0.0.1:{port}/postgres"
    finally:
        subprocess.run([*as_pg, _pg_bin("pg_ctl"), "-D", data, "-m", "immediate", "stop"], **quiet)
        shutil.rmtree(tmp, ignore_errors=True)


def _create_database(admin_url: str) -> dict[str, str]:
    name = f"allowance_test_{secrets.token_hex(4)}"
    with psycopg.connect(admin_url, autocommit=True) as c:
        for role in ROLES:
            if not c.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone():
                c.execute(f"CREATE ROLE {role} LOGIN PASSWORD '{role}'")
        c.execute(f"CREATE DATABASE {name} OWNER allowance_owner")
    base = make_url(admin_url).set(drivername="postgresql+psycopg", database=name)
    urls = {"name": name, **{r.split("_")[1]: base.set(username=r, password=r).render_as_string(False) for r in ROLES}}
    command.upgrade(alembic_config(urls["owner"]), "head")
    return urls


def _drop_database(admin_url: str, name: str) -> None:
    with psycopg.connect(admin_url, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture(scope="session")
def database(admin_url: str) -> Iterator[dict[str, str]]:
    urls = _create_database(admin_url)
    yield urls
    _drop_database(admin_url, urls["name"])


@pytest.fixture
def throwaway_database(admin_url: str) -> Iterator[dict[str, str]]:
    urls = _create_database(admin_url)
    yield urls
    _drop_database(admin_url, urls["name"])


@pytest.fixture(scope="session")
def app_engine(database: dict[str, str]) -> Iterator[Engine]:
    engine = create_engine(database["app"], pool_size=2)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def owner_engine(database: dict[str, str]) -> Iterator[Engine]:
    engine = create_engine(database["owner"], pool_size=1)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def settings(database: dict[str, str]) -> Settings:
    return Settings(
        database_url=database["app"],
        web_origin=ORIGIN,
        rp_id="localhost",
        git_commit=COMMIT,
        db_pool_size=10,
        db_max_overflow=60,
    )


def with_fakes(app: FastAPI, azure: FakePriceList | None = None) -> FastAPI:
    s: Services = app.state.services
    s.provisioner = FakeProvisioner()
    s.prices = PriceList(s.sessions, AzurePrices((azure or FakePriceList()).client(), s.settings.agent_region))
    return app


@pytest.fixture(scope="session")
def app(settings: Settings) -> FastAPI:
    return with_fakes(create_app(settings, background_loop=False))


@pytest.fixture(scope="session")
def session_client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app, base_url="https://testserver") as c:
        yield c


@pytest.fixture
def client(session_client: TestClient) -> TestClient:
    session_client.cookies.clear()
    return session_client


@pytest.fixture
def services(app: FastAPI) -> Services:
    s: Services = app.state.services
    return s


@pytest.fixture
def fake(services: Services) -> FakeProvisioner:
    assert isinstance(services.provisioner, FakeProvisioner)
    return services.provisioner


@dataclass
class Hold:
    started: threading.Event
    gate: threading.Event

    def release(self) -> None:
        self.gate.set()


@pytest.fixture
def hold(fake: FakeProvisioner, monkeypatch: pytest.MonkeyPatch) -> Iterator[Hold]:
    held_azure, create = Hold(threading.Event(), threading.Event()), fake.create

    async def held(spec: Spec) -> str:
        held_azure.started.set()
        await anyio.to_thread.run_sync(lambda: held_azure.gate.wait(10))
        return await create(spec)

    monkeypatch.setattr(fake, "create", held)
    yield held_azure
    held_azure.release()


def sign_up(client: TestClient, name: str = "Conor") -> SoftPasskey:
    options = client.post("/v1/auth/register/options", json={"display_name": name}).json()["public_key"]
    key = SoftPasskey()
    r = client.post("/v1/auth/register/verify", json={"credential": key.create(options)})
    assert r.status_code == 201, r.text
    client.passkey = key  # type: ignore[attr-defined]
    return key


def step_up(client: TestClient, key: SoftPasskey | None = None) -> dict[str, Any]:
    key = key or client.passkey  # type: ignore[attr-defined]
    return key.get(client.post("/v1/auth/step-up/options").json()["public_key"])


@pytest.fixture
def owner(client: TestClient) -> SoftPasskey:
    return sign_up(client)


@dataclass
class Live:
    url: str
    app: FastAPI

    @property
    def services(self) -> Services:
        s: Services = self.app.state.services
        return s


@pytest.fixture(scope="session")
def live(settings: Settings) -> Iterator[Live]:
    port = free_port()
    app = with_fakes(create_app(settings, background_loop=False))
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    yield Live(f"http://127.0.0.1:{port}", app)
    server.should_exit = True
    thread.join(5)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
