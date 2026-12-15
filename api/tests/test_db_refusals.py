from collections.abc import Callable

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import DBAPIError

from tests.scratch import Scratch

DB = "refused by the database: "


def other_owners_passkey(s: Scratch) -> bytes:
    other = Scratch(s.c)
    return other.passkey


def frozen_then(work: Callable[[Scratch], object]) -> Callable[[Scratch], object]:
    def attack(s: Scratch) -> object:
        s.freeze()
        return work(s)

    return attack


def paused_then(work: Callable[[Scratch], object]) -> Callable[[Scratch], object]:
    def attack(s: Scratch) -> object:
        s.pause()
        return work(s)

    return attack


def over_the_limit_counting_what_runs(s: Scratch) -> None:
    s.running(1500)
    s.pending(2000, size="S2")
    s.pending(1000)
    s.pending(600)


def over_the_owners_cap(s: Scratch) -> None:
    s.run("UPDATE owners SET monthly_cap_cents = 3000 WHERE id = :o", o=s.owner)
    s.running(2000, agent=s.add_agent())
    s.pending(1001)


def approved_after_the_limit_was_cut(s: Scratch) -> None:
    rid = s.pending(1380)
    s.run("UPDATE agents SET monthly_limit_cents = 1000, per_resource_limit_cents = 1000, ask_above_cents = 1000")
    s.approve(rid)


def approved_late(s: Scratch) -> None:
    rid = s.pending()
    s.run("UPDATE requests SET expires_at = now() - interval '1 second' WHERE id = :r", r=rid)
    s.approval(rid)


def released_while_running(s: Scratch) -> None:
    resource = s.running()
    s.run(
        "UPDATE requests SET status = 'RELEASED' WHERE id = (SELECT request_id FROM resources WHERE id = :r)",
        r=resource,
    )


def running_too_late(s: Scratch) -> None:
    rid = s.request()
    resource = s.resource(rid)
    s.run("UPDATE requests SET expires_at = now() - interval '1 second' WHERE id = :r", r=rid)
    s.start(resource)


def running_while_paused(s: Scratch) -> None:
    resource = s.resource(s.request())
    s.pause()
    s.start(resource)


def two_live_with_one_name(s: Scratch) -> None:
    s.resource(s.request(name="agt-same-name"))
    s.resource(s.request(name="agt-same-name"))


def as_asked_when_a_smaller_one_was_approved(s: Scratch) -> None:
    rid = s.pending(1380, size="S0")
    s.approve(rid, "Basic", 450)
    s.resource(rid, "S0", 1380)


def allowed_then_the_ask_line_lowered(s: Scratch) -> None:
    rid = s.request(900, "server", "B1")
    s.run("UPDATE agents SET ask_above_cents = 500 WHERE id = :a", a=s.agent)
    s.resource(rid)


def expired_then_waiting_again(s: Scratch) -> None:
    rid = s.pending()
    s.run("UPDATE requests SET status = 'EXPIRED' WHERE id = :r", r=rid)
    s.run("UPDATE requests SET status = 'PENDING' WHERE id = :r", r=rid)


def kept_when_not_running(s: Scratch) -> None:
    resource = s.resource(s.request())
    s.run("UPDATE resources SET lease_until = lease_until + interval '1 day' WHERE id = :r", r=resource)


def kept_while_stopped(s: Scratch) -> None:
    resource = s.running()
    s.freeze()
    s.run("UPDATE resources SET lease_until = now() + interval '8 days' WHERE id = :r", r=resource)


def released_then_running_again(s: Scratch) -> None:
    resource = s.running()
    s.release(resource)
    s.start(resource)


def terms_of_another_request(s: Scratch) -> None:
    mine, other = s.pending(), s.pending()
    s.approval(mine, terms=s.terms(other))


