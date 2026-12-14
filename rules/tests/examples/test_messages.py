from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from allowance_rules import (
    AgentPolicy,
    Approve,
    Cancel,
    Created,
    Decline,
    Event,
    Failed,
    Keep,
    Outcome,
    Pause,
    Policy,
    Released,
    Request,
    Resume,
    State,
    Status,
    Submit,
    apply_event,
    decide,
)
from tests.helpers import CLAUDE, CODEX, POLICY, T0, ask, later, policy, submit

EMPTY = State()


def holding(*asks: tuple[str, str, int, str]) -> State:
    state = EMPTY
    for i, (agent_id, size, cents, kind) in enumerate(asks):
        state = submit(POLICY, state, ask(cents, kind=kind, size=size, agent_id=agent_id), T0, rid=f"h{i}").state
    return state


TWO_ASKS = holding(("claude", "B1", 100, "server"), ("claude", "B2", 100, "server"))
TWO_S0 = holding(("claude", "S0", 1380, "database"), ("claude", "S0", 1380, "database"))
NEARLY_FULL = holding(
    ("claude", "B1", 900, "server"),
    ("claude", "B2", 900, "server"),
    ("claude", "P1v3", 900, "server"),
    ("claude", "Basic", 900, "database"),
    ("claude", "S0", 900, "database"),
)
CAP_NEARLY_FULL = holding(
    ("codex", "B1", 1_500, "server"),
    ("codex", "B2", 1_500, "server"),
    ("claude", "B1", 900, "server"),
    ("claude", "B2", 900, "server"),
    ("claude", "P1v3", 900, "server"),
    ("claude", "Basic", 900, "database"),
)
AGENT_FULL = holding(
    *[
        ("claude", z, 1_000, k)
        for k, z in [("server", "B1"), ("server", "B2"), ("server", "P1v3"), ("database", "Basic"), ("database", "S0")]
    ]
)
CAP_FULL = holding(
    ("codex", "B1", 1_500, "server"),
    ("codex", "B2", 1_500, "server"),
    *[
        ("claude", z, 1_000, k)
        for k, z in [("server", "B1"), ("server", "B2"), ("server", "P1v3"), ("database", "Basic")]
    ],
)
EVERY_KIND = replace(CLAUDE, kinds=frozenset({"server", "database", "gpu"}))


