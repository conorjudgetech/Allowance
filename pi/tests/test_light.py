import threading

from allowance_pi import light
from allowance_pi.light import FAILED, OFFLINE, RUNNING, STOPPED, WAITING
from tests.fakes import READY, Clock, FakeApi, sse

TOKEN = "dev_secret"  # noqa: S105
OWNER = "6b1d0e6e-1111-4c3c-9d3b-000000000001"


def heard(*events, status=None, now=0.0):
    status = status or light.Status()
    for kind, event in events:
        status.apply(kind, event, now)
    return status


def asked(rid, status="PENDING", kind="request.created"):
    return kind, {"kind": kind, "owner_id": OWNER, "request_id": rid, "payload": {"status": status}}


def test_parse_reads_events_and_skips_keep_alives_and_ids():
    raw = (
        b"event: ready\r\ndata: {}\r\n\r\n: still here\n\n"
        b'id: 7\nevent: owner.frozen\ndata: {"a":\ndata: 1}\n\n'
    )
    assert list(light.parse(raw.splitlines(keepends=True))) == [
        ("ready", "{}"),
        ("owner.frozen", '{"a":\n1}'),
    ]


def test_offline_until_the_stream_is_ready_then_running():
    status = light.Status()
    assert status.mode(0) == OFFLINE
    heard(("ready", {"kind": "ready"}), status=status)
    assert status.mode(0) == RUNNING


def test_any_freeze_is_stopped_and_an_unfreeze_is_running_again():
    for by in ("phone", "pi", "api"):
        status = heard(("ready", {}), ("owner.frozen", {"kind": "owner.frozen", "payload": {"by": by}}))
        assert status.mode(0) == STOPPED
        heard(("owner.unfrozen", {"kind": "owner.unfrozen"}), status=status)
        assert status.mode(0) == RUNNING


def test_an_ask_waiting_for_the_owner_blinks_until_it_is_answered():
    status = heard(("ready", {}), asked("r1"), asked("r2"))
    assert status.mode(0) == WAITING
    heard(asked("r1", kind="request.approved", status=None), status=status)
    assert status.mode(0) == WAITING
    heard(asked("r2", status="DECLINED", kind="request.declined"), status=status)
    assert status.mode(0) == RUNNING
    heard(asked("r3", status="CREATED"), status=status)
    assert status.mode(0) == RUNNING


def test_a_waiting_ask_is_forgotten_after_ten_minutes_if_no_event_ends_it():
    status = heard(("ready", {}), asked("r1"))
    assert status.mode(light.WAIT_FOR - 1) == WAITING
    assert status.mode(light.WAIT_FOR) == RUNNING


def test_stopped_outranks_waiting_and_a_lost_stream():
    status = heard(("ready", {}), asked("r1"), ("owner.frozen", {}))
    assert status.mode(0) == STOPPED
    assert status.disconnected() is True
    assert status.mode(0) == STOPPED
    heard(("ready", {}), status=status)
    assert status.mode(0) == STOPPED
    heard(("owner.unfrozen", {}), status=status)
    assert status.mode(0) == RUNNING
    assert status.disconnected() is True and status.disconnected() is False
    assert status.mode(0) == OFFLINE


def test_the_first_event_may_say_how_things_stand():
    assert heard(("ready", {"kind": "ready", "frozen": True})).mode(0) == STOPPED
    assert heard(("owner.frozen", {}), ("ready", {"payload": {"frozen": False}})).mode(0) == RUNNING


def test_a_press_shows_stopped_at_once_or_flickers_if_it_failed():
    status = heard(("ready", {}))
    status.pressed(False, now=10)
    assert status.mode(10) == FAILED and status.mode(10 + light.FAILED_FOR) == RUNNING
    status.pressed(True, now=20)
    assert status.mode(20) == STOPPED


def test_listen_follows_the_live_stream_with_the_device_key():
    api = FakeApi(
        stream=[
            READY,
            ": still here\n\n",
            sse("request.created", request_id="r1", payload={"status": "PENDING"}),
        ]
    )
    api.start()
    status = light.Status()
    try:
        light.listen(api.url, TOKEN, status)
        assert status.mode(0) == WAITING
        api.stream = [READY, sse("owner.frozen", payload={"by": "phone"}), "data: not json\n\n"]
        light.listen(api.url, TOKEN, status)
    finally:
        api.stop()
    assert status.mode(0) == STOPPED
    assert api.requests == [("GET", "/v1/events", f"Bearer {TOKEN}")] * 2


def test_follow_retries_after_1_2_4_seconds_and_at_once_after_a_good_stream():
    api = FakeApi()
    status, done = light.Status(), threading.Event()

    def on_sleep(n):
        if n == 3:
            api.start()
        if n == 5:
            done.set()

    clock = Clock(on_sleep)
    try:
        light.follow(api.url, TOKEN, status, done, sleep=clock.sleep, now=clock.now)
    finally:
        api.stop()
    assert clock.sleeps == [1, 2, 4, 1, 1]
    assert status.mode(clock.now()) == OFFLINE


def test_a_refused_stream_is_logged_and_tried_again(caplog):
    api = FakeApi(stream_status=401).start()
    done = threading.Event()
    clock = Clock(lambda n: done.set() if n == 2 else None)
    try:
        light.follow(api.url, TOKEN, light.Status(), done, sleep=clock.sleep, now=clock.now)
    finally:
        api.stop()
    assert len(api.requests) == 2 and clock.sleeps == [1, 2]
    assert "HTTP 401 (was the stop button removed in the app?)" in caplog.text
