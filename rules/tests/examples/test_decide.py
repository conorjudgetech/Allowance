from allowance_rules import Outcome, State, decide
from tests.helpers import POLICY, T0, ask, later, submit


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


def test_unknown_agent() -> None:
    assert codes(decide(POLICY, State(), ask(agent_id="mallory"), T0)) == ["UNKNOWN_AGENT"]


def test_the_same_key_gets_the_same_answer() -> None:
    first = submit(POLICY, State(), ask(900, key="once"))
    again = decide(POLICY, first.state, ask(99_999, kind="gpu", key="once"), later(hours=3))
    assert again.repeat and again.outcome is Outcome.ALLOW and again.request_id == first.decision.request_id  # type: ignore[union-attr]
