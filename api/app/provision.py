import asyncio
from dataclasses import dataclass
from typing import Protocol
from uuid import UUID

import anyio
from azure.core.exceptions import AzureError, ResourceNotFoundError
from azure.identity import DefaultAzureCredential
from azure.mgmt.sql import SqlManagementClient
from azure.mgmt.sql.models import Database, Sku
from azure.mgmt.web import WebSiteManagementClient
from azure.mgmt.web.models import AppServicePlan, AppServicePlanProperties, SkuDescription

from . import catalogue
from .config import Settings

NO_GPU = "GPU machines cannot be created."


@dataclass(frozen=True)
class Spec:
    kind: str
    size: str
    name: str
    region: str
    request_id: UUID


class ProvisionError(Exception):
    pass


class Provisioner(Protocol):
    def azure_id(self, spec: Spec) -> str: ...

    async def create(self, spec: Spec) -> str: ...

    async def delete(self, azure_id: str) -> None: ...


class Place:
    def __init__(self, subscription: str, group: str, sql_server: str) -> None:
        self.group = f"/subscriptions/{subscription}/resourceGroups/{group}/providers/"
        self.sql_server = sql_server

    def azure_id(self, spec: Spec) -> str:
        where = {
            "server": f"Microsoft.Web/serverfarms/{spec.name}",
            "database": f"Microsoft.Sql/servers/{self.sql_server}/databases/{spec.name}",
            "gpu": f"Microsoft.Compute/virtualMachines/{spec.name}",
        }
        return self.group + where[spec.kind]

    def parse(self, azure_id: str) -> tuple[str, str]:
        rest = azure_id.removeprefix(self.group)
        parts = rest.split("/")
        if rest != azure_id and parts[:2] == ["Microsoft.Web", "serverfarms"] and len(parts) == 3:
            return "server", parts[2]
        if (
            rest != azure_id
            and parts[:4] == ["Microsoft.Sql", "servers", self.sql_server, "databases"]
            and len(parts) == 5
        ):
            return "database", parts[4]
        raise ProvisionError(f"{azure_id} is not in Allowance's sandbox, so Allowance does not touch it.")


class FakeProvisioner:
    def __init__(self, delay: float = 0.0) -> None:
        self.delay, self.fail_with = delay, ""
        self.place = Place("00000000-0000-0000-0000-000000000000", "rg-allowance-agents", "sql-allowance-agents")
        self.running: dict[str, Spec] = {}

    def azure_id(self, spec: Spec) -> str:
        return self.place.azure_id(spec)

    async def create(self, spec: Spec) -> str:
        await anyio.sleep(self.delay)
        if spec.kind == "gpu":
            raise ProvisionError(NO_GPU)
        if self.fail_with:
            raise ProvisionError(self.fail_with)
        self.running[self.azure_id(spec)] = spec
        return self.azure_id(spec)

    async def delete(self, azure_id: str) -> None:
        self.place.parse(azure_id)
        await anyio.sleep(self.delay)
        self.running.pop(azure_id, None)


# See also: https://learn.microsoft.com/en-us/azure/developer/python/sdk/examples/azure-sdk-example-web-app
class AzureProvisioner:
    def __init__(self, settings: Settings) -> None:
        credential = DefaultAzureCredential(managed_identity_client_id=settings.azure_client_id or None)
        self.web = WebSiteManagementClient(credential, settings.azure_subscription_id)
        self.sql = SqlManagementClient(credential, settings.azure_subscription_id)
        self.group, self.sql_server = settings.agent_resource_group, settings.sql_server_name
        self.place = Place(settings.azure_subscription_id, self.group, self.sql_server)

    def azure_id(self, spec: Spec) -> str:
        return self.place.azure_id(spec)

    async def create(self, spec: Spec) -> str:
        if spec.kind == "gpu":
            raise ProvisionError(NO_GPU)
        item = catalogue.find(spec.kind, spec.size)
        if item is None:
            raise ProvisionError(f"Unknown {spec.kind} size {spec.size}.")
        tags = {"created-by": "allowance", "allowance-request": str(spec.request_id)}
        try:
            if spec.kind == "server":
                plan = AppServicePlan(
                    location=spec.region,
                    sku=SkuDescription(name=spec.size, tier=item.tier, capacity=1),
                    properties=AppServicePlanProperties(reserved=True),
                    kind="linux",
                    tags=tags,
                )
                await asyncio.to_thread(
                    lambda: self.web.app_service_plans.begin_create_or_update(self.group, spec.name, plan).result()
                )
            else:
                database = Database(location=spec.region, sku=Sku(name=spec.size, tier=item.tier), tags=tags)
                await asyncio.to_thread(
                    lambda: self.sql.databases.begin_create_or_update(
                        self.group, self.sql_server, spec.name, database
                    ).result()
                )
        except AzureError as e:
            raise ProvisionError(f"Azure could not create {spec.name}: {e}") from e
        return self.azure_id(spec)

    async def delete(self, azure_id: str) -> None:
        kind, name = self.place.parse(azure_id)
        try:
            if kind == "server":
                await asyncio.to_thread(self.web.app_service_plans.delete, self.group, name)
            else:
                await asyncio.to_thread(
                    lambda: self.sql.databases.begin_delete(self.group, self.sql_server, name).result()
                )
        except ResourceNotFoundError:
            return
        except AzureError as e:
            raise ProvisionError(f"Azure could not delete {name}: {e}") from e
