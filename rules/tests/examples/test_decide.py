from dataclasses import replace

import pytest

from allowance_rules import Freeze, Outcome, Pause, State, apply_event, decide, room
from tests.helpers import CLAUDE, POLICY, T0, ask, later, policy, submit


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


def test_gpu_machine_breaks_three_rules_and_says_so() -> None:
    d = decide(POLICY, State(), ask(264_000, kind="gpu", size="NC24ads_A100_v4"), T0)
    assert d.outcome is Outcome.DENY and d.hold_cents == 0
    assert codes(d) == ["KIND_NOT_ALLOWED", "OVER_PER_RESOURCE", "OVER_AGENT_LIMIT", "OVER_OWNER_CAP"]
    assert d.reasons[0].message == "GPU machines are not on Claude Code's list (only databases and servers)."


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


def test_frozen_refuses_everything() -> None:
    s = apply_event(POLICY, State(), Freeze(), T0).state
    assert codes(decide(POLICY, s, ask(100), T0))[0] == "FROZEN"


def test_paused_agent_is_refused_and_the_other_is_not() -> None:
    s = apply_event(POLICY, State(), Pause("claude"), T0).state
    assert "AGENT_PAUSED" in codes(decide(POLICY, s, ask(100), T0))
    assert decide(POLICY, s, ask(100, agent_id="codex"), T0).outcome is Outcome.ALLOW


def test_the_agent_limit_counts_running_and_waiting() -> None:
    s = submit(POLICY, State(), ask(1_900, size="P1v3")).state
    s = submit(POLICY, s, ask(1_000, size="B2")).state
    s = submit(POLICY, s, ask(1_600, kind="database", size="S2")).state
    assert room(POLICY, s, "claude", T0) == 500
    d = decide(POLICY, s, ask(600, size="B1"), T0)
    assert d.outcome is Outcome.DENY and codes(d) == ["OVER_AGENT_LIMIT"]
    assert d.reasons[0].message == "€6 a month is more than the €5 left of Claude Code's €50 a month."


def test_the_owner_cap_counts_every_agent() -> None:
    p = policy(cap=2_500)
    s = submit(p, State(), ask(1_500, agent_id="codex", kind="server", size="P1v3")).state
    d = decide(p, s, ask(1_100), T0)
    assert codes(d) == ["OVER_OWNER_CAP"]


def test_waiting_asks_stop_holding_room_when_they_expire() -> None:
    s = submit(POLICY, State(), ask(1_900, size="P1v3")).state
    assert room(POLICY, s, "claude", T0) == 3_100
    assert room(POLICY, s, "claude", later(minutes=10)) == 5_000


def test_the_third_similar_ask_in_ten_minutes_is_a_loop() -> None:
    s = State()
    for m in (0, 1):
        r = submit(POLICY, s, ask(900), later(minutes=m))
        assert r.decision is not None and r.decision.outcome is Outcome.ALLOW
        s = r.state
    third = decide(POLICY, s, ask(900), later(minutes=2))
    assert third.outcome is Outcome.DENY and codes(third) == ["LOOP"]
    assert third.reasons[0].message.startswith("Claude Code has asked for this B1 3 times in 10 minutes.")


def test_a_different_size_or_an_old_ask_is_not_a_loop() -> None:
    s = submit(POLICY, State(), ask(900), later(minutes=0)).state
    s = submit(POLICY, s, ask(900), later(minutes=1)).state
    assert decide(POLICY, s, ask(1_000, size="B2"), later(minutes=2)).outcome is Outcome.ALLOW
    assert decide(POLICY, s, ask(900), later(minutes=10, hours=0)).outcome is Outcome.ALLOW


def test_the_loop_counts_refused_asks_too() -> None:
    s = submit(POLICY, State(), ask(2_500), later(minutes=0)).state
    s = submit(POLICY, s, ask(2_500), later(minutes=1)).state
    assert "LOOP" in codes(decide(POLICY, s, ask(900), later(minutes=2)))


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


def test_a_rule_change_does_not_apply_to_what_is_already_running() -> None:
    s = submit(POLICY, State(), ask(900)).state
    tighter = replace(
        POLICY, agents=(replace(CLAUDE, monthly_limit_cents=800, per_resource_limit_cents=800, ask_above_cents=0),)
    )
    assert room(tighter, s, "claude", T0) == 0


def test_usage_splits_running_from_waiting() -> None:
    from allowance_rules import Approve, Created, usage

    q = ask(900)
    s = submit(POLICY, State(), q, rid="srv").state
    s = apply_event(POLICY, s, Created("srv", q.kind, q.size, q.region, q.monthly_cents), T0).state
    s = submit(POLICY, s, ask(1_320, kind="database", size="S0"), rid="db").state
    assert usage(s, T0) == (900, 1_320)
    assert usage(s, T0, "claude") == (900, 1_320) and usage(s, T0, "codex") == (0, 0)
    s = apply_event(POLICY, s, Approve("db"), T0).state
    assert usage(s, later(minutes=11)) == (900, 0)
    assert room(POLICY, s, "nobody", T0) == 0


def test_usage_adds_up_everything_running_and_waiting() -> None:
    from allowance_rules import Created, usage

    s = State()
    for rid, size in (("a", "B1"), ("b", "B2")):
        q = ask(900, size=size)
        s = submit(POLICY, s, q, rid=rid).state
        s = apply_event(POLICY, s, Created(rid, q.kind, q.size, q.region, 900), T0).state
    for rid, size in (("c", "S0"), ("d", "Basic")):
        s = submit(POLICY, s, ask(1_100, kind="database", size=size), rid=rid).state
    assert usage(s, T0) == (1_800, 2_200)


def test_room_is_the_smaller_of_the_agents_room_and_the_owners() -> None:
    s = submit(POLICY, State(), ask(1_000), rid="c").state
    for i, size in enumerate(["B1", "B2"]):
        s = submit(POLICY, s, ask(1_500, size=size, agent_id="codex"), rid=f"x{i}").state
    assert room(POLICY, s, "claude", T0) == 3_000
    assert room(POLICY, s, "codex", T0) == 0
    assert room(policy(cap=100_000), s, "claude", T0) == 4_000
