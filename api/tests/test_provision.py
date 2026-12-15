import re
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import anyio
import pytest
from azure.core.exceptions import HttpResponseError, ResourceNotFoundError

from app.config import Settings
from app.main import create_app
from app.provision import NO_GPU, AzureProvisioner, FakeProvisioner, ProvisionError, Spec

GROUP = "/subscriptions/sub-1/resourceGroups/rg-allowance-agents/providers/"


@dataclass
class Poller:
    error: Exception | None = None

    def result(self) -> None:
        if self.error:
            raise self.error


@dataclass
class Azure:
    calls: list[tuple[Any, ...]] = field(default_factory=list)
    error: Exception | None = None

    def begin_create_or_update(self, *args: Any) -> Poller:
        self.calls.append(("create", *args))
        return Poller(self.error)

    def delete(self, *args: Any) -> None:
        self.calls.append(("delete", *args))
        if self.error:
            raise self.error

    def begin_delete(self, *args: Any) -> Poller:
        self.calls.append(("delete", *args))
        return Poller(self.error)


@pytest.fixture
def azure() -> tuple[AzureProvisioner, Azure, Azure]:
    settings = Settings(provisioner="azure", azure_subscription_id="sub-1", sql_server_name="sql-agents")
    provisioner, plans, databases = AzureProvisioner(settings), Azure(), Azure()
    provisioner.web = SimpleNamespace(app_service_plans=plans)  # type: ignore[assignment]
    provisioner.sql = SimpleNamespace(databases=databases)  # type: ignore[assignment]
    return provisioner, plans, databases


def spec(kind: str, size: str, name: str = "agt-web") -> Spec:
    return Spec(kind, size, name, "northeurope", uuid4())


def test_a_server_is_a_linux_app_service_plan_in_the_sandbox(azure: tuple[AzureProvisioner, Azure, Azure]) -> None:
    provisioner, plans, _ = azure
    asked = spec("server", "P1v3")
    assert anyio.run(provisioner.create, asked) == GROUP + "Microsoft.Web/serverfarms/agt-web"
    [(call, group, name, plan)] = plans.calls
    assert (call, group, name) == ("create", "rg-allowance-agents", "agt-web")
    assert plan.as_dict() == {
        "location": "northeurope",
        "sku": {"name": "P1v3", "tier": "PremiumV3", "capacity": 1},
        "kind": "linux",
        "properties": {"reserved": True},
        "tags": {"created-by": "allowance", "allowance-request": str(asked.request_id)},
    }


def test_a_database_is_an_azure_sql_database_on_the_agents_server(azure: tuple[AzureProvisioner, Azure, Azure]) -> None:
    provisioner, _, databases = azure
    azure_id = anyio.run(provisioner.create, spec("database", "S0", "agt-db"))
    assert azure_id == GROUP + "Microsoft.Sql/servers/sql-agents/databases/agt-db"
    [(call, group, server, name, database)] = databases.calls
    assert (call, group, server, name) == ("create", "rg-allowance-agents", "sql-agents", "agt-db")
    assert database.as_dict()["sku"] == {"name": "S0", "tier": "Standard"}
    assert database.as_dict()["location"] == "northeurope"


def test_a_gpu_machine_or_an_unknown_size_is_never_created(azure: tuple[AzureProvisioner, Azure, Azure]) -> None:
    provisioner, plans, databases = azure
    with pytest.raises(ProvisionError, match=re.escape(NO_GPU)):
        anyio.run(provisioner.create, spec("gpu", "NC4as_T4_v3"))
    with pytest.raises(ProvisionError, match=r"Unknown server size XXL\."):
        anyio.run(provisioner.create, spec("server", "XXL"))
    assert plans.calls == databases.calls == []


def test_it_deletes_what_it_made_and_nothing_outside_the_sandbox(azure: tuple[AzureProvisioner, Azure, Azure]) -> None:
    provisioner, plans, databases = azure
    anyio.run(provisioner.delete, GROUP + "Microsoft.Web/serverfarms/agt-web")
    anyio.run(provisioner.delete, GROUP + "Microsoft.Sql/servers/sql-agents/databases/agt-db")
    assert plans.calls == [("delete", "rg-allowance-agents", "agt-web")]
    assert databases.calls == [("delete", "rg-allowance-agents", "sql-agents", "agt-db")]
    for elsewhere in (
        "/subscriptions/sub-1/resourceGroups/rg-allowance-prod/providers/Microsoft.Web/serverfarms/plan-api",
        GROUP + "Microsoft.Sql/servers/sql-prod/databases/allowance",
        GROUP + "Microsoft.KeyVault/vaults/kv-allowance",
    ):
        with pytest.raises(ProvisionError, match="not in Allowance's sandbox"):
            anyio.run(provisioner.delete, elsewhere)
    assert len(plans.calls) + len(databases.calls) == 2


def test_deleting_what_is_already_gone_is_fine_and_azures_errors_are_sentences(
    azure: tuple[AzureProvisioner, Azure, Azure],
) -> None:
    provisioner, plans, databases = azure
    plans.error = ResourceNotFoundError("gone")
    anyio.run(provisioner.delete, GROUP + "Microsoft.Web/serverfarms/agt-web")
    databases.error = HttpResponseError("The subscription has no quota left for this region.")
    with pytest.raises(ProvisionError, match=r"Azure could not create agt-db: .*no quota left"):
        anyio.run(provisioner.create, spec("database", "Basic", "agt-db"))
    with pytest.raises(ProvisionError, match="Azure could not delete agt-db"):
        anyio.run(provisioner.delete, GROUP + "Microsoft.Sql/servers/sql-agents/databases/agt-db")


def test_the_fake_keeps_what_it_made_in_memory_and_fails_when_told() -> None:
    fake, asked = FakeProvisioner(), spec("server", "B1")
    made = anyio.run(fake.create, asked)
    assert fake.running == {made: asked}
    anyio.run(fake.delete, made)
    anyio.run(fake.delete, made)
    assert fake.running == {}
    with pytest.raises(ProvisionError, match=re.escape(NO_GPU)):
        anyio.run(fake.create, spec("gpu", "NC4as_T4_v3"))
    fake.fail_with = "No capacity."
    with pytest.raises(ProvisionError, match=r"No capacity\."):
        anyio.run(fake.create, spec("server", "B1"))


def test_provisioner_azure_builds_the_azure_provisioner() -> None:
    settings = Settings(provisioner="azure", azure_subscription_id="sub-1", sql_server_name="sql-agents")
    assert isinstance(create_app(settings, background_loop=False).state.services.provisioner, AzureProvisioner)
    assert isinstance(create_app(Settings(), background_loop=False).state.services.provisioner, FakeProvisioner)
