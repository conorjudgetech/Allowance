from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from allowance_rules import AgentPolicy, Policy, euro, is_tighter, per_day
from tests.helpers import CLAUDE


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


@pytest.mark.parametrize(
    ("change", "tighter"),
    [
        ({}, True),
        ({"monthly_limit_cents": 4_000}, True),
        ({"monthly_limit_cents": 6_000}, False),
        ({"ask_above_cents": 500}, True),
        ({"ask_above_cents": 1_500}, False),
        ({"kinds": frozenset({"server"})}, True),
        ({"kinds": frozenset({"server", "database", "gpu"})}, False),
        ({"loop_limit": 2}, True),
        ({"loop_limit": 5}, False),
        ({"loop_window": timedelta(minutes=30)}, True),
        ({"lease": timedelta(days=30)}, False),
        ({"max_per_hour": 20}, False),
        ({"name": "Claude"}, True),
    ],
)
def test_is_tighter(change: dict, tighter: bool) -> None:  # type: ignore[type-arg]
    new = Policy(7_000, (replace(CLAUDE, **change),))
    assert is_tighter(Policy(7_000, (CLAUDE,)), new) is tighter


def test_an_end_date_may_come_sooner_but_not_later() -> None:
    end = datetime(2026, 12, 16, 17, 0, tzinfo=UTC)
    old = Policy(7_000, (replace(CLAUDE, valid_until=end),))

    def ending(when: datetime | None) -> Policy:
        return Policy(7_000, (replace(CLAUDE, valid_until=when),))

    assert is_tighter(old, ending(end)) and is_tighter(old, ending(end - timedelta(days=1)))
    assert not is_tighter(old, ending(end + timedelta(minutes=1)))
    assert not is_tighter(old, ending(None))
    assert is_tighter(Policy(7_000, (CLAUDE,)), old)


def test_a_new_agent_or_a_higher_cap_loosens() -> None:
    old = Policy(7_000, (CLAUDE,))
    assert not is_tighter(old, Policy(8_000, (CLAUDE,)))
    assert not is_tighter(old, Policy(7_000, (CLAUDE, AgentPolicy("x", "X", 0, 0, 0, frozenset()))))
    assert is_tighter(old, Policy(7_000, ()))
