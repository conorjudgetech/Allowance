from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given
from hypothesis import strategies as st

from allowance_rules import AgentPolicy, Policy, euro, is_tighter, per_day, render_sentence
from tests.helpers import CLAUDE


@pytest.mark.parametrize(
    ("cents", "text"), [(0, "€0"), (380, "€3.80"), (500, "€5"), (100_000, "€1,000"), (-150, "-€1.50")]
)
def test_euro(cents: int, text: str) -> None:
    assert euro(cents) == text


@pytest.mark.parametrize(("monthly", "daily"), [(1_320, 43), (1_241, 41), (264_000, 8_679), (0, 0), (3_041, 100)])
def test_per_day(monthly: int, daily: int) -> None:
    assert per_day(monthly) == daily


def test_the_demo_sentence() -> None:
    assert render_sentence(CLAUDE) == (
        "Claude Code may run up to €50 a month on Azure, at most €20 for any one thing. Ask me above €10. "
        "Only databases and servers. What it creates expires after 7 days unless I keep it. "
        "Pause it if it asks for the same thing 3 times in 10 minutes. At most 10 asks an hour."
    )


def test_sentence_variants() -> None:
    def says(words: str, **change: object) -> bool:
        return f" {words} " in f" {render_sentence(replace(CLAUDE, **change))} "  # type: ignore[arg-type]

    assert says("Ask me about everything.", ask_above_cents=0)
    assert says("No need to ask me first.", ask_above_cents=2_000)
    assert says("Nothing may be created.", kinds=frozenset())
    assert "expires after 12 hours" in render_sentence(replace(CLAUDE, lease=timedelta(hours=12)))
    assert "At most 1 ask an hour." in render_sentence(replace(CLAUDE, max_per_hour=1))
    every = render_sentence(replace(CLAUDE, kinds=frozenset({"gpu", "server", "database"})))
    assert "Only GPU machines, databases and servers." in every
    until = datetime(2026, 12, 16, 17, 0, tzinfo=UTC)
    assert render_sentence(replace(CLAUDE, valid_until=until)).endswith("Until Wed 16 Dec 2026, 17:00 Dublin time.")
    summer = datetime(2027, 6, 30, 17, 0, tzinfo=UTC)
    assert render_sentence(replace(CLAUDE, valid_until=summer)).endswith("Until Wed 30 Jun 2027, 18:00 Dublin time.")


@pytest.mark.parametrize(
    ("change", "words"),
    [
        ({"lease": timedelta(hours=1)}, "What it creates expires after 1 hour unless I keep it."),
        ({"lease": timedelta(minutes=90)}, "What it creates expires after 1 hour unless I keep it."),
        ({"lease": timedelta(hours=23)}, "What it creates expires after 23 hours unless I keep it."),
        ({"lease": timedelta(days=1)}, "What it creates expires after 1 day unless I keep it."),
        ({"lease": timedelta(hours=36)}, "What it creates expires after 2 days unless I keep it."),
        ({"lease": timedelta(days=90)}, "What it creates expires after 90 days unless I keep it."),
        ({"loop_window": timedelta(seconds=90)}, "Pause it if it asks for the same thing 3 times in 1 minute."),
        (
            {"loop_window": timedelta(hours=2), "loop_limit": 4},
            "Pause it if it asks for the same thing 4 times in 120 minutes.",
        ),
        ({"ask_above_cents": 1_999}, "Ask me above €19.99."),
        ({"max_per_hour": 0}, "At most 0 asks an hour."),
    ],
)
def test_each_rule_in_words(change: dict, words: str) -> None:  # type: ignore[type-arg]
    assert f" {words} " in f" {render_sentence(replace(CLAUDE, **change))} "


def test_utc_does_not_depend_on_the_machines_time_zone() -> None:
    from allowance_rules.clock import DUBLIN, to_utc

    utc = to_utc(datetime(2027, 6, 30, 18, 0, tzinfo=DUBLIN))
    assert (utc.utcoffset(), utc.hour) == (timedelta(0), 17)


@given(st.integers(0, 5_000), st.integers(0, 5_000))
def test_different_limits_never_read_the_same(a: int, b: int) -> None:
    one, two = replace(CLAUDE, monthly_limit_cents=max(a, 2_000)), replace(CLAUDE, monthly_limit_cents=max(b, 2_000))
    assert (render_sentence(one) == render_sentence(two)) == (one == two)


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
