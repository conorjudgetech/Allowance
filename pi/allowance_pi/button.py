import http.client
import logging
import os
import signal
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import light

log = logging.getLogger("allowance-pi")
EV_KEY, KEY_POWER, DOWN = (
    1,
    116,
    1,
)
COOLDOWN = 5.0
RETRY_FOR = 600.0
STOP_PATH = "/v1/device/stop"
BY_ID = Path("/dev/input/by-id")


@dataclass(frozen=True)
class Settings:
    api_url: str
    token: str
    button_device: str = ""
    led_inverted: bool = True

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        url, token = env.get("ALLOWANCE_API_URL", "").rstrip("/"), env.get("ALLOWANCE_DEVICE_TOKEN", "")
        if not url or not token:
            raise SystemExit("Set ALLOWANCE_API_URL and ALLOWANCE_DEVICE_TOKEN (see .env.example).")
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" and parts.hostname not in ("localhost", "127.0.0.1"):
            raise SystemExit("ALLOWANCE_API_URL must be https: the device key must not travel in the clear.")
        inverted = env.get("LED_INVERTED", "true").strip().lower() not in ("false", "0", "no", "off")
        return cls(url, token, env.get("BUTTON_DEVICE", "").strip(), inverted)


def stop(
    cfg: Settings, sleep: Callable[[float], object] = time.sleep, now: Callable[[], float] = time.monotonic
) -> bool:
    request = urllib.request.Request(  # noqa: S310
        cfg.api_url + STOP_PATH, data=b"", method="POST", headers={"Authorization": f"Bearer {cfg.token}"}
    )
    deadline, delay = now() + RETRY_FOR, 1
    while True:
        try:
            with light.OPENER.open(request, timeout=10):
                return True
        except urllib.error.HTTPError as e:
            log.error("stop refused: HTTP %s", e.code)
            if e.code != 429 and e.code < 500:
                return False
        except (OSError, http.client.HTTPException) as e:
            log.warning("stop failed, will retry: %s", e)
        if now() + delay > deadline:
            return False
        sleep(delay)
        delay = min(delay * 2, 30)


def watch(
    events: Iterable[Any],
    cfg: Settings,
    status: light.Status,
    key: int | None = None,
    sleep: Callable[[float], object] = time.sleep,
    now: Callable[[], float] = time.monotonic,
) -> None:
    ignore_until = 0.0
    for e in events:
        if e.type != EV_KEY or e.value != DOWN or (key is not None and e.code != key) or now() < ignore_until:
            continue
        ok = stop(cfg, sleep, now)
        log.info("stopped" if ok else "NOT stopped")
        status.pressed(ok, now())
        ignore_until = now() + COOLDOWN


# See also: https://python-evdev.readthedocs.io/en/stable/usage.html
def open_button(cfg: Settings, evdev: Any) -> tuple[Any, int | None]:
    if cfg.button_device:
        try:
            return evdev.InputDevice(cfg.button_device), None
        except OSError as e:
            plugged = sorted(str(p) for p in BY_ID.glob("*-event-kbd")) if BY_ID.is_dir() else []
            raise SystemExit(
                f"Cannot open BUTTON_DEVICE={cfg.button_device} ({e.strerror or e}). "
                f"Keyboards plugged in now: {', '.join(plugged) or 'none'}"
            ) from e
    for path in evdev.list_devices():
        device = evdev.InputDevice(path)
        if device.name == "pwr_button":
            return device, KEY_POWER
        device.close()
    raise SystemExit(
        "BUTTON_DEVICE is not set and there is no input device named pwr_button (is this a Raspberry Pi 5?)"
    )


def main() -> None:
    import evdev

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    cfg = Settings.from_env()
    device, key = open_button(cfg, evdev)
    try:
        device.grab()
    except OSError as e:
        log.warning("could not grab %s: %s", device.path, e)
    log.info(
        "watching %s (%s) for %s", device.path, device.name, "any key" if key is None else "the power key"
    )
    status, done = light.Status(), threading.Event()
    threading.Thread(target=light.follow, args=(cfg.api_url, cfg.token, status, done), daemon=True).start()
    led = threading.Thread(
        target=light.drive, args=(light.Led(inverted=cfg.led_inverted), status, done), daemon=True
    )
    led.start()
    try:
        watch(device.read_loop(), cfg, status, key)
    except OSError as e:
        raise SystemExit(f"Lost {device.path}: {e}") from e
    finally:
        done.set()
        led.join(timeout=2)


if __name__ == "__main__":
    main()
