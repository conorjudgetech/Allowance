from datetime import datetime
from typing import Any, ClassVar
from uuid import UUID

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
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
