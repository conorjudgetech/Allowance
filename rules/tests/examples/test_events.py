from dataclasses import replace

from allowance_rules import Approve, Cancel, Created, Decline, Failed, State, Status, apply_event, room, usage
from allowance_rules.model import Outcome
from tests.helpers import CLAUDE, POLICY, T0, ask, later, policy, submit


def made(rid: str, r=None):  # type: ignore[no-untyped-def]
    q = r or ask(1_320, kind="database", size="S0")
    return Created(rid, q.kind, q.size, q.region, q.monthly_cents)


def pending():  # type: ignore[no-untyped-def]
    q = ask(1_320, kind="database", size="S0", name="agt-staging-db")
    return q, submit(POLICY, State(), q, rid="db").state


def test_allowed_asks_go_straight_to_being_created() -> None:
    q = ask(900)
    r = submit(POLICY, State(), q, rid="s")
    assert r.decision.outcome is Outcome.ALLOW and r.state.records["s"].status is Status.APPROVED  # type: ignore[union-attr]
    assert apply_event(POLICY, r.state, made("s", q), later(minutes=1)).ok


def test_created_must_match_what_was_approved() -> None:
    _q, s = pending()
    s = apply_event(POLICY, s, Approve("db"), T0).state
    wrong = Created("db", "database", "S2", "northeurope", 1_320)
    r = apply_event(POLICY, s, wrong, T0)
    assert not r.ok and r.reason.code == "CREATE_MISMATCH"  # type: ignore[union-attr]
    assert "What was created (database S2 in northeurope at €13.20 a month)" in r.reason.message  # type: ignore[union-attr]


def test_nothing_is_created_without_approval_or_after_expiry() -> None:
    q, s = pending()
    r = apply_event(POLICY, s, made("db", q), T0)
    assert not r.ok and r.reason.code == "NOT_APPROVED"  # type: ignore[union-attr]
    s = apply_event(POLICY, s, Approve("db"), T0).state
    r = apply_event(POLICY, s, made("db", q), later(minutes=10))
    assert not r.ok and r.reason.code == "EXPIRED"  # type: ignore[union-attr]


def test_approval_rechecks_the_rules_in_force_now() -> None:
    _, s = pending()
    tighter = replace(POLICY, agents=(replace(CLAUDE, kinds=frozenset({"server"})),))
    r = apply_event(tighter, s, Approve("db"), T0)
    assert not r.ok and r.reason.code == "KIND_NOT_ALLOWED"  # type: ignore[union-attr]


def test_creating_rechecks_the_ask_line_if_it_was_lowered() -> None:
    q = ask(900)
    s = submit(POLICY, State(), q, rid="s").state
    lower = replace(POLICY, agents=(replace(CLAUDE, ask_above_cents=500),))
    r = apply_event(lower, s, made("s", q), T0)
    assert not r.ok and r.reason.code == "ASK_ABOVE"  # type: ignore[union-attr]


def test_decline_cancel_and_fail() -> None:
    _, s = pending()
    assert apply_event(POLICY, s, Decline("db"), T0).state.records["db"].status is Status.DECLINED
    assert apply_event(POLICY, s, Cancel("db"), T0).state.records["db"].status is Status.CANCELLED
    s2 = apply_event(POLICY, s, Approve("db"), T0).state
    s2 = apply_event(POLICY, s2, Failed("db"), T0).state
    assert s2.records["db"].status is Status.FAILED and room(POLICY, s2, "claude", T0) == 5_000
    r = apply_event(POLICY, s2, Decline("db"), T0)
    assert not r.ok and r.reason.message == "This request is already failed."  # type: ignore[union-attr]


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


def test_every_answer_is_kept_with_its_request_id() -> None:
    r = submit(POLICY, State(), ask(900), rid="mine")
    assert r.decision is not None and r.decision.request_id == "mine"
    assert r.state.records["mine"].decision.request_id == "mine"
    denied = submit(POLICY, State(), ask(900, kind="gpu"), rid="no").state.records["no"]
    assert (denied.status, denied.expires_at, denied.lease_until) == (Status.DENIED, None, None)


def test_lowering_the_ask_line_to_exactly_the_price_still_lets_it_be_created() -> None:
    q = ask(900)
    s = submit(POLICY, State(), q, rid="s").state
    assert apply_event(policy(ask_above_cents=900), s, made("s", q), T0).ok


def test_the_owner_can_approve_a_smaller_size_instead() -> None:
    q, s = pending()
    s = apply_event(POLICY, s, Approve("db", size="Basic", monthly_cents=450), T0).state
    record = s.records["db"]
    assert (record.status, record.request.size, record.terms.size, record.terms.monthly_cents) == (
        Status.APPROVED,
        "S0",
        "Basic",
        450,
    )
    assert usage(s, T0) == (0, 450)
    bigger = apply_event(POLICY, s, made("db", q), T0)
    assert bigger.reason is not None and bigger.reason.code == "CREATE_MISMATCH"
    smaller = Created("db", "database", "Basic", q.region, 450)
    assert apply_event(POLICY, s, smaller, T0).state.records["db"].status is Status.CREATED


def test_a_smaller_size_may_cost_as_little_as_one_cent() -> None:
    _, s = pending()
    assert apply_event(POLICY, s, Approve("db", size="Tiny", monthly_cents=1), T0).ok
