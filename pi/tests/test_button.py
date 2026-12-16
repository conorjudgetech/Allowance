import re
import sys
from pathlib import Path

import pytest

from allowance_pi import button, light
from tests.fakes import (
    KEY_A,
    KEY_ENTER,
    KEY_POWER,
    READY,
    SCAN,
    SYNC,
    Clock,
    FakeApi,
    FakeDevice,
    fake_evdev,
    key,
)

TOKEN = "dev_secret"  # noqa: S105
PRESS, RELEASE, REPEAT = key(KEY_ENTER), key(KEY_ENTER, 0), key(KEY_ENTER, 2)
STOP = ("POST", "/v1/device/stop", f"Bearer {TOKEN}")
BUTTON = "/dev/input/by-id/usb-Big_Red_Button-event-kbd"


@pytest.fixture
def api():
    a = FakeApi().start()
    yield a
    a.stop()


def run(events, api, key=None, clock=None):
    clock = clock or Clock()
    status = light.Status()
    button.watch(events, button.Settings(api.url, TOKEN), status, key, sleep=clock.sleep, now=clock.now)
    return status, clock


def test_a_press_stops_everything_once_with_the_device_key(api):
    status, clock = run([SCAN, PRESS, SYNC, SCAN, RELEASE, SYNC], api)
    assert api.requests == [STOP]
    assert status.mode(clock.now()) == light.STOPPED


def test_any_key_of_a_usb_button_counts(api):
    run([key(KEY_A)], api)
    assert api.requests == [STOP]


def test_the_power_button_counts_only_its_power_key(api):
    run([key(KEY_A), key(KEY_ENTER)], api, key=KEY_POWER)
    assert api.requests == []
    run([key(KEY_POWER)], api, key=KEY_POWER)
    assert api.requests == [STOP]


def test_releases_repeats_and_other_events_do_nothing(api):
    run([RELEASE, REPEAT, SCAN, SYNC], api)
    assert api.requests == []


def test_two_quick_presses_stop_once(api):
    run([PRESS, RELEASE, PRESS, RELEASE, key(KEY_A)], api)
    assert len(api.requests) == 1


def test_a_press_long_after_the_first_stops_again(api):
    clock = Clock()

    def events():
        yield PRESS
        yield RELEASE
        clock.t += button.COOLDOWN + 1
        yield PRESS

    run(events(), api, clock=clock)
    assert api.requests == [STOP, STOP]


def test_no_network_retries_with_backoff_then_succeeds():
    api = FakeApi()
    clock = Clock(on_sleep=lambda n: api.start() if n == 3 else None)
    try:
        status, clock = run([PRESS], api, clock=clock)
    finally:
        api.stop()
    assert clock.sleeps[:3] == [1, 2, 4]
    assert api.requests == [STOP] and status.mode(clock.now()) == light.STOPPED


def test_a_server_error_or_too_many_requests_is_retried():
    api = FakeApi([503, 429, 200]).start()
    try:
        status, clock = run([PRESS], api)
    finally:
        api.stop()
    assert len(api.requests) == 3 and status.mode(clock.now()) == light.STOPPED


def test_a_refusal_is_not_retried_and_the_led_flickers_for_a_while(api):
    api.statuses = [401]
    status, clock = run([PRESS], api)
    assert api.requests == [STOP] and clock.sleeps == []
    assert status.mode(clock.now()) == light.FAILED
    assert status.mode(clock.now() + light.FAILED_FOR) == light.OFFLINE


def test_it_gives_up_after_a_while_when_the_network_stays_down():
    api = FakeApi()
    status, clock = run([PRESS], api)
    assert status.mode(clock.now()) == light.FAILED
    assert clock.t <= button.RETRY_FOR and max(clock.sleeps) <= 30


