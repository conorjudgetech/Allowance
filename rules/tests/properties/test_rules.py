from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from hypothesis import given
from hypothesis import strategies as st

from allowance_rules import (
    HOLDING,
    WAITING,
    AgentPolicy,
    Approve,
    Cancel,
    Created,
    Decline,
    Failed,
    Freeze,
    Keep,
    Outcome,
    Pause,
    Policy,
    Released,
    Request,
    Resume,
    State,
    Status,
    Submit,
    Unfreeze,
    apply_event,
    decide,
    room,
    similar_asks,
    usage,
)
from tests.helpers import T0

SIZES = {"server": ("B1", "B2", "P1v3"), "database": ("Basic", "S0", "S2"), "gpu": ("NC4as_T4_v3",)}


# See also: https://hypothesis.readthedocs.io/en/latest/reference/strategies.html#hypothesis.strategies.composite
@st.composite
def agents(draw: st.DrawFn, agent_id: str) -> AgentPolicy:
    limit = draw(st.integers(0, 6_000))
    per = draw(st.integers(0, limit))
    return AgentPolicy(
        agent_id=agent_id,
        name=agent_id.title(),
        monthly_limit_cents=limit,
        per_resource_limit_cents=per,
        ask_above_cents=draw(st.integers(0, per)),
        kinds=frozenset(draw(st.sets(st.sampled_from(sorted(SIZES)), max_size=3))),
        max_per_hour=draw(st.integers(0, 12)),
        loop_limit=draw(st.integers(2, 5)),
        loop_window=timedelta(minutes=draw(st.integers(1, 30))),
        lease=timedelta(hours=draw(st.integers(1, 200))),
    )


@st.composite
def policies(draw: st.DrawFn) -> Policy:
    ids = draw(st.lists(st.sampled_from(["a", "b", "c"]), min_size=1, max_size=3, unique=True))
    p = Policy(draw(st.integers(0, 10_000)), tuple(draw(agents(i)) for i in ids))
    assert p.validate() == []
    return p


@dataclass
class Shadow:
    approved: set[str] = field(default_factory=set)
    asks: list[tuple[str, str, str, object]] = field(default_factory=list)
    steps: int = 0


def live(state: State, now: datetime, agent_id: str | None = None) -> tuple[int, int]:
    mine = [r for r in state.records.values() if agent_id in (None, r.request.agent_id)]
    running = sum(r.terms.monthly_cents for r in mine if r.status is Status.CREATED)
    waiting = sum(r.terms.monthly_cents for r in mine if r.status in WAITING and now < r.expires_at)  # type: ignore[operator]
    return running, waiting


def only_expired(before: State, after: State, now: datetime) -> bool:
    if (after.frozen, after.paused, after.records.keys()) != (before.frozen, before.paused, before.records.keys()):
        return False
    for rid, old in before.records.items():
        new = after.records[rid]
        late = old.status in WAITING and old.expires_at is not None and now >= old.expires_at
        if new != (replace(old, status=Status.EXPIRED, expires_at=None) if late else old):
            return False
    return True


def holding(state: State, agent_id: str | None = None) -> int:
    return sum(
        r.terms.monthly_cents
        for r in state.records.values()
        if r.status in HOLDING and agent_id in (None, r.request.agent_id)
    )


