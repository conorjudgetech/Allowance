from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import anyio
import httpx
import pytest
from fastapi.testclient import TestClient

from app import catalogue
from app.prices import AzurePrices, Price, PriceList, StaticPrices
from app.service import Services
from tests.authenticator import SoftPasskey
from tests.azure_prices import NCAS, PAGES, FakePriceList, meter
from tests.helpers import ask, claude

T0 = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def item(size: str) -> catalogue.Item:
    found = next(i for i in catalogue.CATALOGUE if i.size == size)
    return found


def prices(services: Services, azure: FakePriceList) -> PriceList:
    return PriceList(services.sessions, AzurePrices(azure.client(), f"test{uuid4().hex[:12]}"))


def look_up(price_list: PriceList, size: str, at: datetime = T0) -> Price:
    return anyio.run(price_list.price, item(size), at)


def test_the_query_names_the_service_region_size_and_pay_as_you_go(services: Services) -> None:
    azure = FakePriceList()
    anyio.run(AzurePrices(azure.client(), "northeurope").price, item("NC4as_T4_v3"), T0)
    assert azure.filters[0] == (
        "serviceName eq 'Virtual Machines' and armRegionName eq 'northeurope' and priceType eq 'Consumption' and "
        "(skuName eq 'Standard_NC4as_T4_v3' or armSkuName eq 'Standard_NC4as_T4_v3' "
        "or skuName eq 'NC4as T4 v3' or armSkuName eq 'NC4as T4 v3')"
    )


@pytest.mark.parametrize(
    ("size", "monthly", "hourly"),
    [
        ("B1", 1241, 17_000),
        ("B2", 2482, 34_000),
        ("P1v3", 10_400, 142_466),
        ("Basic", 450, 6_163),
        ("S0", 1380, 18_904),
        ("S2", 6900, 94_521),
        ("NC4as_T4_v3", 35_500, 486_300),
        ("NC24ads_A100_v4", 247_000, 3_383_562),
    ],
)
def test_each_size_is_priced_from_its_right_meter(size: str, monthly: int, hourly: int) -> None:
    azure = FakePriceList()
    price = anyio.run(AzurePrices(azure.client(), "northeurope").price, item(size), T0)
    assert price == Price(monthly, hourly, "azure", T0)
    assert azure.calls == len(PAGES[size])


def test_units_round_half_up_and_a_month_of_one_meter_is_taken_as_it_is() -> None:
    def priced(retail: str, unit: str) -> tuple[int, int] | None:
        found = AzurePrices.meter(item("S0"), meter(retail, unit, "S0", "SQL Database Single Standard"), T0)
        return (found.monthly_cents, found.hourly_micro) if found else None

    assert priced("13.805", "1/Month") == (1381, 18_911)
    assert priced("0.0005", "1 Hour") == (37, 500)
    assert priced("0.45", "1/Day") == (1369, 18_750)
    assert priced("1", "1 GB/Month") is None
    assert priced("0", "1 Hour") is None


@pytest.mark.parametrize(
    "changes",
    [
        {"productName": NCAS + " Windows"},
        {"skuName": "NC4as T4 v3 Spot"},
        {"meterName": "NC4as T4 v3 Low Priority"},
        {"type": "Reservation"},
        {"retailPrice": "not a number"},
    ],
)
def test_meters_agents_never_get_are_left_out(changes: dict[str, Any]) -> None:
    m = {**meter("0.4863", "1 Hour", "NC4as T4 v3", NCAS, "Standard_NC4as_T4_v3"), **changes}
    assert AzurePrices.meter(item("NC4as_T4_v3"), m, T0) is None


def test_an_app_service_plan_must_say_linux() -> None:
    windows = meter("0.025", "1 Hour", "B1", "Azure App Service Basic Plan")
    assert AzurePrices.meter(item("B1"), windows, T0) is None
    linux = meter("0.017", "1 Hour", "B1", "Azure App Service Basic Plan - Linux")
    assert AzurePrices.meter(item("B1"), linux, T0) == Price(1241, 17_000, "azure", T0)


def test_prices_are_kept_for_a_day(services: Services) -> None:
    azure = FakePriceList()
    price_list = prices(services, azure)
    assert look_up(price_list, "S0").source == "azure" and azure.calls == 1
    assert look_up(price_list, "S0", T0 + timedelta(hours=23, minutes=59)).checked_at == T0
    assert azure.calls == 1
    assert look_up(price_list, "S0", T0 + timedelta(hours=24)).checked_at == T0 + timedelta(hours=24)
    assert azure.calls == 2


def test_when_the_list_cannot_be_read_the_price_is_approximate_for_an_hour(services: Services) -> None:
    azure = FakePriceList()
    azure.down = True
    price_list = prices(services, azure)
    assert look_up(price_list, "S0") == StaticPrices().price(item("S0")) == Price(1380, 18_904, "approximate", None)
    calls = azure.calls
    look_up(price_list, "S0", T0 + timedelta(minutes=59))
    assert azure.calls == calls
    azure.down = False
    assert look_up(price_list, "S0", T0 + timedelta(hours=1)).source == "azure"


def test_when_the_list_has_no_meter_the_price_is_approximate(services: Services) -> None:
    price_list = prices(services, FakePriceList({"S0": [[]]}))
    assert look_up(price_list, "S0").source == "approximate"


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, text="<html>not JSON</html>"),
        httpx.Response(200, json={"Items": [], "NextPageLink": "https://attacker.example/api/retail/prices"}),
    ],
)
def test_a_strange_answer_is_never_trusted(services: Services, answer: httpx.Response) -> None:
    azure = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: answer))
    price_list = PriceList(services.sessions, AzurePrices(azure, f"test{uuid4().hex[:12]}"))
    assert look_up(price_list, "B1").source == "approximate"


def test_the_static_table_prices_every_size() -> None:
    static = StaticPrices()
    assert {i.size: static.price(i).monthly_cents for i in catalogue.CATALOGUE} == {
        "B1": 1241,
        "B2": 2482,
        "P1v3": 10_400,
        "Basic": 450,
        "S0": 1380,
        "S2": 6900,
        "NC4as_T4_v3": 35_500,
        "NC24ads_A100_v4": 247_000,
    }
    assert static.price(item("B1")).hourly_micro == 17_000


def test_an_ask_uses_the_approximate_price_when_azure_cannot_be_read(
    client: TestClient, owner: SoftPasskey, services: Services, monkeypatch: pytest.MonkeyPatch
) -> None:
    azure = FakePriceList()
    azure.down = True
    monkeypatch.setattr(services, "prices", prices(services, azure))
    sizes = client.get("/v1/catalogue").json()
    assert {s["price_source"] for s in sizes} == {"approximate"} and {s["price_checked_at"] for s in sizes} == {None}
    asked = ask(client, claude(client), "database", "S0").json()
    assert (asked["monthly_cents"], asked["outcome"]) == (1380, "ASK")


def test_prices_are_whole_cents_from_exact_decimals() -> None:
    m = meter("0.1", "1 Hour", "B1", "Azure App Service Basic Plan - Linux")
    m["retailPrice"] = Decimal("0.30000000000000004")
    found = AzurePrices.meter(item("B1"), m, T0)
    assert found is not None and found.monthly_cents == 21_900
