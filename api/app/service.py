import asyncio
import contextlib
import hashlib
import json
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

import anyio
from allowance_rules import STATUS_FOR, TTL, Approve, Decline, Policy, is_tighter
from allowance_rules import Request as Ask
from fastapi import Depends
from fastapi import Request as HttpRequest
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from . import catalogue, decisions, money, passkeys, views
from . import models as m
from .auth import digest, new_token
from .catalogue import Item
from .config import Settings
from .decisions import now_utc
from .errors import Refusal, not_found
from .events import Hub, emit
from .prices import PriceList
from .schemas import (
    AgentIn,
    AgentKey,
    ApprovalIn,
    ApprovalOptions,
    AskIn,
    Choice,
    Context,
    OwnerUpdate,
    PriceCheck,
    PriceIn,
    Reason,
    Rules,
    RulesIn,
    Terms,
)

FLOOD = 10
WAIT = 25.0
NAME = re.compile(r"agt-[a-z0-9-]{1,36}")


@dataclass
class Services:
    settings: Settings
    engine: Engine
    sessions: sessionmaker[Session]
    hub: Hub
    prices: PriceList


def get_services(request: HttpRequest) -> Services:
    services: Services = request.app.state.services
    return services


Svc = Annotated[Services, Depends(get_services)]


async def in_db[T](s: Services, work: Callable[[Session], T]) -> T:

    def job() -> T:
        with s.sessions() as db:
            return work(db)

    return await anyio.to_thread.run_sync(job)


def lock_owner(db: Session, owner_id: UUID) -> m.Owner:
    query = select(m.Owner).where(m.Owner.id == owner_id).with_for_update().execution_options(populate_existing=True)
    return db.scalars(query).one()


def sweep(db: Session, owner_id: UUID, now: datetime) -> None:
    expired = db.scalars(
        update(m.Request)
        .where(m.Request.owner_id == owner_id, m.Request.status.in_(m.WAITING), m.Request.expires_at <= now)
        .values(status="EXPIRED")
        .returning(m.Request.id)
    ).all()
    for rid in expired:
        emit(db, owner_id, "request.expired", rid, status="EXPIRED")


def item_for(kind: str, size: str) -> Item:
    item = catalogue.find(kind, size)
    if item is None:
        raise Refusal(422, "UNKNOWN_SIZE", f"Unknown {kind} size {size}. Sizes: {catalogue.sizes(kind)}.")
    return item


def resource_name(name: str) -> str:
    name = name.strip().lower()
    full = name if name.startswith("agt-") else f"agt-{name}"
    if not NAME.fullmatch(full):
        raise Refusal(
            422, "INVALID_NAME", f"Invalid name {name!r}: use up to 36 lowercase letters, digits and hyphens."
        )
    return full


def owners_request(db: Session, owner_id: UUID, request_id: UUID) -> m.Request:
    r = db.get(m.Request, request_id)
    if r is None or r.owner_id != owner_id:
        raise not_found("request")
    return r


def agents_request(db: Session, agent_id: UUID, request_id: UUID) -> m.Request:
    r = db.get(m.Request, request_id, populate_existing=True)
    if r is None or r.agent_id != agent_id:
        raise not_found("request")
    return r


def owned_agent(db: Session, owner_id: UUID, agent_id: UUID) -> m.Agent:
    agent = db.get(m.Agent, agent_id)
    if agent is None or agent.owner_id != owner_id or agent.archived_at is not None:
        raise not_found("agent")
    return agent


# See also: https://docs.stripe.com/api/idempotent_requests
def earlier(db: Session, agent_id: UUID, key: str) -> m.Request | None:
    return db.scalars(select(m.Request).where(m.Request.agent_id == agent_id, m.Request.idempotency_key == key)).first()


