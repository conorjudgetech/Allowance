import asyncio
import contextlib
import hashlib
import json
import logging
import math
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

import anyio
from allowance_rules import (
    STATUS_FOR,
    TTL,
    Approve,
    Created,
    Decline,
    Keep,
    Policy,
    Released,
    Resume,
    State,
    euro,
    is_tighter,
    similar_asks,
)
from allowance_rules import Request as Ask
from allowance_rules.engine import count
from fastapi import Depends
from fastapi import Request as HttpRequest
from sqlalchemy import Engine, exists, func, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from . import catalogue, decisions, money, passkeys, views
from . import models as m
from .auth import digest, new_token
from .catalogue import WORD, Item
from .config import Settings
from .decisions import now_utc
from .errors import Refusal, not_found, refused_by_database
from .events import Hub, emit
from .prices import PriceList
from .provision import Provisioner, ProvisionError, Spec
from .push import Push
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
from .tasks import Tasks

log = logging.getLogger("allowance")
FLOOD = 10
WAIT = 25.0
NAME = re.compile(r"agt-[a-z0-9-]{1,36}")
Why = Literal["released", "expired", "stopped"]


@dataclass
class Services:
    settings: Settings
    engine: Engine
    sessions: sessionmaker[Session]
    hub: Hub
    prices: PriceList
    provisioner: Provisioner
    push: Push
    tasks: Tasks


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


def approved(db: Session, request_id: UUID) -> tuple[str, int]:
    approval, r = db.get(m.Approval, request_id), db.get_one(m.Request, request_id)
    return (approval.size, approval.monthly_cents) if approval else (r.size, r.monthly_cents)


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
        decision, state = decisions.answer(db, owner, request, now)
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
        if agent.paused_at is None and any(r.code == "LOOP" for r in decision.reasons):
            words = stuck(state, agent, item, now)
            agent.paused_at, agent.paused_reason = now, words
            emit(db, owner.id, "agent.paused", agent_id=agent.id, reason=words)
        db.commit()
        return row, False

    row, repeat = await in_db(s, write)
    if not repeat:
        if row.status == "APPROVED":
            s.tasks.start(create, s, row.id)
        elif row.status == "PENDING":
            s.tasks.start(ask_owner, s, row.id)
        if any(r["code"] == "LOOP" for r in row.reasons) and not any(r["code"] == "AGENT_PAUSED" for r in row.reasons):
            s.tasks.start(say_stuck, s, row.agent_id)
    return row, repeat


def stuck(state: State, agent: m.Agent, item: Item, now: datetime) -> str:
    policy = decisions.agent_policy(agent.id, agent.name, agent)
    times = [
        r.created_at
        for r in state.records.values()
        if r.request.agent_id == policy.agent_id
        and (r.request.kind, r.request.size) == (item.kind, item.size)
        and now - policy.loop_window < r.created_at
    ]
    n = similar_asks(state, policy, item.kind, item.size, now) + 1
    minutes = max(1, math.ceil((now - min(times, default=now)).total_seconds() / 60))
    what = f"the same {WORD[item.kind]} {n} times in {count(minutes, 'minute')}"
    return f"{agent.name} asked for {what}. It looks stuck, so it's paused."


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


async def ask_owner(s: Services, request_id: UUID) -> None:

    def send() -> None:
        with s.sessions() as db:
            r = db.get_one(m.Request, request_id)
            agent = db.get_one(m.Agent, r.agent_id)
        message = {
            "title": f"Approve a {WORD[r.kind]} for {agent.name}?",
            "body": f"{r.size}, {euro(r.monthly_cents)} a month. {r.reason}".strip()[:200],
            "url": f"/approve/{r.id}",
            "request_id": str(r.id),
        }
        s.push.send(r.owner_id, message, urgent=True, ttl=int(TTL.total_seconds()))

    await anyio.to_thread.run_sync(send)


async def say_stuck(s: Services, agent_id: UUID) -> None:
    def send() -> None:
        with s.sessions() as db:
            agent = db.get_one(m.Agent, agent_id)
        if agent.paused_reason:
            message = {"title": f"{agent.name} is paused", "body": agent.paused_reason, "url": "/agents"}
            s.push.send(agent.owner_id, message, urgent=True)

    await anyio.to_thread.run_sync(send)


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
    s.tasks.start(create, s, r.id)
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


