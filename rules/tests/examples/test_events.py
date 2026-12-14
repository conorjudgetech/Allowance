from dataclasses import replace
from datetime import timedelta

from allowance_rules import (
    Approve,
    Cancel,
    Created,
    Decline,
    Failed,
    Freeze,
    Keep,
    Pause,
    Policy,
    Released,
    Resume,
    State,
    Status,
    Unfreeze,
    apply_event,
    room,
    usage,
)
from allowance_rules.model import Outcome
from tests.helpers import CLAUDE, CODEX, POLICY, T0, ask, later, policy, submit


def made(rid: str, r=None):  # type: ignore[no-untyped-def]
    q = r or ask(1_320, kind="database", size="S0")
    return Created(rid, q.kind, q.size, q.region, q.monthly_cents)


def pending():  # type: ignore[no-untyped-def]
    q = ask(1_320, kind="database", size="S0", name="agt-staging-db")
    return q, submit(POLICY, State(), q, rid="db").state


def test_ask_then_approve_then_create_then_release() -> None:
    q, s = pending()
    assert s.records["db"].status is Status.PENDING
    s = apply_event(POLICY, s, Approve("db"), later(minutes=2)).state
    assert s.records["db"].status is Status.APPROVED and s.records["db"].expires_at == later(minutes=12)
    s = apply_event(POLICY, s, made("db", q), later(minutes=3)).state
    rec = s.records["db"]
    assert (rec.status, rec.expires_at, rec.lease_until) == (Status.CREATED, None, later(minutes=3, days=7))
    assert room(POLICY, s, "claude", later(days=3)) == 5_000 - 1_320
    s = apply_event(POLICY, s, Released("db"), later(days=4)).state
    assert s.records["db"].status is Status.RELEASED and room(POLICY, s, "claude", later(days=4)) == 5_000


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


def test_keep_extends_the_expiry_from_now() -> None:
    q = ask(900)
    s = submit(POLICY, State(), q, rid="s").state
    s = apply_event(POLICY, s, made("s", q), T0).state
    s = apply_event(POLICY, s, Keep("s"), later(days=6)).state
    assert s.records["s"].lease_until == later(days=13)


def test_the_stop_switch_refuses_approving_creating_and_keeping() -> None:
    q, s = pending()
    s = apply_event(POLICY, s, Approve("db"), T0).state
    stopped = apply_event(POLICY, s, Freeze(), T0).state
    assert apply_event(POLICY, stopped, made("db", q), T0).reason.code == "FROZEN"  # type: ignore[union-attr]
    again = apply_event(POLICY, stopped, Unfreeze(), T0).state
    assert apply_event(POLICY, again, made("db", q), T0).ok


def test_pause_and_resume() -> None:
    s = apply_event(POLICY, State(), Pause("claude"), T0).state
    assert s.paused == {"claude"}
    assert apply_event(POLICY, s, Resume("claude"), T0).state.paused == frozenset()
    assert apply_event(POLICY, s, Pause("nobody"), T0).reason.code == "UNKNOWN_AGENT"  # type: ignore[union-attr]


def test_a_paused_agent_cannot_have_anything_approved() -> None:
    _, s = pending()
    s = apply_event(POLICY, s, Pause("claude"), T0).state
    assert apply_event(POLICY, s, Approve("db"), T0).reason.code == "AGENT_PAUSED"  # type: ignore[union-attr]


def test_unknown_and_duplicate_ids() -> None:
    _, s = pending()
    assert apply_event(POLICY, s, Approve("nope"), T0).reason.code == "UNKNOWN_REQUEST"  # type: ignore[union-attr]
    assert submit(POLICY, s, ask(100), rid="db").reason.code == "DUPLICATE_ID"  # type: ignore[union-attr]


