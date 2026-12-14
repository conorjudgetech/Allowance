from dataclasses import replace
from datetime import UTC, datetime, timedelta
from itertools import count
from typing import Any

from allowance_rules import AgentPolicy, Policy, Request, Result, State, Submit, apply_event

T0 = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)
_keys = count(1)

CLAUDE = AgentPolicy(
    agent_id="claude",
    name="Claude Code",
    monthly_limit_cents=5_000,
    per_resource_limit_cents=2_000,
    ask_above_cents=1_000,
    kinds=frozenset({"server", "database"}),
)
CODEX = AgentPolicy(
    agent_id="codex",
    name="Codex",
    monthly_limit_cents=3_000,
    per_resource_limit_cents=1_500,
    ask_above_cents=500,
    kinds=frozenset({"server"}),
)
POLICY = Policy(monthly_cap_cents=7_000, agents=(CLAUDE, CODEX))


def policy(cap: int = 7_000, **claude: Any) -> Policy:
    return Policy(monthly_cap_cents=cap, agents=(replace(CLAUDE, **claude), CODEX))


def ask(
    monthly_cents: int = 900,
    kind: str = "server",
    size: str = "B1",
    agent_id: str = "claude",
    key: str | None = None,
    **more: Any,
) -> Request:
    return Request(
        agent_id=agent_id,
        kind=kind,
        size=size,
        region=more.pop("region", "northeurope"),
        name=more.pop("name", f"agt-{size.lower()}"),
        monthly_cents=monthly_cents,
        idempotency_key=key or f"k{next(_keys)}",
        **more,
    )


def submit(p: Policy, s: State, request: Request, at: datetime = T0, rid: str | None = None) -> Result:
    return apply_event(p, s, Submit(request, rid or f"r{next(_keys)}"), at)


def later(minutes: float = 0, hours: float = 0, days: float = 0) -> datetime:
    return T0 + timedelta(minutes=minutes, hours=hours, days=days)