ATTACKS: dict[str, tuple[Callable[[Scratch], object], str]] = {
    "ask_while_stopped": (frozen_then(lambda s: s.request()), DB + "every agent is stopped"),
    "ask_while_paused": (paused_then(lambda s: s.request()), DB + "this agent is paused"),
    "ask_as_a_removed_agent": (
        lambda s: (s.run("UPDATE agents SET archived_at = now() WHERE id = :a", a=s.agent), s.request()),
        DB + "this agent has been removed",
    ),
    "a_kind_not_allowed": (lambda s: s.pending(450, kind="gpu"), DB + "gpu is not a kind this agent may ask for"),
    "over_the_limit_for_one_thing": (
        lambda s: s.pending(2001),
        DB + "this is over the agent's limit for any one thing",
    ),
    "over_the_limit_counting_what_runs": (
        over_the_limit_counting_what_runs,
        DB + "this would take the agent over its monthly limit",
    ),
    "over_the_owners_cap": (over_the_owners_cap, DB + "this would take the owner over the monthly cap for all agents"),
    "allowed_above_the_ask_line": (
        lambda s: s.request(1380, size="S0"),
        DB + "above the ask-first amount, only the owner can approve",
    ),
    "starts_half_way": (
        lambda s: s.request(outcome="ALLOW", status="PENDING"),
        DB + "a request starts as allowed, waiting for the owner, or refused",
    ),
    "backdated": (
        lambda s: s.request(created_at="now() - interval '2 minutes'"),
        DB + "a request is dated when it is made",
    ),
    "waits_too_long": (
        lambda s: s.pending(expires_at="now() + interval '1 hour'"),
        DB + "a request waits ten minutes at most",
    ),
    "born_approved": (
        lambda s: s.pending(approved_by_passkey=f"'\\x{s.passkey.hex()}'::bytea"),
        DB + "a request starts with no approval and no failure",
    ),
    "same_key_twice": (
        lambda s: (s.request(idempotency_key="'twice'"), s.request(idempotency_key="'twice'")),
        'unique constraint "requests_agent_id_idempotency_key_key"',
    ),
    "another_owners_agent": (lambda s: s.request(agent=Scratch(s.c).agent), "requests_owner_id_agent_id_fkey"),
    "cheaper_after_the_fact": (
        lambda s: s.run("UPDATE requests SET monthly_cents = 1 WHERE id = :r", r=s.pending()),
        DB + "what was asked for never changes",
    ),
    "renamed_after_the_fact": (
        lambda s: s.run("UPDATE requests SET name = 'agt-other' WHERE id = :r", r=s.request()),
        DB + "what was asked for never changes",
    ),
    "refused_then_approved": (
        lambda s: s.run(
            "UPDATE requests SET status = 'APPROVED' WHERE id = :r", r=s.request(status="DENIED", outcome="DENY")
        ),
        DB + "once denied, a request can never become approved",
    ),
    "expired_then_waiting_again": (expired_then_waiting_again, DB + "once expired, a request can never become pending"),
    "created_from_waiting": (
        lambda s: s.run("UPDATE requests SET status = 'CREATED' WHERE id = :r", r=s.pending()),
        DB + "once pending, a request can never become created",
    ),
    "created_with_nothing_running": (
        lambda s: s.run("UPDATE requests SET status = 'CREATED' WHERE id = :r", r=s.request()),
        DB + "a request is created only when its resource runs",
    ),
    "released_while_running": (released_while_running, DB + "a request is released only when its resource is deleted"),
    "approved_without_a_signature": (
        lambda s: s.run("UPDATE requests SET status = 'APPROVED' WHERE id = :r", r=s.pending()),
        DB + "a request is approved only with the owner's signed approval",
    ),
    "approved_after_the_limit_was_cut": (
        approved_after_the_limit_was_cut,
        DB + "this is over the agent's limit for any one thing",
    ),
    "more_time": (
        lambda s: s.run("UPDATE requests SET expires_at = expires_at + interval '1 hour' WHERE id = :r", r=s.pending()),
        DB + "a request's time can only run out sooner",
    ),
    "a_passkey_slipped_in": (
        lambda s: s.run("UPDATE requests SET approved_by_passkey = :k WHERE id = :r", k=s.passkey, r=s.pending()),
        DB + "the approving passkey is written once",
    ),
    "failed_without_a_reason": (
        lambda s: s.run("UPDATE requests SET status = 'FAILED' WHERE id = :r", r=s.request()),
        'violates check constraint "requests_failure"',
    ),
    "an_approval_without_a_passkey": (
        lambda s: s.approval(s.pending(), credential=b""),
        DB + "only one of the owner's own passkeys can approve",
    ),
    "a_strangers_passkey": (
        lambda s: s.approval(s.pending(), credential=other_owners_passkey(s)),
        DB + "only one of the owner's own passkeys can approve",
    ),
    "tampered_terms": (
        lambda s: (rid := s.pending(), s.approval(rid, signed=s.terms(rid, [("S0", 1)])))[1],
        DB + "the approval does not match the terms that were signed",
    ),
    "a_different_challenge_signed": (
        lambda s: s.approval(s.pending(), signed_challenge=b"x" * 32),
        DB + "the passkey signed a different challenge",
    ),
    "terms_of_another_request": (terms_of_another_request, DB + "the signed terms are not this request's"),
    "a_size_not_signed_for": (
        lambda s: s.approval(s.pending(), "S2", 6900),
        DB + "the owner did not sign for this size at this price",
    ),
    "cheaper_than_signed": (
        lambda s: s.approval(s.pending(), "Basic", 100),
        DB + "the owner did not sign for this size at this price",
    ),
    "approved_while_stopped": (frozen_then(lambda s: s.approval(s.pending())), DB + "every agent is stopped"),
    "approved_late": (approved_late, DB + "this request expired before it was approved"),
    "approving_what_was_allowed": (
        lambda s: s.approval(s.request()),
        DB + "only a request waiting for the owner can be approved",
    ),
    "a_resource_for_a_waiting_request": (
        lambda s: s.resource(s.pending()),
        DB + "a resource is created only for an approved request, in time",
    ),
    "a_resource_for_a_refused_request": (
        lambda s: s.resource(s.request(status="DENIED", outcome="DENY")),
        DB + "a resource is created only for an approved request, in time",
    ),
    "bigger_than_approved": (lambda s: s.resource(s.request(), "S0", 1380), DB + "a resource must be exactly what was"),
    "cheaper_than_approved": (lambda s: s.resource(s.request(), cents=1), DB + "a resource must be exactly what was"),
    "under_another_name": (
        lambda s: s.resource(s.request(), name="'agt-somewhere-else'"),
        DB + "a resource must be exactly what was approved",
    ),
    "as_asked_when_a_smaller_one_was_approved": (
        as_asked_when_a_smaller_one_was_approved,
        DB + "a resource must be exactly what was approved",
    ),
    "created_while_stopped": (
        lambda s: (rid := s.request(), s.freeze(), s.resource(rid))[2],
        DB + "every agent is stopped",
    ),
    "allowed_then_the_ask_line_lowered": (
        allowed_then_the_ask_line_lowered,
        DB + "above the ask-first amount as it is now, and the owner has not approved it",
    ),
    "running_while_paused": (running_while_paused, DB + "this agent is paused"),
    "running_too_late": (running_too_late, DB + "this request expired, or ended, before it was created"),
    "two_live_with_one_name": (two_live_with_one_name, 'unique constraint "resources_live_name"'),
    "born_running": (lambda s: s.resource(s.request(), status="'RUNNING'"), DB + "a resource starts as being created"),
    "released_then_running_again": (
        released_then_running_again,
        DB + "once released, a resource can never become running",
    ),
    "released_before_it_ran": (
        lambda s: s.release(s.resource(s.request())),
        DB + "once creating, a resource can never become released",
    ),
    "repriced_after_the_fact": (
        lambda s: s.run("UPDATE resources SET monthly_cents = 1 WHERE id = :r", r=s.running()),
        DB + "what was created never changes",
    ),
    "kept_when_not_running": (kept_when_not_running, DB + "only a running resource can be kept"),
    "kept_while_stopped": (kept_while_stopped, DB + "every agent is stopped"),
    "a_look_alike_temporary_table": (
        lambda s: s.run("CREATE TEMPORARY TABLE requests (id uuid)"),
        "permission denied to create temporary tables",
    ),
    "switching_a_guard_off": (
        lambda s: s.run("ALTER TABLE requests DISABLE TRIGGER trg_requests_guard"),
        "must be owner of table requests",
    ),
    "rewriting_an_approval": (
        lambda s: s.run("UPDATE approvals SET size = 'S2'"),
        "permission denied for table approvals",
    ),
    "deleting_the_record": (lambda s: s.run("DELETE FROM events"), "permission denied for table events"),
}


