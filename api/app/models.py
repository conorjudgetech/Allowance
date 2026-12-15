from datetime import datetime
from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    LargeBinary,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

WAITING = ("PENDING", "APPROVED")
LIVE = ("CREATING", "RUNNING")
NOW = text("now()")
UUID_DEFAULT = text("gen_random_uuid()")


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        int: BigInteger,
        str: Text,
        bytes: LargeBinary,
        datetime: DateTime(timezone=True),
        list[str]: ARRAY(Text),
        dict[str, Any]: JSONB,
        list[dict[str, str]]: JSONB,
    }


class Owner(Base):
    __tablename__ = "owners"
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=UUID_DEFAULT)
    display_name: Mapped[str]
    monthly_cap_cents: Mapped[int] = mapped_column(server_default="10000")
    credit_cents: Mapped[int] = mapped_column(server_default="0")
    frozen_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=NOW)

    @property
    def frozen(self) -> bool:
        return self.frozen_at is not None


class Passkey(Base):
    __tablename__ = "passkeys"
    credential_id: Mapped[bytes] = mapped_column(primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("owners.id", ondelete="CASCADE"))
    public_key: Mapped[bytes]
    sign_count: Mapped[int] = mapped_column(server_default="0")
    transports: Mapped[list[str]] = mapped_column(server_default="{}")
    created_at: Mapped[datetime] = mapped_column(server_default=NOW)
    last_used_at: Mapped[datetime | None]


class SessionRow(Base):
    __tablename__ = "sessions"
    id_hash: Mapped[bytes] = mapped_column(primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("owners.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(server_default=NOW)
    expires_at: Mapped[datetime]


class Challenge(Base):
    __tablename__ = "challenges"
    challenge: Mapped[bytes] = mapped_column(primary_key=True)
    purpose: Mapped[str]
    owner_id: Mapped[UUID | None]
    request_id: Mapped[UUID | None]
    nonce: Mapped[bytes | None]
    terms: Mapped[bytes | None]
    display_name: Mapped[str | None]
    expires_at: Mapped[datetime]


class Agent(Base):
    __tablename__ = "agents"
    __table_args__ = (
        UniqueConstraint("owner_id", "id"),
        Index("agents_live_token", "token_hash", unique=True, postgresql_where=text("archived_at IS NULL")),
        Index("agents_live_name", "owner_id", "name", unique=True, postgresql_where=text("archived_at IS NULL")),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=UUID_DEFAULT)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("owners.id"))
    name: Mapped[str]
    token_hash: Mapped[bytes | None]
    monthly_limit_cents: Mapped[int]
    per_resource_limit_cents: Mapped[int]
    ask_above_cents: Mapped[int]
    kinds: Mapped[list[str]] = mapped_column(server_default="{}")
    max_per_hour: Mapped[int] = mapped_column(Integer, server_default="10")
    lease_days: Mapped[int] = mapped_column(Integer, server_default="7")
    paused_at: Mapped[datetime | None]
    paused_reason: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=NOW)
    archived_at: Mapped[datetime | None]


class Request(Base):
    __tablename__ = "requests"
    __table_args__ = (
        ForeignKeyConstraint(["owner_id", "agent_id"], ["agents.owner_id", "agents.id"]),
        UniqueConstraint("agent_id", "idempotency_key"),
        Index("requests_holding", "owner_id", postgresql_where=text("status IN ('PENDING', 'APPROVED', 'CREATED')")),
        Index("requests_owner_created", "owner_id", "created_at"),
        Index("requests_agent_created", "agent_id", "created_at"),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=UUID_DEFAULT)
    owner_id: Mapped[UUID]
    agent_id: Mapped[UUID]
    idempotency_key: Mapped[str]
    kind: Mapped[str]
    size: Mapped[str]
    region: Mapped[str]
    name: Mapped[str]
    monthly_cents: Mapped[int]
    currency: Mapped[str]
    reason: Mapped[str] = mapped_column(server_default="")
    outcome: Mapped[str]
    reasons: Mapped[list[dict[str, str]]] = mapped_column(server_default="[]")
    status: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=NOW)
    expires_at: Mapped[datetime | None]
    decided_at: Mapped[datetime | None]
    approved_by_passkey: Mapped[bytes | None] = mapped_column(ForeignKey("passkeys.credential_id"))
    failure: Mapped[str | None]


class Approval(Base):
    __tablename__ = "approvals"
    request_id: Mapped[UUID] = mapped_column(ForeignKey("requests.id"), primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("owners.id"))
    credential_id: Mapped[bytes] = mapped_column(ForeignKey("passkeys.credential_id"))
    size: Mapped[str]
    monthly_cents: Mapped[int]
    terms: Mapped[bytes]
    nonce: Mapped[bytes]
    challenge: Mapped[bytes]
    authenticator_data: Mapped[bytes]
    client_data_json: Mapped[bytes]
    signature: Mapped[bytes]
    approved_at: Mapped[datetime] = mapped_column(server_default=NOW)


class Resource(Base):
    __tablename__ = "resources"
    __table_args__ = (
        ForeignKeyConstraint(["owner_id", "agent_id"], ["agents.owner_id", "agents.id"]),
        Index("resources_live_name", "name", unique=True, postgresql_where=text("status IN ('CREATING', 'RUNNING')")),
        Index("resources_owner", "owner_id", "created_at"),
        Index("resources_running", "lease_until", postgresql_where=text("status = 'RUNNING'")),
    )
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=UUID_DEFAULT)
    request_id: Mapped[UUID] = mapped_column(ForeignKey("requests.id"), unique=True)
    owner_id: Mapped[UUID]
    agent_id: Mapped[UUID]
    name: Mapped[str]
    kind: Mapped[str]
    size: Mapped[str]
    region: Mapped[str]
    azure_id: Mapped[str]
    monthly_cents: Mapped[int]
    hourly_micro: Mapped[int]
    status: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=NOW)
    running_at: Mapped[datetime | None]
    released_at: Mapped[datetime | None]
    lease_until: Mapped[datetime]
    reminded_at: Mapped[datetime | None]


class PriceRow(Base):
    __tablename__ = "prices"
    region: Mapped[str] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(primary_key=True)
    size: Mapped[str] = mapped_column(primary_key=True)
    monthly_cents: Mapped[int]
    hourly_micro: Mapped[int]
    source: Mapped[str]
    checked_at: Mapped[datetime]


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (Index("events_owner_kind", "owner_id", "kind"),)
    id: Mapped[int] = mapped_column(Identity(always=True), primary_key=True)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("owners.id"))
    kind: Mapped[str]
    request_id: Mapped[UUID | None]
    payload: Mapped[dict[str, Any]] = mapped_column(server_default="{}")
    created_at: Mapped[datetime] = mapped_column(server_default=NOW)


class PushSubscriptionRow(Base):
    __tablename__ = "push_subscriptions"
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=UUID_DEFAULT)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("owners.id", ondelete="CASCADE"))
    endpoint: Mapped[str] = mapped_column(unique=True)
    p256dh: Mapped[str]
    auth: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=NOW)
    last_ok_at: Mapped[datetime | None]


class DeviceRow(Base):
    __tablename__ = "devices"
    id: Mapped[UUID] = mapped_column(primary_key=True, server_default=UUID_DEFAULT)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("owners.id", ondelete="CASCADE"))
    name: Mapped[str]
    token_hash: Mapped[bytes] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=NOW)
    last_seen_at: Mapped[datetime | None]
