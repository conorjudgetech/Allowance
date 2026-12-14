from allowance_rules import State
from tests.helpers import POLICY, ask, later, submit


def test_asking_again_with_the_same_key_changes_nothing() -> None:
    first = submit(POLICY, State(), ask(900, key="once"))
    again = submit(POLICY, first.state, ask(900, key="once"), later(hours=3))
    assert again.ok and again.state is first.state and again.decision is not None and again.decision.repeat