@pytest.mark.parametrize(
    ("p", "state", "request_", "outcome", "words"),
    [
        (POLICY, EMPTY, ask(900), "ALLOW", "€9 a month is under the €10 you set for asking first, and within Claude Code's limits."),
        (POLICY, EMPTY, ask(1_000), "ALLOW", "€10 a month is not over the €10 you set for asking first, and within Claude Code's limits."),
        (POLICY, EMPTY, ask(1), "ALLOW", "€0.01 a month is under the €10 you set for asking first, and within Claude Code's limits."),
        (POLICY, EMPTY, ask(1_380, "database", "S0"), "ASK", "€13.80 a month is over the €10 you set for asking first, so it waits for your yes."),
        (POLICY, State(frozen=True), ask(), "DENY", "Every agent is stopped. Nothing can be created until you restart."),
        (POLICY, State(paused=frozenset({"claude"})), ask(), "DENY", "Claude Code is paused until you resume it."),
        (policy(valid_until=T0), EMPTY, ask(), "DENY", "Claude Code's allowance has ended. Renew it to let it ask again."),
        (POLICY, EMPTY, ask(currency="USD"), "DENY", "Prices must be in euro, not USD."),
        (POLICY, EMPTY, ask(currency=""), "DENY", "Prices must be in euro; this ask gave no currency."),
        (POLICY, EMPTY, ask(9.5), "DENY", "The price must be a whole number of cents, at least one."),  # type: ignore[arg-type]
        (POLICY, EMPTY, ask(99_999.5), "DENY", "The price must be a whole number of cents, at least one."),  # type: ignore[arg-type]
        (POLICY, EMPTY, ask(Decimal(900)), "DENY", "The price must be a whole number of cents, at least one."),  # type: ignore[arg-type]
        (POLICY, EMPTY, ask(0), "DENY", "The price must be at least one cent."),
        (POLICY, EMPTY, ask(-5), "DENY", "The price must be at least one cent."),
        (POLICY, EMPTY, ask(900, "gpu", "NC4as_T4_v3"), "DENY", "GPU machines are not on Claude Code's list (only databases and servers)."),
        (Policy(7_000, (EVERY_KIND,)), EMPTY, ask(900, "kubernetes", "x"), "DENY", "Kubernetes are not on Claude Code's list (only GPU machines, databases and servers)."),
        (Policy(7_000, (replace(CLAUDE, kinds=frozenset({"server"})),)), EMPTY, ask(900, "database", "S0"), "DENY", "Databases are not on Claude Code's list (only servers)."),
        (Policy(7_000, (replace(CLAUDE, kinds=frozenset()),)), EMPTY, ask(900), "DENY", "Servers are not on Claude Code's list (only nothing)."),
        (POLICY, EMPTY, ask(2_001), "DENY", "€20.01 a month is over the €20 limit for any one thing."),
        (POLICY, NEARLY_FULL, ask(900, size="X"), "DENY", "€9 a month is more than the €5 left of Claude Code's €50 a month."),
        (POLICY, CAP_NEARLY_FULL, ask(900, "database", "S0"), "DENY", "€9 a month is more than the €4 left under your €70 cap for all agents."),
        (POLICY, CAP_NEARLY_FULL, ask(400, "database", "S0"), "ALLOW", "€4 a month is under the €10 you set for asking first, and within Claude Code's limits."),
        (POLICY, AGENT_FULL, ask(1, "database", "S2"), "DENY", "€0.01 a month is more than the €0 left of Claude Code's €50 a month."),
        (POLICY, CAP_FULL, ask(1, "database", "S2"), "DENY", "€0.01 a month is more than the €0 left under your €70 cap for all agents."),
        (policy(max_per_hour=2), TWO_ASKS, ask(100, size="P1v3"), "DENY", "Claude Code may ask at most 2 times an hour."),
        (policy(max_per_hour=1), holding(("claude", "B1", 100, "server")), ask(100, size="B2"), "DENY", "Claude Code may ask at most 1 time an hour."),
        (POLICY, TWO_S0, ask(1_380, "database", "S0"), "DENY", "Claude Code has asked for this S0 3 times in 10 minutes. It looks stuck in a loop, so it is paused."),
        (POLICY, EMPTY, ask(agent_id="stranger"), "DENY", "This agent is not on your list."),
    ],
)  # fmt: skip
def test_the_words_of_every_answer(p: Policy, state: State, request_: Request, outcome: str, words: str) -> None:
    d = decide(p, state, request_, T0)
    assert d.outcome is Outcome[outcome]
    assert [r.message for r in d.reasons] == [words]
    assert d.hold_cents == (request_.monthly_cents if outcome != "DENY" else 0)


def test_every_broken_rule_is_named_in_order() -> None:
    d = decide(POLICY, EMPTY, ask(35_500, "gpu", "NC4as_T4_v3"), T0)
    assert [(r.code, r.message) for r in d.reasons] == [
        ("KIND_NOT_ALLOWED", "GPU machines are not on Claude Code's list (only databases and servers)."),
        ("OVER_PER_RESOURCE", "€355 a month is over the €20 limit for any one thing."),
        ("OVER_AGENT_LIMIT", "€355 a month is more than the €50 left of Claude Code's €50 a month."),
        ("OVER_OWNER_CAP", "€355 a month is more than the €70 left under your €70 cap for all agents."),
    ]


