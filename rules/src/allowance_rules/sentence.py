from datetime import timedelta

from .clock import DUBLIN, to_utc
from .engine import KIND_WORDS, count, listed
from .model import AgentPolicy
from .money import euro


def render_sentence(agent: AgentPolicy) -> str:
    monthly, per, ask = (
        euro(c) for c in (agent.monthly_limit_cents, agent.per_resource_limit_cents, agent.ask_above_cents)
    )
    if agent.ask_above_cents == 0:
        approval = "approval for everything"
    elif agent.ask_above_cents >= agent.per_resource_limit_cents:
        approval = "no approval needed"
    else:
        approval = f"approval above {ask}"
    kinds = listed(KIND_WORDS[k] for k in agent.kinds)
    if agent.lease < timedelta(days=1):
        span = count(agent.lease // timedelta(hours=1), "hour")
    else:
        span = count(-(-agent.lease // timedelta(days=1)), "day")
    minutes = agent.loop_window // timedelta(minutes=1)
    parts = [
        f"Up to {monthly} a month and {per} per resource",
        approval,
        f"{kinds} only" if kinds else "nothing allowed",
        f"deleted after {span}",
        f"at most {count(agent.max_per_hour, 'request')} an hour",
        f"paused after {agent.loop_limit} repeats in {count(minutes, 'minute')}",
    ]
    if agent.valid_until is not None:
        local = to_utc(agent.valid_until).astimezone(DUBLIN)
        parts.append(f"until {local.day} {local:%b %Y, %H:%M}")
    return ", ".join(parts) + "."
