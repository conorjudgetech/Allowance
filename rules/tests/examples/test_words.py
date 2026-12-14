from datetime import datetime, timedelta

import pytest

from allowance_rules import euro, per_day


@pytest.mark.parametrize(
    ("cents", "text"), [(0, "€0"), (380, "€3.80"), (500, "€5"), (100_000, "€1,000"), (-150, "-€1.50")]
)
def test_euro(cents: int, text: str) -> None:
    assert euro(cents) == text


@pytest.mark.parametrize(("monthly", "daily"), [(1_320, 43), (1_241, 41), (264_000, 8_679), (0, 0), (3_041, 100)])
def test_per_day(monthly: int, daily: int) -> None:
    assert per_day(monthly) == daily


def test_utc_does_not_depend_on_the_machines_time_zone() -> None:
    from allowance_rules.clock import DUBLIN, to_utc

    utc = to_utc(datetime(2027, 6, 30, 18, 0, tzinfo=DUBLIN))
    assert (utc.utcoffset(), utc.hour) == (timedelta(0), 17)