WAITING = submit(POLICY, EMPTY, ask(1_380, "database", "S0"), T0, rid="p").state
ALLOWED = submit(POLICY, EMPTY, ask(900), T0, rid="a").state
RUNNING = apply_event(POLICY, ALLOWED, Created("a", "server", "B1", "northeurope", 900), T0).state
NO_CODEX = Policy(7_000, (CODEX,))


@pytest.mark.parametrize(
    ("p", "state", "event", "at", "code", "words"),
    [
        (POLICY, WAITING, Approve("nope"), T0, "UNKNOWN_REQUEST", "There is no request nope."),
        (POLICY, replace(WAITING, frozen=True), Approve("p"), T0, "FROZEN", "Everything is stopped. Restart before approving."),
        (POLICY, ALLOWED, Approve("a"), T0, "NOT_PENDING", "This request is approved, not waiting for you."),
        (POLICY, WAITING, Approve("p", size="S2", monthly_cents=6_900), T0, "NOT_SMALLER", "Only a smaller size can be approved instead, for less than €13.80 a month."),
        (POLICY, WAITING, Approve("p", size="S0", monthly_cents=1_380), T0, "NOT_SMALLER", "Only a smaller size can be approved instead, for less than €13.80 a month."),
        (POLICY, WAITING, Approve("p", size="Basic"), T0, "NOT_SMALLER", "Only a smaller size can be approved instead, for less than €13.80 a month."),
        (POLICY, WAITING, Approve("p", monthly_cents=450), T0, "NOT_SMALLER", "Only a smaller size can be approved instead, for less than €13.80 a month."),
        (POLICY, WAITING, Approve("p", size="Basic", monthly_cents=0), T0, "NOT_SMALLER", "Only a smaller size can be approved instead, for less than €13.80 a month."),
        (POLICY, WAITING, Approve("p", size="Basic", monthly_cents=4.5), T0, "NOT_SMALLER", "Only a smaller size can be approved instead, for less than €13.80 a month."),  # type: ignore[arg-type]
        (POLICY, replace(WAITING, paused=frozenset({"claude"})), Approve("p"), T0, "AGENT_PAUSED", "Claude Code is paused until you resume it."),
        (NO_CODEX, WAITING, Approve("p"), T0, "UNKNOWN_AGENT", "This agent is not on your list."),
        (policy(valid_until=later(minutes=5)), WAITING, Approve("p"), later(minutes=5), "AGENT_EXPIRED", "Claude Code's allowance has ended. Renew it to let it ask again."),
        (policy(monthly_limit_cents=1_000), WAITING, Approve("p"), T0, "OVER_AGENT_LIMIT", "€13.80 a month is more than the €10 left of Claude Code's €10 a month."),
        (POLICY, replace(ALLOWED, frozen=True), Created("a", "server", "B1", "northeurope", 900), T0, "FROZEN", "Everything is stopped. Nothing can be created."),
        (POLICY, WAITING, Created("p", "database", "S0", "northeurope", 1_380), T0, "NOT_APPROVED", "Only an approved request can be created; this one is pending."),
        (policy(valid_until=later(minutes=5)), ALLOWED, Created("a", "server", "B1", "northeurope", 900), later(minutes=5), "AGENT_EXPIRED", "Claude Code's allowance has ended. Renew it to let it ask again."),
        (POLICY, ALLOWED, Created("a", "database", "B1", "northeurope", 900), T0, "CREATE_MISMATCH", "What was created (database B1 in northeurope at €9 a month) is not what was approved (server B1 in northeurope at €9 a month)."),
        (POLICY, ALLOWED, Created("a", "server", "B2", "northeurope", 900), T0, "CREATE_MISMATCH", "What was created (server B2 in northeurope at €9 a month) is not what was approved (server B1 in northeurope at €9 a month)."),
        (POLICY, ALLOWED, Created("a", "server", "B1", "westeurope", 900), T0, "CREATE_MISMATCH", "What was created (server B1 in westeurope at €9 a month) is not what was approved (server B1 in northeurope at €9 a month)."),
        (POLICY, ALLOWED, Created("a", "server", "B1", "northeurope", 901), T0, "CREATE_MISMATCH", "What was created (server B1 in northeurope at €9.01 a month) is not what was approved (server B1 in northeurope at €9 a month)."),
        (policy(ask_above_cents=500), ALLOWED, Created("a", "server", "B1", "northeurope", 900), T0, "ASK_ABOVE", "€9 a month is now over the €5 you set for asking first, so Claude Code must ask again for your yes."),
        (NO_CODEX, ALLOWED, Created("a", "server", "B1", "northeurope", 900), T0, "UNKNOWN_AGENT", "This agent is not on your list."),
        (POLICY, WAITING, Failed("p"), T0, "NOT_APPROVED", "Only a request being created can fail; this one is pending."),
        (POLICY, ALLOWED, Released("a"), T0, "NOT_RUNNING", "Only a running resource can be released; this one is approved."),
        (POLICY, replace(RUNNING, frozen=True), Keep("a"), T0, "FROZEN", "Everything is stopped. Restart before keeping anything."),
        (POLICY, ALLOWED, Keep("a"), T0, "NOT_RUNNING", "Only a running resource can be kept; this one is approved."),
        (POLICY, ALLOWED, Decline("a"), T0, "NOT_ALLOWED_NOW", "This request is already approved."),
        (POLICY, RUNNING, Cancel("a"), T0, "NOT_ALLOWED_NOW", "This request is already created."),
        (POLICY, EMPTY, Pause("stranger"), T0, "UNKNOWN_AGENT", "This agent is not on your list."),
        (POLICY, EMPTY, Resume("stranger"), T0, "UNKNOWN_AGENT", "This agent is not on your list."),
        (POLICY, ALLOWED, Submit(ask(900, size="B2"), "a"), T0, "DUPLICATE_ID", "The request id a is already used."),
    ],
)  # fmt: skip
def test_a_refused_event_says_why_and_changes_nothing(
    p: Policy, state: State, event: Event, at: object, code: str, words: str
) -> None:
    result = apply_event(p, state, event, at)  # type: ignore[arg-type]
    assert result.ok is False
    assert result.reason is not None and (result.reason.code, result.reason.message) == (code, words)
    assert result.state == state