def test_release_only_what_runs() -> None:
    _, s = pending()
    assert apply_event(POLICY, s, Released("db"), T0).reason.code == "NOT_RUNNING"  # type: ignore[union-attr]
    assert apply_event(POLICY, s, Keep("db"), T0).reason.code == "NOT_RUNNING"  # type: ignore[union-attr]


def test_approving_does_not_count_the_ask_twice() -> None:
    _, s = pending()
    assert apply_event(policy(monthly_limit_cents=2_000), s, Approve("db"), T0).ok


def test_what_is_created_runs_for_the_agents_own_lease() -> None:
    three_days = policy(lease=timedelta(days=3))
    q = ask(900)
    s = submit(three_days, State(), q, rid="s").state
    s = apply_event(three_days, s, made("s", q), T0).state
    assert s.records["s"].lease_until == later(days=3)
    s = apply_event(three_days, s, Keep("s"), later(days=1)).state
    assert s.records["s"].lease_until == later(days=4)
    removed = Policy(7_000, (CODEX,))
    assert apply_event(removed, s, Keep("s"), later(days=2)).state.records["s"].lease_until == later(days=9)


def test_the_switches_always_work() -> None:
    for event in (Freeze(), Unfreeze(), Pause("claude"), Resume("claude")):
        assert apply_event(POLICY, State(), event, T0).ok


def test_after_a_loop_and_a_resume_the_owner_can_still_approve() -> None:
    s = State()
    for rid in ("one", "two", "three"):
        s = submit(POLICY, s, ask(1_320, kind="database", size="S0"), rid=rid).state
    assert s.records["three"].decision.reasons[0].code == "LOOP"
    s = apply_event(POLICY, s, Pause("claude"), T0).state
    s = apply_event(POLICY, s, Resume("claude"), T0).state
    assert apply_event(POLICY, s, Approve("two"), T0).ok


def test_each_step_keeps_only_the_times_that_apply() -> None:
    q, s = pending()

    def times(state: State) -> tuple[Status, object, object]:
        r = state.records["db"]
        return r.status, r.expires_at, r.lease_until

    assert times(s) == (Status.PENDING, later(minutes=10), None)
    s = apply_event(POLICY, s, Approve("db"), later(minutes=1)).state
    assert times(s) == (Status.APPROVED, later(minutes=11), None)
    assert times(apply_event(POLICY, s, Failed("db"), T0).state) == (Status.FAILED, None, None)
    assert times(apply_event(POLICY, s, Cancel("db"), T0).state) == (Status.CANCELLED, None, None)
    s = apply_event(POLICY, s, made("db", q), later(minutes=2)).state
    assert times(s) == (Status.CREATED, None, later(days=7, minutes=2))
    assert times(apply_event(POLICY, s, Released("db"), T0).state) == (Status.RELEASED, None, None)
    _, waiting = pending()
    assert times(apply_event(POLICY, waiting, Decline("db"), T0).state) == (Status.DECLINED, None, None)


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


def test_an_ask_approved_smaller_still_counts_as_what_was_asked_for_the_loop() -> None:
    _, s = pending()
    s = apply_event(POLICY, s, Approve("db", size="Basic", monthly_cents=450), T0).state
    for rid in ("b1", "b2"):
        s = submit(POLICY, s, ask(450, kind="database", size="Basic"), rid=rid).state
    assert [r.code for r in s.records["b2"].decision.reasons] == ["WITHIN_ALLOWANCE"]


def test_a_smaller_approval_is_checked_against_the_rules_too() -> None:
    _, s = pending()
    paused = apply_event(POLICY, s, Pause("claude"), T0).state
    refused = apply_event(POLICY, paused, Approve("db", size="Basic", monthly_cents=450), T0)
    assert refused.reason is not None and refused.reason.code == "AGENT_PAUSED"


def test_a_smaller_size_may_cost_as_little_as_one_cent() -> None:
    _, s = pending()
    assert apply_event(POLICY, s, Approve("db", size="Tiny", monthly_cents=1), T0).ok