@pytest.mark.parametrize("name", sorted(ATTACKS))
def test_refused_with_the_api_checks_off(app_engine: Engine, name: str) -> None:
    attack, words = ATTACKS[name]
    with app_engine.connect() as c, c.begin(), pytest.raises(DBAPIError) as refused:
        attack(Scratch(c))
    assert words in str(refused.value.orig), str(refused.value.orig)


def test_an_old_snapshot_cannot_write(app_engine: Engine) -> None:
    snapshot = app_engine.connect().execution_options(isolation_level="REPEATABLE READ")
    with snapshot as c, c.begin(), pytest.raises(DBAPIError, match="READ COMMITTED only"):
        Scratch(c).request()


@pytest.mark.parametrize("statement", ["UPDATE approvals SET size = 'S2'", "DELETE FROM events"])
def test_append_only_holds_even_for_the_tables_owner(owner_engine: Engine, statement: str) -> None:
    with owner_engine.connect() as c, c.begin():
        s = Scratch(c)
        s.approve(s.pending())
        s.run("INSERT INTO events (owner_id, kind) VALUES (:o, 'test')", o=s.owner)
        with pytest.raises(DBAPIError, match="rows are append-only"):
            s.run(
                statement + " WHERE " + ("request_id IS NOT NULL" if "approvals" in statement else "owner_id = :o"),
                o=s.owner,
            )