async def ask(s: Services, agent_id: UUID, body: AskIn) -> tuple[m.Request, bool]:
    first = await in_db(s, lambda db: earlier(db, agent_id, body.idempotency_key))
    if first is not None:
        return first, True
    item, name = item_for(body.kind, body.size), resource_name(body.name)
    price = await s.prices.price(item)

    def write(db: Session) -> tuple[m.Request, bool]:
        now = now_utc()
        agent = db.get_one(m.Agent, agent_id)
        hour = select(func.count()).where(
            m.Request.agent_id == agent.id, m.Request.created_at > now - timedelta(hours=1)
        )
        if (db.scalar(hour) or 0) >= agent.max_per_hour + FLOOD:
            raise Refusal(429, "RATE_LIMIT", "Too many requests this hour.")
        owner = lock_owner(db, agent.owner_id)
        if (first := earlier(db, agent.id, body.idempotency_key)) is not None:
            return first, True
        sweep(db, owner.id, now)
        request = Ask(
            str(agent.id),
            item.kind,
            item.size,
            s.settings.agent_region,
            name,
            price.monthly_cents,
            body.idempotency_key,
            reason=body.reason,
        )
        decision, _ = decisions.answer(db, owner, request, now)
        status = STATUS_FOR[decision.outcome].value
        row = m.Request(
            owner_id=owner.id,
            agent_id=agent.id,
            idempotency_key=body.idempotency_key,
            kind=item.kind,
            size=item.size,
            region=request.region,
            name=name,
            monthly_cents=price.monthly_cents,
            currency="EUR",
            reason=body.reason,
            outcome=decision.outcome.value,
            reasons=decisions.reasons(decision),
            status=status,
            created_at=now,
            expires_at=None if status == "DENIED" else now + TTL,
            decided_at=None if status == "PENDING" else now,
        )
        db.add(row)
        db.flush()
        emit(
            db,
            owner.id,
            "request.created",
            row.id,
            agent_id=agent.id,
            outcome=row.outcome,
            status=status,
            kind=row.kind,
            size=row.size,
            monthly_cents=row.monthly_cents,
        )
        db.commit()
        return row, False

    row, repeat = await in_db(s, write)
    return row, repeat


async def price_check(s: Services, agent_id: UUID, body: PriceIn) -> PriceCheck:
    item = item_for(body.kind, body.size)
    price = await s.prices.price(item)

    def look(db: Session) -> PriceCheck:
        now = now_utc()
        agent = db.get_one(m.Agent, agent_id)
        owner = db.get_one(m.Owner, agent.owner_id)
        key = f"price-check-{secrets.token_hex(8)}"
        asked = Ask(str(agent.id), item.kind, item.size, s.settings.agent_region, "agt-price", price.monthly_cents, key)
        decision, _ = decisions.answer(db, owner, asked, now)
        return PriceCheck(
            **views.size(item, price).model_dump(),
            outcome=decision.outcome.value,
            reasons=[Reason(code=r.code, message=r.message) for r in decision.reasons],
            room_left_cents=decisions.room_left(db, owner, agent.id, now),
        )

    return await in_db(s, look)


async def wait(s: Services, agent: m.Agent, request_id: UUID, seconds: float) -> m.Request:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + seconds
    with s.hub.subscribe(agent.owner_id) as events:
        while True:
            r = await in_db(s, lambda db: agents_request(db, agent.id, request_id))
            left = deadline - loop.time()
            if decisions.status_of(r, now_utc()) not in m.WAITING or left <= 0:
                return r
            until_expiry = (r.expires_at - now_utc()).total_seconds() if r.expires_at else left
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(events.get(), max(0.05, min(left, until_expiry + 0.05)))


async def context(s: Services, owner_id: UUID, request_id: UUID) -> Context:
    request = await in_db(s, lambda db: views.one_request(db, owner_id, request_id))
    smaller = catalogue.smaller(item_for(request.kind, request.size))
    cheaper = (smaller[0], await s.prices.price(smaller[0])) if smaller else None
    return await in_db(s, lambda db: money.context(db, db.get_one(m.Owner, owner_id), request, cheaper, now_utc()))


