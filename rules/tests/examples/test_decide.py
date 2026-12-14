import pytest

from allowance_rules import Outcome, State, decide
from tests.helpers import POLICY, T0, ask, later, policy, submit


def codes(d) -> list[str]:  # type: ignore[no-untyped-def]
    return [r.code for r in d.reasons]


def test_small_server_is_allowed_at_once() -> None:
    d = decide(POLICY, State(), ask(900), T0)
    assert (d.outcome, codes(d), d.hold_cents) == (Outcome.ALLOW, ["WITHIN_ALLOWANCE"], 900)
    assert (
        d.reasons[0].message == "€9 a month is under the €10 you set for asking first, and within Claude Code's limits."
    )


def test_database_over_the_ask_line_asks_the_owner() -> None:
    d = decide(POLICY, State(), ask(1_320, kind="database", size="S0"), T0)
    assert (d.outcome, codes(d), d.hold_cents) == (Outcome.ASK, ["ASK_ABOVE"], 1_320)
    assert "€13.20 a month is over the €10 you set for asking first" in d.reasons[0].message


def test_exactly_the_ask_line_is_allowed() -> None:
    assert decide(POLICY, State(), ask(1_000), T0).outcome is Outcome.ALLOW


@pytest.mark.parametrize(
    ("changes", "request_kwargs", "code"),
    [
        ({}, {"currency": "USD"}, "CURRENCY"),
        ({}, {"monthly_cents": 0}, "BAD_AMOUNT"),
        ({}, {"monthly_cents": -5}, "BAD_AMOUNT"),
        (
            {"kinds": frozenset({"server"})},
            {"kind": "database", "size": "S0", "monthly_cents": 900},
            "KIND_NOT_ALLOWED",
        ),
        ({}, {"monthly_cents": 2_001}, "OVER_PER_RESOURCE"),
        ({"monthly_limit_cents": 2_000, "per_resource_limit_cents": 2_000}, {"monthly_cents": 2_000}, None),
        ({"valid_until": T0}, {}, "AGENT_EXPIRED"),
    ],
)
def test_each_rule_on_its_own(changes: dict, request_kwargs: dict, code: str | None) -> None:  # type: ignore[type-arg]
    args = {"monthly_cents": 900, **request_kwargs}
    d = decide(policy(**changes), State(), ask(**args), T0)
    if code is None:
        assert d.outcome is not Outcome.DENY
    else:
        assert d.outcome is Outcome.DENY and code in codes(d)


def test_float_and_bool_prices_are_refused() -> None:
    assert codes(decide(POLICY, State(), ask(12.41), T0)) == ["BAD_AMOUNT"]  # type: ignore[arg-type]
    assert codes(decide(POLICY, State(), ask(True), T0)) == ["BAD_AMOUNT"]


def test_unknown_agent() -> None:
    assert codes(decide(POLICY, State(), ask(agent_id="mallory"), T0)) == ["UNKNOWN_AGENT"]


def test_the_hourly_limit() -> None:
    p = policy(max_per_hour=2, loop_limit=100)
    s = submit(p, State(), ask(100, size="a"), later(minutes=0)).state
    s = submit(p, s, ask(100, size="b"), later(minutes=1)).state
    assert codes(decide(p, s, ask(100, size="c"), later(minutes=2))) == ["RATE_LIMIT"]
    assert (
        decide(p, s, ask(100, size="c"), later(minutes=60, hours=0) + (later(minutes=0.5) - later())).outcome
        is Outcome.ALLOW
    )


def test_the_same_key_gets_the_same_answer() -> None:
    first = submit(POLICY, State(), ask(900, key="once"))
    again = decide(POLICY, first.state, ask(99_999, kind="gpu", key="once"), later(hours=3))
    assert again.repeat and again.outcome is Outcome.ALLOW and again.request_id == first.decision.request_id  # type: ignore[union-attr]
