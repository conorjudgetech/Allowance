from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Cents = Annotated[int, Field(ge=0, le=100_000, description="Whole euro cents, from €0 to €1,000.")]
Name = Annotated[str, Field(min_length=1, max_length=40, pattern=r"\S")]
WebAuthnJSON = Annotated[dict[str, Any], Field(description="A WebAuthn object as JSON (base64url for bytes).")]
Kind = Literal["server", "database", "gpu"]
Status = Literal["PENDING", "APPROVED", "CREATED", "RELEASED", "DECLINED", "EXPIRED", "CANCELLED", "DENIED", "FAILED"]
ResourceStatus = Literal["CREATING", "RUNNING", "RELEASED", "FAILED"]
Outcome = Literal["ALLOW", "ASK", "DENY"]
PriceSource = Literal["azure", "approximate"]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Problem(BaseModel):
    code: str = Field(examples=["REFUSED_BY_DATABASE"])
    message: str
    errors: list[str] = Field(default=[], description="All errors, when there is more than one.")


class Reason(BaseModel):
    code: str = Field(examples=["ASK_ABOVE"])
    message: str


class RegisterOptionsIn(In):
    display_name: str = Field(min_length=1, max_length=60, description="Ignored when signed in (adds a passkey).")


class CeremonyOptions(BaseModel):
    public_key: WebAuthnJSON = Field(description="Pass to navigator.credentials.create() or .get().")


class CredentialIn(In):
    credential: WebAuthnJSON


class RegisterIn(CredentialIn):
    assertion: WebAuthnJSON | None = Field(None, description="Needed when signed in: adding a passkey (step-up).")


class StepUpIn(In):
    assertion: WebAuthnJSON | None = Field(None, description="A passkey check for this action.")


class Passkey(BaseModel):
    id: str
    created_at: datetime
    last_used_at: datetime | None


class Me(BaseModel):
    id: UUID
    display_name: str
    created_at: datetime
    passkeys: list[Passkey]


class Owner(BaseModel):
    id: UUID
    display_name: str
    frozen: bool = Field(description="True: every agent is stopped.")
    frozen_at: datetime | None
    monthly_cap_cents: int = Field(description="The most all agents together may run, in cents a month.")
    credit_cents: int = Field(description="The Azure credit a month, in cents.")


class OwnerUpdate(In):
    monthly_cap_cents: Cents | None = None
    credit_cents: Cents | None = None
    assertion: WebAuthnJSON | None = Field(None, description="Needed when the cap goes up (a step-up assertion).")


class FreezeIn(In):
    frozen: bool
    assertion: WebAuthnJSON | None = Field(None, description="Needed to restart (a step-up assertion).")


class Stopped(BaseModel):
    frozen: bool
    frozen_at: datetime | None


class Rules(BaseModel):
    monthly_limit_cents: Cents = Field(description="Everything it runs and waits for together, in cents a month.")
    per_resource_limit_cents: Cents = Field(description="The most for any one thing, in cents a month.")
    ask_above_cents: Cents = Field(description="Above this a month, the owner must approve.")
    kinds: list[Kind] = Field(max_length=3, description="What it may ask for.")
    lease_days: int = Field(7, ge=1, le=90, description="Resources are deleted after this many days, unless kept.")
    max_per_hour: int = Field(10, ge=0, le=1000, description="Requests an hour, whatever the outcome.")


class RulesIn(Rules, In):
    assertion: WebAuthnJSON | None = Field(None, description="Needed when the change loosens anything.")


class Agent(BaseModel):
    id: UUID
    name: str
    paused: bool
    paused_reason: str | None
    rules: Rules
    created_at: datetime


class AgentIn(In):
    name: Name
    rules: Rules
    assertion: WebAuthnJSON | None = Field(None, description="Required: a passkey check.")


class AgentUpdate(In):
    name: Name


class AgentKey(BaseModel):
    token: str = Field(description="The agent's key, shown once; stored only as a hash. The old key stops working.")
    command: str = Field(description="Connects Claude Code to Allowance with this key.")


class Size(BaseModel):
    kind: Kind
    size: str
    label: str
    specs: str
    monthly_cents: int
    per_day_cents: int
    hourly_micro: int = Field(description="Millionths of a euro an hour.")
    price_source: PriceSource = Field(description="approximate: Azure's price list could not be read.")
    price_checked_at: datetime | None


class Request(BaseModel):
    id: UUID
    agent_id: UUID
    agent_name: str
    kind: Kind
    size: str
    size_label: str
    region: str
    name: str
    monthly_cents: int
    reason: str = Field(description="The agent's own words: shown, never trusted.")
    outcome: Outcome
    status: Status
    reasons: list[Reason] = Field(
        description="The rules' answer; then APPROVED_SMALLER when the owner approved a smaller size, and "
        "CREATE_FAILED with Azure's words when it could not be created."
    )
    created_at: datetime
    expires_at: datetime | None
    decided_at: datetime | None
    resource_id: UUID | None


class Cheaper(BaseModel):
    size: str
    size_label: str
    monthly_cents: int
    per_day_cents: int