async def approval_options(s: Services, owner_id: UUID, request_id: UUID) -> ApprovalOptions:
    r = await in_db(s, lambda db: owners_request(db, owner_id, request_id))
    smaller = catalogue.smaller(item_for(r.kind, r.size))
    prices = await s.prices.prices(smaller)

    def issue(db: Session) -> ApprovalOptions:
        owner, r = db.get_one(m.Owner, owner_id), owners_request(db, owner_id, request_id)
        choices = [Choice(size=r.size, monthly_cents=r.monthly_cents)]
        choices += [Choice(size=i.size, monthly_cents=prices[i].monthly_cents) for i in smaller]
        cheapest = choices[-1]
        decisions.check(db, owner, approving(r, cheapest), now_utc())
        terms = Terms(
            request=r.id,
            agent=r.agent_id,
            kind=r.kind,
            region=r.region,
            name=r.name,
            size=r.size,
            monthly_cents=r.monthly_cents,
            choices=choices,
        )
        signed, nonce = canonical(terms), secrets.token_bytes(16)
        challenge = passkeys.issue(
            db,
            "approve",
            hashlib.sha256(signed + nonce).digest(),
            owner_id=owner.id,
            request_id=r.id,
            nonce=nonce,
            terms=signed,
        )
        public_key = passkeys.request_options(db, s.settings, challenge, owner.id)
        return ApprovalOptions(public_key=public_key, terms=terms, expires_at=r.expires_at or now_utc())

    return await in_db(s, issue)


def approving(r: m.Request, choice: Choice) -> Approve:
    smaller = choice.size != r.size
    return Approve(str(r.id), choice.size, choice.monthly_cents) if smaller else Approve(str(r.id))


def canonical(terms: Terms) -> bytes:
    return json.dumps(terms.model_dump(mode="json"), sort_keys=True, separators=(",", ":")).encode()


async def approve(s: Services, owner_id: UUID, request_id: UUID, body: ApprovalIn) -> m.Request:

    def write(db: Session) -> m.Request:
        now = now_utc()
        challenge = passkeys.challenge_in(body.assertion)
        owner = lock_owner(db, owner_id)
        r = owners_request(db, owner.id, request_id)
        issued = passkeys.consume(db, challenge, "approve")
        if issued.request_id != r.id or issued.owner_id != owner.id or not issued.terms or not issued.nonce:
            raise passkeys.refused("This challenge is for a different request.", 403)
        key = passkeys.verify_assertion(db, s.settings, body.assertion, challenge)
        if key.owner_id != owner.id:
            raise passkeys.refused("This passkey belongs to another account.", 403)
        terms = Terms.model_validate_json(issued.terms)
        choice = next((c for c in terms.choices if c.size == (body.size or r.size)), None)
        if choice is None:
            sizes = ", ".join(c.size for c in terms.choices)
            raise Refusal(422, "NOT_SMALLER", f"{body.size} cannot be approved here. Sizes: {sizes}.")
        sweep(db, owner.id, now)
        decisions.check(db, owner, approving(r, choice), now)
        response = body.assertion["response"]
        db.add(
            m.Approval(
                request_id=r.id,
                owner_id=owner.id,
                credential_id=key.credential_id,
                size=choice.size,
                monthly_cents=choice.monthly_cents,
                terms=issued.terms,
                nonce=issued.nonce,
                challenge=challenge,
                authenticator_data=passkeys.unb64(response["authenticatorData"]),
                client_data_json=passkeys.unb64(response["clientDataJSON"]),
                signature=passkeys.unb64(response["signature"]),
            )
        )
        db.flush()
        r.status, r.decided_at, r.expires_at, r.approved_by_passkey = "APPROVED", now, now + TTL, key.credential_id
        emit(
            db,
            owner.id,
            "request.approved",
            r.id,
            status="APPROVED",
            kind=r.kind,
            size=choice.size,
            monthly_cents=choice.monthly_cents,
            asked_size=r.size,
        )
        db.commit()
        return r

    r = await in_db(s, write)
    return r


