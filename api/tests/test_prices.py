from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import anyio
import pytest

from app import catalogue
from app.prices import AzurePrices, Price, StaticPrices
from app.service import Services
from tests.azure_prices import NCAS, PAGES, FakePriceList, meter

T0 = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


def item(size: str) -> catalogue.Item:
    found = next(i for i in catalogue.CATALOGUE if i.size == size)
    return found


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


def test_prices_are_whole_cents_from_exact_decimals() -> None:
    m = meter("0.1", "1 Hour", "B1", "Azure App Service Basic Plan - Linux")
    m["retailPrice"] = Decimal("0.30000000000000004")
    found = AzurePrices.meter(item("B1"), m, T0)
    assert found is not None and found.monthly_cents == 21_900
