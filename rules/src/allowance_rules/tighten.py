from .model import AgentPolicy, Policy


def is_tighter(old: Policy, new: Policy) -> bool:
    if new.monthly_cap_cents > old.monthly_cap_cents:
        return False
    return all(_agent_is_tighter(old.agent(a.agent_id), a) for a in new.agents)


def _agent_is_tighter(old: AgentPolicy | None, new: AgentPolicy) -> bool:
    if old is None:
        return False
    if old.valid_until is not None and (new.valid_until is None or new.valid_until > old.valid_until):
        return False
    return (
        new.monthly_limit_cents <= old.monthly_limit_cents
        and new.per_resource_limit_cents <= old.per_resource_limit_cents
        and new.ask_above_cents <= old.ask_above_cents
        and new.kinds <= old.kinds
        and new.max_per_hour <= old.max_per_hour
        and new.loop_limit <= old.loop_limit
        and new.loop_window >= old.loop_window
        and new.lease <= old.lease
    )