def decline(db: Session, owner_id: UUID, request_id: UUID) -> m.Request:
    now = now_utc()
    owner = lock_owner(db, owner_id)
    r = owners_request(db, owner.id, request_id)
    sweep(db, owner.id, now)
    decisions.check(db, owner, Decline(str(r.id)), now)
    r.status, r.decided_at = "DECLINED", now
    emit(db, owner.id, "request.declined", r.id, status="DECLINED", kind=r.kind, size=r.size)
    db.commit()
    return r


def update_owner(db: Session, settings: Settings, owner: m.Owner, body: OwnerUpdate) -> m.Owner:
    owner = lock_owner(db, owner.id)
    if body.monthly_cap_cents is not None:
        new = decisions.policy_for(db, owner, cap=body.monthly_cap_cents)
        if not is_tighter(decisions.policy_for(db, owner), new):
            passkeys.step_up(db, settings, owner, body.assertion, "Raising the cap")
        owner.monthly_cap_cents = body.monthly_cap_cents
    if body.credit_cents is not None:
        owner.credit_cents = body.credit_cents
    emit(db, owner.id, "owner.updated", monthly_cap_cents=owner.monthly_cap_cents, credit_cents=owner.credit_cents)
    db.commit()
    return owner


def checked_rules(db: Session, owner: m.Owner, agent_id: UUID, name: str, rules: Rules) -> Policy:
    policy = decisions.policy_for(db, owner, change=decisions.agent_policy(agent_id, name, rules))
    if errors := decisions.mistakes(policy):
        raise Refusal(422, "INVALID_RULES", "Invalid rules.", errors)
    return policy


def name_free(db: Session, owner_id: UUID, name: str) -> None:
    taken = select(m.Agent.id).where(m.Agent.owner_id == owner_id, m.Agent.name == name, m.Agent.archived_at.is_(None))
    if db.scalar(taken) is not None:
        raise Refusal(409, "NAME_TAKEN", f"An agent called {name} already exists.")


def add_agent(db: Session, settings: Settings, owner: m.Owner, body: AgentIn) -> m.Agent:
    agent_id = uuid4()
    name_free(db, owner.id, body.name)
    checked_rules(db, owner, agent_id, body.name, body.rules)
    passkeys.step_up(db, settings, owner, body.assertion, "Adding an agent")
    agent = m.Agent(id=agent_id, owner_id=owner.id, name=body.name, **rules_columns(body.rules))
    db.add(agent)
    emit(db, owner.id, "agent.created", agent_id=agent.id, name=agent.name)
    db.commit()
    return agent


def rules_columns(rules: Rules) -> dict[str, object]:
    return rules.model_dump(include=set(Rules.model_fields))


def put_rules(db: Session, settings: Settings, owner: m.Owner, agent_id: UUID, body: RulesIn) -> m.Agent:
    agent = owned_agent(db, owner.id, agent_id)
    rules = Rules.model_validate(body.model_dump(include=set(Rules.model_fields)))
    new = checked_rules(db, owner, agent.id, agent.name, rules)
    if not is_tighter(decisions.policy_for(db, owner), new):
        passkeys.step_up(db, settings, owner, body.assertion, f"Loosening {agent.name}'s rules")
    for column, value in rules_columns(rules).items():
        setattr(agent, column, value)
    emit(db, owner.id, "rules.changed", agent_id=agent.id)
    db.commit()
    return agent


def new_key(db: Session, settings: Settings, owner_id: UUID, agent_id: UUID) -> AgentKey:
    agent, token = owned_agent(db, owner_id, agent_id), new_token("alw_")
    agent.token_hash = digest(token)
    emit(db, owner_id, "agent.token_rotated", agent_id=agent.id)
    db.commit()
    url = f"{settings.public_api_url}/mcp"
    command = f'claude mcp add --transport http allowance {url} --header "Authorization: Bearer {token}"'
    return AgentKey(token=token, command=command)