async def create(s: Services, request_id: UUID) -> None:
    kind, size = await in_db(s, lambda db: (db.get_one(m.Request, request_id).kind, approved(db, request_id)[0]))
    price = await s.prices.price(item_for(kind, size))
    try:
        spec = await in_db(s, lambda db: begin(db, s.provisioner, request_id, price.hourly_micro))
    except Refusal as no:
        why = no.message
        await in_db(s, lambda db: failed(db, request_id, why))
        return
    try:
        await s.provisioner.create(spec)
        await in_db(s, lambda db: running(db, request_id))
    except (ProvisionError, Refusal) as e:
        await undo(s, spec, getattr(e, "message", str(e)))


def begin(db: Session, provisioner: Provisioner, request_id: UUID, hourly_micro: int) -> Spec:
    now = now_utc()
    r = db.get_one(m.Request, request_id)
    owner = lock_owner(db, r.owner_id)
    sweep(db, owner.id, now)
    db.refresh(r)
    size, cents = approved(db, r.id)
    decisions.check(db, owner, Created(str(r.id), r.kind, size, r.region, cents), now)
    live = select(m.Resource.id).where(m.Resource.name == r.name, m.Resource.status.in_(m.LIVE))
    if db.scalar(select(exists(live))):
        raise Refusal(409, "NAME_TAKEN", f"{r.name} is already in use.")
    spec = Spec(r.kind, size, r.name, r.region, r.id)
    resource = m.Resource(
        request_id=r.id,
        owner_id=r.owner_id,
        agent_id=r.agent_id,
        name=r.name,
        kind=r.kind,
        size=size,
        region=r.region,
        azure_id=provisioner.azure_id(spec),
        monthly_cents=cents,
        hourly_micro=hourly_micro,
        status="CREATING",
        created_at=now,
        lease_until=now + timedelta(days=db.get_one(m.Agent, r.agent_id).lease_days),
    )
    db.add(resource)
    flush(db)
    emit(db, owner.id, "resource.created", r.id, resource_id=resource.id, name=r.name, kind=r.kind, size=size)
    db.commit()
    return spec


def running(db: Session, request_id: UUID) -> None:
    now = now_utc()
    resource = db.scalars(select(m.Resource).where(m.Resource.request_id == request_id)).one()
    owner = lock_owner(db, resource.owner_id)
    sweep(db, owner.id, now)
    created = Created(str(request_id), resource.kind, resource.size, resource.region, resource.monthly_cents)
    decisions.check(db, owner, created, now)
    lease = timedelta(days=db.get_one(m.Agent, resource.agent_id).lease_days)
    resource.status, resource.running_at, resource.lease_until = "RUNNING", now, now + lease
    flush(db)
    emit(db, owner.id, "resource.running", request_id, resource_id=resource.id, name=resource.name, status="RUNNING")
    db.commit()


def flush(db: Session) -> None:
    try:
        db.flush()
    except DBAPIError as e:
        words = refused_by_database(e)
        if words is None:
            raise
        raise Refusal(409, "REFUSED_BY_DATABASE", words) from e


async def undo(s: Services, spec: Spec, why: str) -> None:
    try:
        await s.provisioner.delete(s.provisioner.azure_id(spec))
    except ProvisionError as e:
        log.warning("%s was not deleted after it failed: %s", spec.name, e)
        return
    await in_db(s, lambda db: failed(db, spec.request_id, why))


def failed(db: Session, request_id: UUID, why: str) -> None:
    r = db.get_one(m.Request, request_id)
    owner = lock_owner(db, r.owner_id)
    db.refresh(r)
    resource = db.scalars(select(m.Resource).where(m.Resource.request_id == r.id)).one_or_none()
    if resource is not None and resource.status == "CREATING":
        resource.status = "FAILED"
        emit(db, owner.id, "resource.failed", r.id, resource_id=resource.id, name=resource.name, why=why)
    if r.status == "APPROVED":
        r.status, r.failure = "FAILED", why[:500]
        emit(db, owner.id, "request.failed", r.id, status="FAILED", kind=r.kind, size=r.size, why=why)
    db.commit()


def owners_resource(db: Session, owner_id: UUID, resource_id: UUID) -> m.Resource:
    resource = db.get(m.Resource, resource_id)
    if resource is None or resource.owner_id != owner_id:
        raise not_found("resource")
    return resource


def agents_resource(db: Session, agent_id: UUID, name: str) -> m.Resource:
    stmt = select(m.Resource).where(
        m.Resource.agent_id == agent_id, m.Resource.name == resource_name(name), m.Resource.status.in_(m.LIVE)
    )
    resource = db.scalars(stmt).one_or_none()
    if resource is None:
        raise not_found("resource")
    return resource


