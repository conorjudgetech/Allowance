from datetime import timedelta

from .clock import DUBLIN, to_utc
from .engine import KIND_WORDS, count, listed
from .model import AgentPolicy
from .money import euro


def render_sentence(agent: AgentPolicy) -> str:
    monthly, per, ask = (
        euro(c) for c in (agent.monthly_limit_cents, agent.per_resource_limit_cents, agent.ask_above_cents)
    )
    parts = [f"{agent.name} may run up to {monthly} a month on Azure, at most {per} for any one thing."]
    if agent.ask_above_cents == 0:
        parts.append("Ask me about everything.")
    elif agent.ask_above_cents >= agent.per_resource_limit_cents:
        parts.append("No need to ask me first.")
    else:
        parts.append(f"Ask me above {ask}.")
    kinds = listed(KIND_WORDS[k] for k in agent.kinds)
    parts.append(f"Only {kinds}." if kinds else "Nothing may be created.")
    if agent.lease < timedelta(days=1):
        span = count(agent.lease // timedelta(hours=1), "hour")
    else:
        span = count(-(-agent.lease // timedelta(days=1)), "day")
    parts.append(f"What it creates expires after {span} unless I keep it.")
    minutes = agent.loop_window // timedelta(minutes=1)
    parts.append(f"Pause it if it asks for the same thing {agent.loop_limit} times in {count(minutes, 'minute')}.")
    parts.append(f"At most {count(agent.max_per_hour, 'ask')} an hour.")
    if agent.valid_until is not None:
        local = to_utc(agent.valid_until).astimezone(DUBLIN)
        parts.append(f"Until {local:%a} {local.day} {local:%b %Y, %H:%M} Dublin time.")
    return " ".join(parts)
