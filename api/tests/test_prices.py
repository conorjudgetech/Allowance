from app import catalogue
from app.prices import StaticPrices


def item(size: str) -> catalogue.Item:
    found = next(i for i in catalogue.CATALOGUE if i.size == size)
    return found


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
