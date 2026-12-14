from dataclasses import replace
from datetime import timedelta

import pytest

from allowance_rules import AgentPolicy, Event, Outcome, Policy, Request, State, Submit, apply_event, decide
from tests.helpers import CLAUDE, POLICY, T0, ask, submit

EMPTY = State()


@pytest.mark.parametrize(
    ("p", "state", "request_", "outcome", "words"),
    [
        (POLICY, EMPTY, ask(900), "ALLOW", "€9 a month is under the €10 you set for asking first, and within Claude Code's limits."),
        (POLICY, EMPTY, ask(1_000), "ALLOW", "€10 a month is not over the €10 you set for asking first, and within Claude Code's limits."),
        (POLICY, EMPTY, ask(1), "ALLOW", "€0.01 a month is under the €10 you set for asking first, and within Claude Code's limits."),
        (POLICY, EMPTY, ask(1_380, "database", "S0"), "ASK", "€13.80 a month is over the €10 you set for asking first, so it waits for your yes."),
        (POLICY, EMPTY, ask(agent_id="stranger"), "DENY", "This agent is not on your list."),
    ],
)  # fmt: skip
def test_the_words_of_every_answer(p: Policy, state: State, request_: Request, outcome: str, words: str) -> None:
    d = decide(p, state, request_, T0)
    assert d.outcome is Outcome[outcome]
    assert [r.message for r in d.reasons] == [words]
    assert d.hold_cents == (request_.monthly_cents if outcome != "DENY" else 0)


ALLOWED = submit(POLICY, EMPTY, ask(900), T0, rid="a").state


@pytest.mark.parametrize(
    ("p", "state", "event", "at", "code", "words"),
    [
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
