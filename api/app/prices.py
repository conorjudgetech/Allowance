from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from .catalogue import Item

HOURS_A_MONTH = Decimal(730)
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