@given(st.data(), policies())
def test_every_history_keeps_every_rule(data: st.DataObject, policy: Policy) -> None:
    state, now, shadow = State(), T0, Shadow()
    keys = [f"key{i}" for i in range(6)]
    for step in range(data.draw(st.integers(1, 40), label="steps")):
        now += timedelta(seconds=data.draw(st.sampled_from([0, 5, 60, 400, 3_600, 86_400 * 3]), label="wait"))
        ids = sorted(state.records)
        choice = data.draw(
            st.sampled_from(["ask", "ask", "ask", "approve", "create", "release", "other"]), label="what"
        )
        if choice == "ask" or not ids:
            agent = data.draw(st.sampled_from([*policy.agents, None]), label="agent")
            kind = data.draw(st.sampled_from(sorted(SIZES)), label="kind")
            request = Request(
                agent_id=agent.agent_id if agent else "stranger",
                kind=kind,
                size=data.draw(st.sampled_from(SIZES[kind]), label="size"),
                region="northeurope",
                name="agt-x",
                monthly_cents=data.draw(st.integers(1, 1_500) | st.integers(-10, 7_000), label="price"),
                idempotency_key=data.draw(st.sampled_from(keys), label="key"),
            )
            before = state
            pure = decide(policy, before, request, now)
            assert decide(policy, before, request, now) == pure, "R10: decide is deterministic"
            result = apply_event(policy, state, Submit(request, f"r{step}"), now)
            d = result.decision
            assert d is not None and d == (pure if pure.repeat else d)
            if d.repeat:
                assert result.state is before, "R2: a repeated key changes nothing"
            else:
                assert result.ok
                a = policy.agent(request.agent_id)
                if a is not None:
                    earlier = sum(
                        1
                        for (ag, k, s, t) in shadow.asks
                        if (ag, k, s) == (a.agent_id, request.kind, request.size) and now - a.loop_window < t <= now  # type: ignore[operator]
                    )
                    assert earlier == similar_asks(before, a, request.kind, request.size, now)
                    if earlier + 1 >= a.loop_limit:
                        assert d.outcome is Outcome.DENY and "LOOP" in [r.code for r in d.reasons], "R7: the loop rule"
                    hour = sum(
                        1 for (ag, _, _, t) in shadow.asks if ag == a.agent_id and now - timedelta(hours=1) < t <= now
                    )  # type: ignore[operator]
                    if hour >= a.max_per_hour:
                        assert d.outcome is Outcome.DENY, "R8: the hourly limit"
                    if before.frozen:
                        assert d.outcome is Outcome.DENY, "R5: nothing new while stopped"
                    if a.agent_id in before.paused:
                        assert d.outcome is Outcome.DENY, "R6: a paused agent is refused"
                    shadow.asks.append((a.agent_id, request.kind, request.size, now))
            state = result.state
        else:
            rid = data.draw(st.sampled_from(ids), label="request")
            record = state.records[rid]
            r = record.terms
            event: Approve | Created | Released | Decline | Cancel | Failed | Keep | Freeze | Unfreeze | Pause | Resume
            if choice == "approve":
                smaller = data.draw(st.none() | st.integers(-1, max(r.monthly_cents, 0) + 1), label="smaller")
                event = Approve(rid) if smaller is None else Approve(rid, "smaller", smaller)
            elif choice == "create":
                exact = data.draw(st.booleans(), label="exact")
                event = Created(rid, r.kind, r.size, r.region, r.monthly_cents + (0 if exact else 1))
            elif choice == "release":
                event = Released(rid)
            else:
                event = data.draw(
                    st.sampled_from(
                        [
                            Decline(rid),
                            Cancel(rid),
                            Failed(rid),
                            Keep(rid),
                            Freeze(),
                            Unfreeze(),
                            Pause(r.agent_id),
                            Resume(r.agent_id),
                        ]
                    ),
                    label="event",
                )
            frozen_before = state.frozen
            result = apply_event(policy, state, event, now)
            if result.ok:
                if isinstance(event, Approve):
                    shadow.approved.add(rid)
                if frozen_before and isinstance(event, Approve | Created | Keep):
                    raise AssertionError("R5: nothing is approved, created or kept while stopped")
                if isinstance(event, Created):
                    made = result.state.records[rid]
                    assert (made.terms.kind, made.terms.size, made.terms.region, made.terms.monthly_cents) == (
                        event.kind,
                        event.size,
                        event.region,
                        event.monthly_cents,
                    ), "R4: what is created is what was approved"
                    if made.decision.outcome is Outcome.ASK:
                        assert rid in shadow.approved, "R3: nothing above the ask line is created without a yes"
                if isinstance(event, Released):
                    assert holding(result.state) == holding(state) - r.monthly_cents, "R9: releasing frees room"
            else:
                assert result.reason is not None and only_expired(state, result.state, now), "a refusal changes nothing"
            state = result.state
        for r in state.records.values():
            if r.approved is not None:
                assert r.approved.kind == r.request.kind and 0 < r.approved.monthly_cents < r.request.monthly_cents
            assert (r.expires_at is not None) == (r.status in WAITING), "only a waiting request has a deadline"
            assert (r.lease_until is not None) == (r.status is Status.CREATED), "only what runs has an expiry date"
        everyone = live(state, now)
        assert usage(state, now) == everyone
        for a in policy.agents:
            assert holding(state, a.agent_id) <= max(a.monthly_limit_cents, 0), "R1: an agent's limit"
            mine = live(state, now, a.agent_id)
            assert usage(state, now, a.agent_id) == mine
            own, all_ = a.monthly_limit_cents - sum(mine), policy.monthly_cap_cents - sum(everyone)
            assert room(policy, state, a.agent_id, now) == max(0, min(own, all_))
        assert holding(state) <= policy.monthly_cap_cents, "R1: the owner's cap"
        shadow.steps += 1


@given(policies(), st.integers(1, 5_000))
def test_releasing_everything_gives_all_the_room_back(policy: Policy, price: int) -> None:
    state, now = State(), T0
    made = []
    for i, a in enumerate(policy.agents):
        for kind in sorted(a.kinds):
            r = Request(a.agent_id, kind, SIZES[kind][0], "northeurope", "agt", price, f"k{i}{kind}")
            res = apply_event(policy, state, Submit(r, f"{a.agent_id}-{kind}"), now)
            state = res.state
            if res.decision and res.decision.outcome is not Outcome.DENY:
                state = apply_event(policy, state, Approve(f"{a.agent_id}-{kind}"), now).state
                c = apply_event(
                    policy, state, Created(f"{a.agent_id}-{kind}", kind, SIZES[kind][0], "northeurope", price), now
                )
                if c.ok:
                    state = c.state
                    made.append(f"{a.agent_id}-{kind}")
    for rid in made:
        state = apply_event(policy, state, Released(rid), now + timedelta(days=30)).state
    assert holding(state) == 0
    for a in policy.agents:
        assert room(policy, state, a.agent_id, now + timedelta(days=30)) == max(
            0, min(a.monthly_limit_cents, policy.monthly_cap_cents)
        )
