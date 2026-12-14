from datetime import UTC, datetime

from allowance_rules import AgentPolicy

T0 = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)

CLAUDE = AgentPolicy(
    agent_id="claude",
    name="Claude Code",
    monthly_limit_cents=5_000,
    per_resource_limit_cents=2_000,
    ask_above_cents=1_000,
    kinds=frozenset({"server", "database"}),
)
