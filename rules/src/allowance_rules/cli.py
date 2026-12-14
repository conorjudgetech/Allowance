import argparse
import json
import sys
from collections.abc import Sequence
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from . import __version__
from .clock import to_utc
from .engine import decide, room
from .model import AgentPolicy, Policy, Request, State
from .money import euro, per_day
from .sentence import render_sentence


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="allowance-rules", description="The rules engine for Allowance.")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    # See also: https://docs.python.org/3/library/argparse.html#subcommands
    commands = parser.add_subparsers(dest="command", required=True)
    explain = commands.add_parser("explain", help="explain the decision for one request")
    explain.add_argument("policy", type=Path)
    explain.add_argument("request", type=Path)
    args = parser.parse_args(argv)

    try:
        policy = _policy(json.loads(args.policy.read_text()))
    except (OSError, KeyError, TypeError, ValueError) as e:
        return _fail(f"The policy file is not valid: {e!r}.")
    if errors := policy.validate():
        return _fail("\n".join(errors))
    try:
        data = json.loads(args.request.read_text())
        now = to_utc(datetime.fromisoformat(data["now"]))
        request = Request(
            **{k: str(data[k]) for k in ("agent_id", "kind", "size", "region", "name", "idempotency_key")},
            monthly_cents=int(data["monthly_cents"]),
            currency=str(data.get("currency", "EUR")),
            reason=str(data.get("reason", "")),
        )
    except (OSError, KeyError, TypeError, ValueError) as e:
        return _fail(f"The request file is not valid: {e!r}.")

    state = State()
    d = decide(policy, state, request, now)
    agent = policy.agent(request.agent_id)
    who = f"{agent.name} ({agent.agent_id})" if agent else request.agent_id
    price = f"{euro(request.monthly_cents)} a month ({euro(per_day(request.monthly_cents))} a day)"
    print(f"{d.outcome}: {request.kind} {request.size} in {request.region} at {price} for {who}")
    for reason in d.reasons:
        print(f"  {reason.code}: {reason.message}")
    if agent:
        print(f"room left: {euro(room(policy, state, agent.agent_id, now))} a month")
        print(f"rules: {render_sentence(agent)}")
    return 0


def _policy(data: dict[str, Any]) -> Policy:
    def agent(a: dict[str, Any]) -> AgentPolicy:
        until = a.get("valid_until")
        return AgentPolicy(
            **{
                k: a[k]
                for k in ("agent_id", "name", "monthly_limit_cents", "per_resource_limit_cents", "ask_above_cents")
            },
            kinds=frozenset(a["kinds"]),
            max_per_hour=a.get("max_per_hour", 10),
            loop_limit=a.get("loop_limit", 3),
            loop_window=timedelta(minutes=a.get("loop_window_minutes", 10)),
            lease=timedelta(days=a.get("lease_days", 7)),
            valid_until=datetime.fromisoformat(until) if until else None,
        )

    return Policy(data["monthly_cap_cents"], tuple(agent(a) for a in data["agents"]))


def _fail(message: str) -> int:
    print(f"allowance-rules: {message}", file=sys.stderr)
    return 2
