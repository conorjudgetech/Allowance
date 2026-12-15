from datetime import datetime, timedelta

from allowance_rules import DUBLIN, per_day
from sqlalchemy.orm import Session

from . import decisions
from . import models as m
from .catalogue import Item
from .prices import Price
from .schemas import Cheaper, Context, Request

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