async def release(s: Services, resource_id: UUID, why: Why) -> m.Resource:

    def releasable(db: Session) -> str:
        resource = db.get_one(m.Resource, resource_id)
        owner = db.get_one(m.Owner, resource.owner_id)
        decisions.check(db, owner, Released(str(resource.request_id)), now_utc())
        return resource.azure_id

    azure_id = await in_db(s, releasable)
    try:
        await s.provisioner.delete(azure_id)
    except ProvisionError as e:
        raise Refusal(502, "AZURE", str(e)) from e

    def write(db: Session) -> m.Resource:
        resource = db.get_one(m.Resource, resource_id)
        lock_owner(db, resource.owner_id)
        db.refresh(resource)
        if resource.status == "RUNNING":
            resource.status, resource.released_at = "RELEASED", now_utc()
            kind = "resource.expired" if why == "expired" else "resource.released"
            emit(
                db,
                resource.owner_id,
                kind,
                resource.request_id,
                resource_id=resource.id,
                name=resource.name,
                why=why,
                status="RELEASED",
            )
            db.commit()
        return resource

    return await in_db(s, write)


def keep(db: Session, owner_id: UUID, resource_id: UUID) -> m.Resource:
    now = now_utc()
    owner = lock_owner(db, owner_id)
    resource = owners_resource(db, owner.id, resource_id)
    decisions.check(db, owner, Keep(str(resource.request_id)), now)
    resource.lease_until = now + timedelta(days=db.get_one(m.Agent, resource.agent_id).lease_days)
    resource.reminded_at = None
    emit(db, owner.id, "resource.kept", resource.request_id, resource_id=resource.id, lease_until=resource.lease_until)
    flush(db)
    db.commit()
    return resource


async def stop(s: Services, owner_id: UUID, by: Literal["phone", "button"]) -> m.Owner:

    def write(db: Session) -> m.Owner:
        owner = lock_owner(db, owner_id)
        if owner.frozen_at is None:
            owner.frozen_at = now_utc()
            emit(db, owner.id, "owner.frozen", by=by)
            db.commit()
        return owner

    owner = await in_db(s, write)
    s.tasks.start(delete_everything, s, owner_id)
    return owner


# See also: https://anyio.readthedocs.io/en/stable/tasks.html#creating-and-managing-tasks
async def delete_everything(s: Services, owner_id: UUID) -> None:
    stmt = select(m.Resource.id).where(m.Resource.owner_id == owner_id, m.Resource.status == "RUNNING")
    ids = await in_db(s, lambda db: list(db.scalars(stmt)))
    async with anyio.create_task_group() as group:
        for rid in ids:
            group.start_soon(let_go, s, rid, "stopped")


async def let_go(s: Services, resource_id: UUID, why: Why) -> None:
    try:
        await release(s, resource_id, why)
    except Refusal as e:
        log.warning("resource %s was not deleted (%s): %s", resource_id, why, e.message)


def restart(db: Session, settings: Settings, owner_id: UUID, assertion: dict[str, Any] | None) -> m.Owner:
    owner = lock_owner(db, owner_id)
    if owner.frozen_at is not None:
        passkeys.step_up(db, settings, owner, assertion, "Restarting agents")
        owner.frozen_at = None
        emit(db, owner.id, "owner.unfrozen")
        db.commit()
    return owner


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


def resume(
    db: Session, settings: Settings, owner: m.Owner, agent_id: UUID, assertion: dict[str, Any] | None
) -> m.Agent:
    agent = owned_agent(db, owner.id, agent_id)
    passkeys.step_up(db, settings, owner, assertion, f"Resuming {agent.name}")
    decisions.check(db, owner, Resume(str(agent.id)), now_utc())
    agent.paused_at = agent.paused_reason = None
    emit(db, owner.id, "agent.resumed", agent_id=agent.id)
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


def remove_agent(db: Session, owner_id: UUID, agent_id: UUID) -> None:
    agent, now = owned_agent(db, owner_id, agent_id), now_utc()
    lock_owner(db, owner_id)
    agent.archived_at = now
    waiting = (m.Request.agent_id == agent.id, m.Request.status.in_(m.WAITING))
    cancelled = db.scalars(update(m.Request).where(*waiting).values(status="CANCELLED").returning(m.Request.id))
    for rid in cancelled.all():
        emit(db, owner_id, "request.cancelled", rid, status="CANCELLED")
    emit(db, owner_id, "agent.deleted", agent_id=agent.id)
    db.commit()
