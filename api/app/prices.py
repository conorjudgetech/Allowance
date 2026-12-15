import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

import httpx

from .catalogue import SERVICE, Item

# See also: https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices
API = "https://prices.azure.com/api/retail/prices"
HOURS_A_MONTH = Decimal(730)
UNITS: Mapping[str, tuple[Decimal, Decimal]] = {
    "1 Hour": (HOURS_A_MONTH, Decimal(1)),
    "1/Day": (Decimal("30.4167"), 1 / Decimal(24)),
    "1/Month": (Decimal(1), 1 / HOURS_A_MONTH),
}
MAX_PAGES = 20
APPROXIMATE: Mapping[str, int] = {
    "B1": 1241,
    "B2": 2482,
    "P1v3": 10400,
    "Basic": 450,
    "S0": 1380,
    "S2": 6900,
    "NC4as_T4_v3": 35500,
    "NC24ads_A100_v4": 247000,
}
Source = Literal["azure", "approximate"]


@dataclass(frozen=True)
class Price:
    monthly_cents: int
    hourly_micro: int
    source: Source
    checked_at: datetime | None


def half_up(x: Decimal) -> int:
    return int(x.quantize(Decimal(1), ROUND_HALF_UP))


class StaticPrices:
    def price(self, item: Item) -> Price:
        monthly = APPROXIMATE[item.size]
        return Price(monthly, half_up(monthly * Decimal(10_000) / HOURS_A_MONTH), "approximate", None)


class AzurePrices:
    def __init__(self, http: httpx.AsyncClient, region: str) -> None:
        self.http, self.region = http, region

    def query(self, item: Item) -> str:
        names = " or ".join(f"skuName eq '{n}' or armSkuName eq '{n}'" for n in item.price_names)
        return (
            f"serviceName eq '{SERVICE[item.kind]}' and armRegionName eq '{self.region}' "
            f"and priceType eq 'Consumption' and ({names})"
        )

    async def price(self, item: Item, now: datetime) -> Price | None:
        url: str | None = API
        params: dict[str, str] | None = {"currencyCode": "EUR", "$filter": self.query(item)}
        found: list[Price] = []
        for _ in range(MAX_PAGES):
            if url is None:
                break
            response = await self.http.get(url, params=params)
            response.raise_for_status()
            page = json.loads(response.text, parse_float=Decimal)
            found += [p for meter in page.get("Items", []) if (p := self.meter(item, meter, now))]
            url, params = page.get("NextPageLink") or None, None
            if url is not None and (httpx.URL(url).scheme, httpx.URL(url).host) != ("https", "prices.azure.com"):
                raise ValueError(f"the price list's next page is somewhere else: {url}")
        return max(found, key=lambda p: p.monthly_cents) if found else None

    @staticmethod
    def meter(item: Item, m: dict[str, Any], now: datetime) -> Price | None:
        product, names = str(m.get("productName", "")), f"{m.get('skuName', '')} {m.get('meterName', '')}"
        unit = UNITS.get(str(m.get("unitOfMeasure")))
        try:
            retail = Decimal(str(m.get("retailPrice")))
        except InvalidOperation:
            return None
        if (
            unit is None
            or m.get("type") != "Consumption"
            or "Windows" in product
            or (item.kind == "server" and "Linux" not in product)
            or "Spot" in names
            or "Low Priority" in names
        ):
            return None
        a_month, an_hour = unit
        monthly, hourly = half_up(retail * a_month * 100), half_up(retail * an_hour * 1_000_000)
        return Price(monthly, hourly, "azure", now) if monthly > 0 and hourly > 0 else None