class Context(BaseModel):
    request: Request
    per_day_cents: int
    cheaper: Cheaper | None = Field(description="The next smaller size of the same kind, if there is one.")
    room_left_cents: int = Field(description="The agent's remaining budget, excluding this request.")
    share_of_room_pct: int = Field(description="This request as a percentage of that budget (100 when none is left).")
    lease_days: int
    expires_on: date = Field(description="The day it would expire if created now (Dublin).")


class Choice(BaseModel):
    size: str
    monthly_cents: int


class Terms(BaseModel):
    request: UUID
    agent: UUID
    kind: Kind
    region: str
    name: str
    size: str
    monthly_cents: int
    choices: list[Choice]


class ApprovalOptions(BaseModel):
    public_key: WebAuthnJSON = Field(description="Pass to navigator.credentials.get().")
    terms: Terms
    expires_at: datetime = Field(description="When the request stops waiting for the owner.")


class ApprovalIn(In):
    assertion: WebAuthnJSON = Field(description="One of the owner's passkeys, over the approval options' challenge.")
    size: str | None = Field(None, max_length=40, description="A smaller size of the same kind, approved instead.")


class Resource(BaseModel):
    id: UUID
    request_id: UUID
    agent_id: UUID
    agent_name: str
    name: str
    kind: Kind
    size: str
    size_label: str
    region: str
    monthly_cents: int
    status: ResourceStatus
    created_at: datetime
    released_at: datetime | None
    lease_until: datetime = Field(description="When it is deleted, unless kept.")
    cost_so_far_cents: int


class AgentSpending(BaseModel):
    agent_id: UUID
    name: str
    spent_cents: int
    running_monthly_cents: int


class DaySpending(BaseModel):
    date: date
    spent_cents: int


class Spending(BaseModel):
    month: str = Field(examples=["2026-12"], description="The month in Dublin.")
    spent_cents: int = Field(description="This month so far: each resource's running time times its hourly price.")
    running_monthly_cents: int = Field(description="What runs now, in cents a month.")
    cap_cents: int
    credit_cents: int
    month_end_forecast_cents: int = Field(description="So far, plus what runs now kept running to the month's end.")
    credit_runs_out_on: date | None = Field(description="The day this month's credit would be used up; null if not.")
    per_agent: list[AgentSpending]
    days: list[DaySpending] = Field(description="Each day of the month so far (Dublin).")


class Summary(BaseModel):
    since: datetime
    created: int
    asked: int = Field(description="Requests that needed approval.")
    refused: int
    released: int
    spent_cents: int


class AskIn(In):
    kind: Kind
    size: str = Field(min_length=1, max_length=40, description="A size from the catalogue, such as B1 or S0.")
    name: str = Field(min_length=1, max_length=40, description="Lowercase letters, digits and hyphens; agt- is added.")
    reason: str = Field("", max_length=500, description="Why, in one sentence, for the owner.")
    idempotency_key: str = Field(min_length=1, max_length=200, description="The same key gets the first answer.")


class PriceIn(In):
    kind: Kind
    size: str = Field(min_length=1, max_length=40)


class PriceCheck(Size):
    outcome: Outcome = Field(description="What would happen if the agent asked now. Nothing is stored.")
    reasons: list[Reason]
    room_left_cents: int


class AgentResource(BaseModel):
    request_id: UUID
    name: str
    kind: Kind
    size: str
    size_label: str
    region: str
    monthly_cents: int
    status: ResourceStatus
    azure_id: str
    lease_until: datetime


class AgentResources(BaseModel):
    resources: list[AgentResource]


class AgentRequest(BaseModel):
    request_id: UUID
    kind: Kind
    size: str
    name: str
    monthly_cents: int
    outcome: Outcome
    status: Status
    reasons: list[Reason]
    repeat: bool = Field(description="True when this repeats an earlier request with the same key.")
    expires_at: datetime | None
    resource: AgentResource | None = Field(description="What was created; a smaller size if the owner chose one.")
    next: str = Field(description="What to do now.")


class VapidKey(BaseModel):
    key: str | None = Field(description="The application server key (base64url); null when push is off.")


class PushKeys(In):
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)


PUSH_SERVICES = (
    r"^https://(([a-z0-9-]+\.)+push\.apple\.com|(fcm|android)\.googleapis\.com"
    r"|updates\.push\.services\.mozilla\.com|([a-z0-9-]+\.)+notify\.windows\.com)/"
)


class PushSubscriptionIn(In):
    endpoint: str = Field(
        min_length=1, max_length=1000, pattern=PUSH_SERVICES, description="At a browser's push service."
    )
    keys: PushKeys


class PushSubscription(BaseModel):
    id: UUID
    endpoint: str
    created_at: datetime


class DeviceIn(In):
    name: Name


class Device(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    last_seen_at: datetime | None


class DeviceToken(BaseModel):
    device: Device
    token: str = Field(description="Shown once. It can stop everything, never restart.")


class Health(BaseModel):
    status: Literal["ok"]


class Ready(BaseModel):
    status: Literal["ok"]
    migration: str


class Version(BaseModel):
    api: str
    allowance_rules: str
    commit: str
    image: str
