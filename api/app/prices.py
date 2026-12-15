import asyncio
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

import anyio
import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from .catalogue import CATALOGUE, SERVICE, Item
from .models import PriceRow

# See also: https://learn.microsoft.com/en-us/rest/api/cost-management/retail-prices/azure-retail-prices
API = "https://prices.azure.com/api/retail/prices"
HOURS_A_MONTH = Decimal(730)
UNITS: Mapping[str, tuple[Decimal, Decimal]] = {
    "1 Hour": (HOURS_A_MONTH, Decimal(1)),
    "1/Day": (Decimal("30.4167"), 1 / Decimal(24)),
    "1/Month": (Decimal(1), 1 / HOURS_A_MONTH),
}
KEPT = {"azure": timedelta(hours=24), "approximate": timedelta(hours=1)}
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
log = logging.getLogger("allowance")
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


class PriceList:
    def __init__(self, sessions: sessionmaker[Session], azure: AzurePrices, static: StaticPrices | None = None) -> None:
        self.sessions, self.azure, self.static = sessions, azure, static or StaticPrices()

    async def price(self, item: Item, now: datetime | None = None) -> Price:
        return (await self.prices([item], now))[item]

    async def all(self, now: datetime | None = None) -> dict[Item, Price]:
        return await self.prices(list(CATALOGUE), now)

    async def prices(self, items: list[Item], now: datetime | None = None) -> dict[Item, Price]:
        now = now or datetime.now(UTC)
        known = await anyio.to_thread.run_sync(self._cached, items, now)
        missing = [i for i in items if i not in known]
        fetched = dict(zip(missing, await asyncio.gather(*(self._look_up(i, now) for i in missing)), strict=True))
        if fetched:
            await anyio.to_thread.run_sync(self._store, fetched, now)
        return {i: known.get(i) or fetched[i] for i in items}

    async def _look_up(self, item: Item, now: datetime) -> Price:
        try:
            found = await self.azure.price(item, now)
        except (httpx.HTTPError, ValueError) as e:
            log.warning("Azure's price list was not read for %s %s: %s", item.kind, item.size, e)
            found = None
        return found or self.static.price(item)

    def _cached(self, items: list[Item], now: datetime) -> dict[Item, Price]:
        with self.sessions() as db:
            rows = {
                (r.kind, r.size): r for r in db.scalars(select(PriceRow).where(PriceRow.region == self.azure.region))
            }
        fresh = {}
        for item in items:
            row = rows.get((item.kind, item.size))
            if row is not None and now - row.checked_at < KEPT[row.source]:
                source: Source = "azure" if row.source == "azure" else "approximate"
                fresh[item] = Price(
                    row.monthly_cents, row.hourly_micro, source, row.checked_at if row.source == "azure" else None
                )
        return fresh

    def _store(self, prices: dict[Item, Price], now: datetime) -> None:
        rows = [
            {
                "region": self.azure.region,
                "kind": item.kind,
                "size": item.size,
                "monthly_cents": p.monthly_cents,
                "hourly_micro": p.hourly_micro,
                "source": p.source,
                "checked_at": now,
            }
            for item, p in prices.items()
        ]
        stmt = insert(PriceRow).values(rows)
        update = {c: stmt.excluded[c] for c in ("monthly_cents", "hourly_micro", "source", "checked_at")}
        with self.sessions() as db:
            db.execute(stmt.on_conflict_do_update(index_elements=["region", "kind", "size"], set_=update))
            db.commit()
