from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum

from .money import euro

MAX_CENTS = 100_000
DEFAULT_LEASE = timedelta(days=7)
KINDS = frozenset({"server", "database", "gpu"})


class Outcome(StrEnum):
    ALLOW = "ALLOW"
    ASK = "ASK"
    DENY = "DENY"


class Status(StrEnum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    CREATED = "CREATED"
    RELEASED = "RELEASED"
    DECLINED = "DECLINED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    DENIED = "DENIED"
    FAILED = "FAILED"


WAITING = frozenset({Status.PENDING, Status.APPROVED})
HOLDING = WAITING | {Status.CREATED}


@dataclass(frozen=True)
class AgentPolicy:
    agent_id: str
    name: str
    monthly_limit_cents: int
    per_resource_limit_cents: int
    ask_above_cents: int
    kinds: frozenset[str]
    max_per_hour: int = 10
    loop_limit: int = 3
    loop_window: timedelta = timedelta(minutes=10)
    lease: timedelta = DEFAULT_LEASE
    valid_until: datetime | None = None


@dataclass(frozen=True)
class Policy:
    monthly_cap_cents: int
    agents: tuple[AgentPolicy, ...]

    def agent(self, agent_id: str) -> AgentPolicy | None:
        return next((a for a in self.agents if a.agent_id == agent_id), None)

    def validate(self) -> list[str]:
        errors: list[str] = []

        def cents(value: object, what: str) -> bool:
            ok = type(value) is int and 0 <= value <= MAX_CENTS
            if not ok:
                errors.append(f"{what} must be a whole number of cents from €0 to {euro(MAX_CENTS)}.")
            return ok

        cents(self.monthly_cap_cents, "The monthly cap")
        seen: set[str] = set()
        for a in self.agents:
            who = a.name.strip() or a.agent_id or "An agent"
            if not a.agent_id or not a.name.strip():
                errors.append("Every agent needs an id and a name.")
            if a.agent_id in seen:
                errors.append(f"Each agent may appear only once: {a.agent_id} appears twice.")
            seen.add(a.agent_id)
            limits = [
                cents(a.monthly_limit_cents, f"{who}'s monthly limit"),
                cents(a.per_resource_limit_cents, f"{who}'s limit for one thing"),
                cents(a.ask_above_cents, f"{who}'s ask-first amount"),
            ]
            if all(limits) and not a.ask_above_cents <= a.per_resource_limit_cents <= a.monthly_limit_cents:
                errors.append(
                    f"For {who}, asking first must start at or below the limit for one thing, and that must be at or "
                    "below the monthly limit."
                )
            if not a.kinds <= KINDS:
                unknown = ", ".join(sorted(a.kinds - KINDS))
                errors.append(f"{who} lists kinds that do not exist: {unknown}.")
            if type(a.max_per_hour) is not int or not 0 <= a.max_per_hour <= 1000:
                errors.append(f"{who} may make from 0 to 1,000 asks an hour.")
            if type(a.loop_limit) is not int or not 2 <= a.loop_limit <= 100:
                errors.append(f"{who}'s loop limit must be from 2 to 100 asks.")
            if not timedelta(minutes=1) <= a.loop_window <= timedelta(days=1):
                errors.append(f"{who}'s loop window must be from a minute to a day.")
            if not timedelta(hours=1) <= a.lease <= timedelta(days=90):
                errors.append(f"What {who} creates must expire after an hour to 90 days.")
            if a.valid_until is not None and a.valid_until.utcoffset() is None:
                errors.append(f"{who}'s end date must include a time zone.")
        return errors


@dataclass(frozen=True)
class Request:
    agent_id: str
    kind: str
    size: str
    region: str
    name: str
    monthly_cents: int
    idempotency_key: str
    currency: str = "EUR"
    reason: str = ""


@dataclass(frozen=True)
class Reason:
    code: str
    message: str


@dataclass(frozen=True)
class Decision:
    outcome: Outcome
    reasons: tuple[Reason, ...]
    hold_cents: int
    request_id: str | None = None
    repeat: bool = False


@dataclass(frozen=True)
class Record:
    request_id: str
    request: Request
    decision: Decision
    status: Status
    created_at: datetime
    expires_at: datetime | None
    lease_until: datetime | None = None
    approved: Request | None = None

    @property
    def terms(self) -> Request:
        return self.approved or self.request


@dataclass(frozen=True)
class State:
    frozen: bool = False
    paused: frozenset[str] = frozenset()
    records: Mapping[str, Record] = field(default_factory=dict)


@dataclass(frozen=True)
class Submit:
    request: Request
    request_id: str


@dataclass(frozen=True)
class Approve:
    request_id: str
    size: str | None = None
    monthly_cents: int | None = None


@dataclass(frozen=True)
class Decline:
    request_id: str


@dataclass(frozen=True)
class Cancel:
    request_id: str


@dataclass(frozen=True)
class Created:
    request_id: str
    kind: str
    size: str
    region: str
    monthly_cents: int


@dataclass(frozen=True)
class Failed:
    request_id: str


@dataclass(frozen=True)
class Released:
    request_id: str


@dataclass(frozen=True)
class Keep:
    request_id: str


@dataclass(frozen=True)
class Freeze:
    pass


@dataclass(frozen=True)
class Unfreeze:
    pass


@dataclass(frozen=True)
class Pause:
    agent_id: str


@dataclass(frozen=True)
class Resume:
    agent_id: str


Event = Submit | Approve | Decline | Cancel | Created | Failed | Released | Keep | Freeze | Unfreeze | Pause | Resume


@dataclass(frozen=True)
class Result:
    state: State
    ok: bool
    reason: Reason | None = None
    decision: Decision | None = None
