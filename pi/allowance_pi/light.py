import json
import logging
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

log = logging.getLogger("allowance-pi")
EVENTS_PATH = "/v1/events"
LED_PATH = "/sys/class/leds/ACT"
READ_TIMEOUT = 45.0
WAIT_FOR = 600.0
FAILED_FOR = 5.0
RUNNING, WAITING, STOPPED, OFFLINE, FAILED = "running", "waiting", "stopped", "offline", "failed"

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Status:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.connected = False
        self.stopped: bool | None = None
        self.waiting: dict[str, float] = {}
        self.failed_until = 0.0

    def apply(self, kind: str, event: dict[str, Any], now: float) -> None:
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        with self.lock:
            if kind == "ready":
                self.connected = True
                frozen = event.get("frozen", payload.get("frozen"))
                if isinstance(frozen, bool):
                    self.stopped = frozen
                elif self.stopped is None:
                    self.stopped = False
            elif kind == "owner.frozen":
                self.stopped = True
                self.waiting.clear()
            elif kind == "owner.unfrozen":
                self.stopped = False
            elif kind.startswith("request."):
                rid = str(event.get("request_id") or payload.get("request_id") or payload.get("id") or "")
                if (event.get("status") or payload.get("status")) == "PENDING":
                    self.waiting[rid] = now + WAIT_FOR
                else:
                    self.waiting.pop(rid, None)

    def disconnected(self) -> bool:
        with self.lock:
            was, self.connected = self.connected, False
            return was

    def pressed(self, ok: bool, now: float) -> None:
        with self.lock:
            if ok:
                self.stopped, self.failed_until = True, 0.0
                self.waiting.clear()
            else:
                self.failed_until = now + FAILED_FOR

    def mode(self, now: float) -> str:
        with self.lock:
            self.waiting = {rid: until for rid, until in self.waiting.items() if until > now}
            if now < self.failed_until:
                return FAILED
            if self.stopped:
                return STOPPED
            if not self.connected:
                return OFFLINE
            return WAITING if self.waiting else RUNNING


def lit(mode: str, t: float) -> bool:
    if mode == RUNNING:
        return True
    if mode == WAITING:
        return t % 1.0 < 0.5
    if mode == OFFLINE:
        return t % 2.0 < 0.15
    if mode == FAILED:
        return t % 0.2 < 0.1
    return False


# See also: https://www.kernel.org/doc/html/latest/leds/leds-class.html
class Led:
    def __init__(self, path: str | Path | None = None, inverted: bool = True) -> None:
        self.path = Path(path or LED_PATH)
        self.inverted = inverted
        self.trigger: str | None = None
        self.broken = False

    def set(self, on: bool) -> None:
        if self.broken:
            return
        try:
            if self.trigger is None:
                words = (self.path / "trigger").read_text().split()
                self.trigger = next(w[1:-1] for w in words if w.startswith("["))
                (self.path / "trigger").write_text("none")
            (self.path / "brightness").write_text("1" if on != self.inverted else "0")
        except (OSError, StopIteration) as e:
            self.broken = True
            log.warning("LED not available: %s", e)

    def release(self) -> None:
        if self.trigger is not None:
            try:
                (self.path / "trigger").write_text(self.trigger)
            except OSError as e:
                log.warning("LED trigger not restored: %s", e)
            self.trigger = None


def drive(
    led: Led,
    status: Status,
    done: threading.Event,
    tick: float = 0.05,
    now: Callable[[], float] = time.monotonic,
    wait: Callable[[float], object] | None = None,
) -> None:
    wait = wait or done.wait
    shown = None
    try:
        while not done.is_set():
            t = now()
            on = lit(status.mode(t), t)
            if on != shown:
                led.set(on)
                shown = on
            wait(tick)
    finally:
        led.release()


# See also: https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events#event_stream_format
def parse(lines: Iterable[bytes]) -> Iterator[tuple[str, str]]:
    name, data = "message", []
    for raw in lines:
        line = raw.decode("utf-8", "replace").rstrip("\r\n")
        if not line:
            if data:
                yield name, "\n".join(data)
            name, data = "message", []
        elif not line.startswith(":"):
            field, _, value = line.partition(":")
            value = value.removeprefix(" ")
            if field == "event":
                name = value
            elif field == "data":
                data.append(value)


def listen(api_url: str, token: str, status: Status, now: Callable[[], float] = time.monotonic) -> None:
    request = urllib.request.Request(  # noqa: S310
        api_url + EVENTS_PATH, headers={"Authorization": f"Bearer {token}", "Accept": "text/event-stream"}
    )
    with OPENER.open(request, timeout=READ_TIMEOUT) as response:
        log.info("listening to the live stream")
        for name, data in parse(response):
            try:
                event = json.loads(data)
            except ValueError:
                continue
            if isinstance(event, dict):
                kind = name if name != "message" else str(event.get("kind", ""))
                if kind.startswith("owner."):
                    log.info("heard %s", kind)
                status.apply(kind, event, now())


def follow(
    api_url: str,
    token: str,
    status: Status,
    done: threading.Event | None = None,
    sleep: Callable[[float], object] = time.sleep,
    now: Callable[[], float] = time.monotonic,
) -> None:
    delay = 1
    while done is None or not done.is_set():
        try:
            listen(api_url, token, status, now)
        except urllib.error.HTTPError as e:
            hint = " (was the stop button removed in the app?)" if e.code in (401, 403) else ""
            log.error("live stream refused: HTTP %s%s", e.code, hint)
        except Exception as e:
            log.warning("live stream lost: %s", e)
        if status.disconnected():
            delay = 1
        sleep(delay)
        delay = min(delay * 2, 30)
