from datetime import datetime

from .clock import to_utc
from .model import Decision, Outcome, Policy, Reason, Request, State
from .money import euro

UNKNOWN = "This agent is not on your list."


def decide(policy: Policy, state: State, request: Request, now: datetime) -> Decision:
    now = to_utc(now)
    agent = policy.agent(request.agent_id)
    if agent is None:
        return Decision(Outcome.DENY, (Reason("UNKNOWN_AGENT", UNKNOWN),), 0)
    amount = request.monthly_cents
    line = f"the {euro(agent.ask_above_cents)} you set for asking first"
    if amount > agent.ask_above_cents:
        why = f"{euro(amount)} a month is over {line}, so it waits for your yes."
        return Decision(Outcome.ASK, (Reason("ASK_ABOVE", why),), amount)
    under = "under" if amount < agent.ask_above_cents else "not over"
    why = f"{euro(amount)} a month is {under} {line}, and within {agent.name}'s limits."
    return Decision(Outcome.ALLOW, (Reason("WITHIN_ALLOWANCE", why),), amount)