def test_the_honest_paths_go_through(app_engine: Engine) -> None:
    with app_engine.connect() as c, c.begin():
        s = Scratch(c)
        allowed = s.request()
        resource = s.resource(allowed)
        assert (s.status(allowed), s.held()) == ("APPROVED", 450)
        s.start(resource)
        assert (s.status(allowed), s.held()) == ("CREATED", 450)
        s.release(resource)
        assert (s.status(allowed), s.held()) == ("RELEASED", 0)
        asked = s.pending(1380)
        s.approve(asked)
        s.start(s.resource(asked))
        assert (s.status(asked), s.held()) == ("CREATED", 1380)
        smaller = s.pending(1380)
        assert s.held() == 1380 + 1380
        s.approve(smaller, "Basic", 450)
        assert s.held() == 1380 + 450
        s.start(s.resource(smaller))
        assert (s.status(smaller), s.held()) == ("CREATED", 1830)


def test_exactly_at_the_limit_goes_through_and_a_cent_over_does_not(app_engine: Engine) -> None:
    with app_engine.connect() as c, c.begin():
        s = Scratch(c)
        s.running(2000)
        s.pending(2000)
        s.pending(1000)
        assert s.held() == 5000
        with pytest.raises(DBAPIError, match="over its monthly limit"):
            s.pending(1)


def test_what_runs_out_of_time_or_is_released_frees_its_room(app_engine: Engine) -> None:
    with app_engine.connect() as c, c.begin():
        s = Scratch(c)
        waiting = s.pending(2000)
        resource = s.running(2000)
        s.pending(1000)
        s.run("UPDATE requests SET expires_at = now() - interval '1 second' WHERE id = :r", r=waiting)
        s.pending(2000)
        s.release(resource)
        s.pending(2000)
        assert s.held() == 5000
