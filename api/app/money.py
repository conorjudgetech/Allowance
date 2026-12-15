from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from allowance_rules import DUBLIN, per_day
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import decisions
from . import models as m
from .catalogue import Item
from .prices import Price
from .schemas import AgentSpending, Cheaper, Context, DaySpending, Request, Spending, Summary

TICK = timedelta(microseconds=1)
UNIT = 3_600 * 10**6 * 10_000


def cents(raw: int) -> int:
    return (2 * raw + UNIT) // (2 * UNIT)


def raw_cost(r: m.Resource, start: datetime, end: datetime) -> int:
    if r.running_at is None:
        return 0
    a, b = max(start, r.running_at), min(end, r.released_at or end)
    return r.hourly_micro * ((b - a) // TICK) if b > a else 0


def cost_so_far(r: m.Resource, now: datetime) -> int:
    return cents(raw_cost(r, r.running_at or now, now))


def month_of(now: datetime) -> tuple[datetime, datetime]:
    local = now.astimezone(DUBLIN)
    start = datetime(local.year, local.month, 1, tzinfo=DUBLIN)
    end = datetime(local.year + local.month // 12, local.month % 12 + 1, 1, tzinfo=DUBLIN)
    return start.astimezone(UTC), end.astimezone(UTC)


def ran_since(db: Session, owner_id: UUID, start: datetime, now: datetime) -> list[tuple[m.Resource, str]]:
    return [
        (r, name)
        for r, name in db.execute(
            select(m.Resource, m.Agent.name)
            .join(m.Agent, m.Agent.id == m.Resource.agent_id)
            .where(
                m.Resource.owner_id == owner_id,
                m.Resource.running_at < now,
                or_(m.Resource.released_at.is_(None), m.Resource.released_at > start),
            )
        ).tuples()
    ]


def spending(db: Session, owner: m.Owner, now: datetime) -> Spending:
    start, end = month_of(now)
    ran = ran_since(db, owner.id, start, now)
    running = [r for r, _ in ran if r.status == "RUNNING"]
    raw = sum(raw_cost(r, start, now) for r, _ in ran)
    rate = sum(r.hourly_micro for r in running)
    days, day = [], start.astimezone(DUBLIN)
    while day.astimezone(UTC) < now:
        after = (day.replace(tzinfo=None) + timedelta(days=1)).replace(tzinfo=DUBLIN)
        until = min(after.astimezone(UTC), now)
        days.append((day.date(), sum(raw_cost(r, day.astimezone(UTC), until) for r, _ in ran)))
        day = after
    agents = {a.id: a.name for a in decisions.live_agents(db, owner.id)} | {r.agent_id: n for r, n in ran}
    per_agent = [
        AgentSpending(
            agent_id=agent_id,
            name=name,
            spent_cents=cents(sum(raw_cost(r, start, now) for r, _ in ran if r.agent_id == agent_id)),
            running_monthly_cents=sum(r.monthly_cents for r in running if r.agent_id == agent_id),
        )
        for agent_id, name in sorted(agents.items(), key=lambda a: a[1])
    ]
    return Spending(
        month=f"{start.astimezone(DUBLIN):%Y-%m}",
        spent_cents=cents(raw),
        running_monthly_cents=sum(r.monthly_cents for r in running),
        cap_cents=owner.monthly_cap_cents,
        credit_cents=owner.credit_cents,
        month_end_forecast_cents=cents(raw + rate * ((end - now) // TICK)),
        credit_runs_out_on=runs_out_on(owner.credit_cents, days, raw, rate, now, end),
        per_agent=per_agent,
        days=[DaySpending(date=d, spent_cents=cents(x)) for d, x in days],
    )


def runs_out_on(
    credit: int, days: list[tuple[date, int]], raw: int, rate: int, now: datetime, end: datetime
) -> date | None:
    if credit <= 0:
        return None
    total = 0
    for day, x in days:
        total += x
        if total >= credit * UNIT:
            return day
    if rate == 0:
        return None
    out = now + -(-(credit * UNIT - raw) // rate) * TICK
    return out.astimezone(DUBLIN).date() if out < end else None


def summary(db: Session, owner: m.Owner, since: datetime, now: datetime) -> Summary:
    def asks(outcome: str) -> int:
        stmt = select(func.count()).where(
            m.Request.owner_id == owner.id, m.Request.outcome == outcome, m.Request.created_at >= since
        )
        return db.scalar(stmt) or 0

    ran = [r for r, _ in ran_since(db, owner.id, since, now)]
    return Summary(
        since=since,
        created=sum(1 for r in ran if r.running_at is not None and r.running_at >= since),
        asked=asks("ASK"),
        refused=asks("DENY"),
        released=sum(1 for r in ran if r.released_at is not None and r.released_at <= now),
        spent_cents=cents(sum(raw_cost(r, since, now) for r in ran)),
    )


def context(
    db: Session, owner: m.Owner, request: Request, cheaper: tuple[Item, Price] | None, now: datetime
) -> Context:
    waiting = request.status in ("PENDING", "APPROVED")
    left = decisions.room_left(db, owner, request.agent_id, now, leave_out=request.id if waiting else None)
    share = (200 * request.monthly_cents + left) // (2 * left) if left else 100
    lease_days = db.get_one(m.Agent, request.agent_id).lease_days
    return Context(
        request=request,
        per_day_cents=per_day(request.monthly_cents),
        cheaper=Cheaper(
            size=cheaper[0].size,
            size_label=cheaper[0].label,
            monthly_cents=cheaper[1].monthly_cents,
            per_day_cents=per_day(cheaper[1].monthly_cents),
        )
        if cheaper
        else None,
        room_left_cents=left,
        share_of_room_pct=share,
        lease_days=lease_days,
        expires_on=(now + timedelta(days=lease_days)).astimezone(DUBLIN).date(),
    )