def test_it_only_ever_asks_to_stop_and_listens(api):
    run([PRESS, RELEASE, key(KEY_A)], api)
    assert {(m, p) for m, p, _ in api.requests} == {("POST", "/v1/device/stop")}
    sources = Path(button.__file__).read_text() + Path(light.__file__).read_text()
    assert set(re.findall(r'"(/v1/[^"]*)"', sources)) == {"/v1/device/stop", "/v1/events"}
    assert re.findall(r'method="(\w+)"', sources) == ["POST"]
    assert "unfreeze" not in sources.lower()


def test_settings_come_from_the_environment():
    env = {"ALLOWANCE_API_URL": "https://api.example.com/", "ALLOWANCE_DEVICE_TOKEN": "t"}
    assert button.Settings.from_env(env) == button.Settings("https://api.example.com", "t", "", True)
    cfg = button.Settings.from_env({**env, "BUTTON_DEVICE": f" {BUTTON} ", "LED_INVERTED": "false"})
    assert (cfg.button_device, cfg.led_inverted) == (BUTTON, False)
    with pytest.raises(SystemExit):
        button.Settings.from_env({})
    with pytest.raises(SystemExit):
        button.Settings.from_env({**env, "ALLOWANCE_API_URL": "http://api.example.com"})


def test_button_device_is_opened_by_its_path_and_any_key_counts():
    usb = FakeDevice(BUTTON, "Big Red Button")
    evdev = fake_evdev(FakeDevice("/dev/input/event0", "pwr_button"), usb)
    assert button.open_button(button.Settings("https://a", "t", BUTTON), evdev) == (usb, None)


def test_without_button_device_the_power_button_is_used():
    other, power = FakeDevice("/dev/input/event0", "gpio_keys"), FakeDevice("/dev/input/event1", "pwr_button")
    assert button.open_button(button.Settings("https://a", "t"), fake_evdev(other, power)) == (
        power,
        KEY_POWER,
    )
    assert other.closed and not power.closed


def test_a_missing_button_says_which_keyboards_are_plugged_in(tmp_path, monkeypatch):
    (tmp_path / "usb-Other_Button-event-kbd").touch()
    (tmp_path / "usb-Other_Button-event-mouse").touch()
    monkeypatch.setattr(button, "BY_ID", tmp_path)
    with pytest.raises(SystemExit, match=r"Cannot open BUTTON_DEVICE=.*usb-Other_Button-event-kbd$"):
        button.open_button(button.Settings("https://a", "t", BUTTON), fake_evdev())


def test_no_button_at_all_is_a_clear_error():
    with pytest.raises(SystemExit, match="pwr_button"):
        button.open_button(
            button.Settings("https://a", "t"), fake_evdev(FakeDevice("/dev/input/event0", "kbd"))
        )


def test_main_watches_the_usb_button_listens_and_gives_the_led_back(tmp_path, monkeypatch):
    api = FakeApi(stream=[READY]).start()
    usb = FakeDevice(
        BUTTON, "Big Red Button", [SCAN, PRESS, SYNC, RELEASE], before=lambda: api.streamed.wait(5)
    )
    led = tmp_path / "ACT"
    led.mkdir()
    (led / "trigger").write_text("none [mmc0] cpu")
    (led / "brightness").write_text("1")
    monkeypatch.setitem(sys.modules, "evdev", fake_evdev(usb))
    monkeypatch.setattr(light, "LED_PATH", str(led))
    monkeypatch.setattr(button.signal, "signal", lambda *a: None)
    monkeypatch.setenv("ALLOWANCE_API_URL", api.url)
    monkeypatch.setenv("ALLOWANCE_DEVICE_TOKEN", TOKEN)
    monkeypatch.setenv("BUTTON_DEVICE", BUTTON)
    try:
        button.main()
    finally:
        api.stop()
    assert usb.grabbed
    assert ("GET", "/v1/events", f"Bearer {TOKEN}") in api.requests and STOP in api.requests
    assert (led / "trigger").read_text() == "mmc0"