@pytest.mark.parametrize(
    ("state", "event", "rid", "code", "words"),
    [
        (WAITING, Approve("p"), "p", "EXPIRED", "This request expired before it was approved. Nothing was created."),
        (ALLOWED, Created("a", "server", "B1", "northeurope", 900), "a", "EXPIRED", "This request expired before it was created. Delete what was made."),
    ],
)  # fmt: skip
def test_ten_minutes_later_a_waiting_request_has_expired(
    state: State, event: Event, rid: str, code: str, words: str
) -> None:
    result = apply_event(POLICY, state, event, later(minutes=10))
    assert result.ok is False
    assert result.reason is not None and (result.reason.code, result.reason.message) == (code, words)
    expired = result.state.records[rid]
    assert (expired.status, expired.expires_at) == (Status.EXPIRED, None)
    assert apply_event(POLICY, state, event, later(minutes=9.99)).ok


def test_the_engine_never_guesses_a_time_zone() -> None:
    with pytest.raises(ValueError, match=r"^time must be an aware datetime; the engine never guesses a time zone$"):
        decide(POLICY, EMPTY, ask(), T0.replace(tzinfo=None))


@pytest.mark.parametrize(
    ("agents", "cap", "errors"),
    [
        ((CLAUDE,), 100_001, ["The monthly cap must be a whole number of cents from €0 to €1,000."]),
        ((), -1, ["The monthly cap must be a whole number of cents from €0 to €1,000."]),
        ((), 7_000.0, ["The monthly cap must be a whole number of cents from €0 to €1,000."]),
        ((replace(CLAUDE, agent_id=""),), 7_000, ["Every agent needs an id and a name."]),
        ((replace(CLAUDE, name=" "),), 7_000, ["Every agent needs an id and a name."]),
        ((replace(CLAUDE, name=" ", monthly_limit_cents=-1),), 7_000, ["Every agent needs an id and a name.", "claude's monthly limit must be a whole number of cents from €0 to €1,000."]),
        ((replace(CLAUDE, agent_id="", name="", monthly_limit_cents=-1),), 7_000, ["Every agent needs an id and a name.", "An agent's monthly limit must be a whole number of cents from €0 to €1,000."]),
        ((CLAUDE, replace(CLAUDE, name="Another")), 7_000, ["Each agent may appear only once: claude appears twice."]),
        (
            (replace(CLAUDE, monthly_limit_cents=100_001, per_resource_limit_cents=1.5, ask_above_cents=-1),),
            7_000,
            [
                "Claude Code's monthly limit must be a whole number of cents from €0 to €1,000.",
                "Claude Code's limit for one thing must be a whole number of cents from €0 to €1,000.",
                "Claude Code's ask-first amount must be a whole number of cents from €0 to €1,000.",
            ],
        ),
        (
            (replace(CLAUDE, ask_above_cents=3_000),),
            7_000,
            [
                "For Claude Code, asking first must start at or below the limit for one thing, and that must be at or "
                "below the monthly limit."
            ],
        ),
        ((replace(CLAUDE, per_resource_limit_cents=6_000),), 7_000, [
            "For Claude Code, asking first must start at or below the limit for one thing, and that must be at or "
            "below the monthly limit."
        ]),
        ((replace(CLAUDE, kinds=frozenset({"server", "k8s", "vm"})),), 7_000, ["Claude Code lists kinds that do not exist: k8s, vm."]),
        (
            (replace(CLAUDE, max_per_hour=1_001, loop_limit=101, loop_window=timedelta(days=1, seconds=1), lease=timedelta(days=90, seconds=1)),),
            7_000,
            [
                "Claude Code may make from 0 to 1,000 asks an hour.",
                "Claude Code's loop limit must be from 2 to 100 asks.",
                "Claude Code's loop window must be from a minute to a day.",
                "What Claude Code creates must expire after an hour to 90 days.",
            ],
        ),
        (
            (replace(CLAUDE, max_per_hour=-1, loop_limit=1, loop_window=timedelta(seconds=59), lease=timedelta(minutes=59)),),
            7_000,
            [
                "Claude Code may make from 0 to 1,000 asks an hour.",
                "Claude Code's loop limit must be from 2 to 100 asks.",
                "Claude Code's loop window must be from a minute to a day.",
                "What Claude Code creates must expire after an hour to 90 days.",
            ],
        ),
        ((replace(CLAUDE, max_per_hour=True, loop_limit=2.0),), 7_000, [
            "Claude Code may make from 0 to 1,000 asks an hour.",
            "Claude Code's loop limit must be from 2 to 100 asks.",
        ]),
        ((replace(CLAUDE, valid_until=T0.replace(tzinfo=None)),), 7_000, ["Claude Code's end date must include a time zone."]),
        ((replace(CLAUDE, monthly_limit_cents=100_000, max_per_hour=1_000, loop_limit=100, loop_window=timedelta(days=1), lease=timedelta(days=90)),), 100_000, []),
        ((replace(CLAUDE, monthly_limit_cents=0, per_resource_limit_cents=0, ask_above_cents=0, max_per_hour=0, loop_limit=2, loop_window=timedelta(minutes=1), lease=timedelta(hours=1)),), 0, []),
    ],
)  # fmt: skip
def test_policy_validation_says_exactly_what_is_wrong(
    agents: tuple[AgentPolicy, ...], cap: int, errors: list[str]
) -> None:
    assert Policy(cap, agents).validate() == errors
