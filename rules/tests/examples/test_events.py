from dataclasses import replace

from allowance_rules import Approve, State, apply_event
from allowance_rules.model import Outcome
from tests.helpers import CLAUDE, POLICY, T0, ask, later, policy, submit


def pending():  # type: ignore[no-untyped-def]
    q = ask(1_320, kind="database", size="S0", name="agt-staging-db")
    return q, submit(POLICY, State(), q, rid="db").state


def test_approval_rechecks_the_rules_in_force_now() -> None:
    _, s = pending()
    tighter = replace(POLICY, agents=(replace(CLAUDE, kinds=frozenset({"server"})),))
    r = apply_event(tighter, s, Approve("db"), T0)
    assert not r.ok and r.reason.code == "KIND_NOT_ALLOWED"  # type: ignore[union-attr]


def test_unknown_and_duplicate_ids() -> None:
    _, s = pending()
    assert apply_event(POLICY, s, Approve("nope"), T0).reason.code == "UNKNOWN_REQUEST"  # type: ignore[union-attr]
    assert submit(POLICY, s, ask(100), rid="db").reason.code == "DUPLICATE_ID"  # type: ignore[union-attr]


def test_approving_does_not_count_the_ask_twice() -> None:
    _, s = pending()
    assert apply_event(policy(monthly_limit_cents=2_000), s, Approve("db"), T0).ok


def test_asking_again_with_the_same_key_changes_nothing() -> None:
    first = submit(POLICY, State(), ask(900, key="once"))
    again = submit(POLICY, first.state, ask(900, key="once"), later(hours=3))
    assert again.ok and again.state is first.state and again.decision is not None and again.decision.repeat


def test_an_ask_exactly_an_hour_old_no_longer_counts_toward_the_hourly_limit() -> None:
    once = policy(max_per_hour=1)
    s = submit(once, State(), ask(100), T0).state
    assert submit(once, s, ask(100, size="B2"), later(minutes=59)).decision.outcome is Outcome.DENY  # type: ignore[union-attr]
    assert submit(once, s, ask(100, size="B2"), later(hours=1)).decision.outcome is Outcome.ALLOW  # type: ignore[union-attr]


def test_a_smaller_size_may_cost_as_little_as_one_cent() -> None:
    _, s = pending()
    assert apply_event(POLICY, s, Approve("db", size="Tiny", monthly_cents=1), T0).ok
