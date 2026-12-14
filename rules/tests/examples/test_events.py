from allowance_rules import State
from allowance_rules.model import Outcome
from tests.helpers import POLICY, T0, ask, later, policy, submit


def test_asking_again_with_the_same_key_changes_nothing() -> None:
    first = submit(POLICY, State(), ask(900, key="once"))
    again = submit(POLICY, first.state, ask(900, key="once"), later(hours=3))
    assert again.ok and again.state is first.state and again.decision is not None and again.decision.repeat


def test_an_ask_exactly_an_hour_old_no_longer_counts_toward_the_hourly_limit() -> None:
    once = policy(max_per_hour=1)
    s = submit(once, State(), ask(100), T0).state
    assert submit(once, s, ask(100, size="B2"), later(minutes=59)).decision.outcome is Outcome.DENY  # type: ignore[union-attr]
    assert submit(once, s, ask(100, size="B2"), later(hours=1)).decision.outcome is Outcome.ALLOW  # type: ignore[union-attr]
