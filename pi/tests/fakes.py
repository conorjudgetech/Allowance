import json
import socket
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

EV_SYN, EV_KEY, EV_MSC = 0, 1, 4
KEY_ENTER, KEY_A, KEY_POWER = 28, 30, 116


def key(code: int, value: int = 1) -> SimpleNamespace:
    return SimpleNamespace(type=EV_KEY, code=code, value=value)


SCAN = SimpleNamespace(type=EV_MSC, code=4, value=0x70028)
SYNC = SimpleNamespace(type=EV_SYN, code=0, value=0)


def sse(kind: str, **fields: object) -> str:
    return f"id: 1\nevent: {kind}\ndata: {json.dumps({'kind': kind, **fields})}\n\n"


READY = 'event: ready\ndata: {"kind": "ready"}\n\n'


class FakeApi:
    def __init__(self, statuses=(200,), stream=(READY,), stream_status=200):
        self.statuses, self.stream, self.stream_status = list(statuses), list(stream), stream_status
        self.requests: list[tuple[str, str, str | None]] = []
        self.streamed = threading.Event()
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        self.server: ThreadingHTTPServer | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "FakeApi":
        api = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                api.requests.append((self.command, self.path, self.headers.get("Authorization")))
                status = api.statuses.pop(0) if len(api.statuses) > 1 else api.statuses[0]
                ok = {"frozen": True, "frozen_at": "2026-12-13T10:00:00Z"}
                body = json.dumps(ok if status == 200 else {"code": "X", "message": "no"}).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                api.requests.append((self.command, self.path, self.headers.get("Authorization")))
                if self.path != "/v1/events" or api.stream_status != 200:
                    self.send_error(404 if self.path != "/v1/events" else api.stream_status)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for chunk in api.stream:
                    self.wfile.write(chunk.encode())
                    self.wfile.flush()
                api.streamed.set()

            do_PUT = do_DELETE = do_PATCH = do_POST

            def log_message(self, *args):
                pass

        class Server(ThreadingHTTPServer):
            allow_reuse_address = True
            daemon_threads = True

        self.server = Server(("127.0.0.1", self.port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()


class Clock:
    def __init__(self, on_sleep: Callable[[int], object] | None = None):
        self.t, self.sleeps, self.on_sleep = 0.0, [], on_sleep

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds
        if self.on_sleep:
            self.on_sleep(len(self.sleeps))


class FakeDevice:
    def __init__(self, path: str, name: str, events=(), before: Callable[[], object] | None = None):
        self.path, self.name, self.events, self.before = path, name, list(events), before
        self.grabbed = self.closed = False

    def grab(self) -> None:
        self.grabbed = True

    def close(self) -> None:
        self.closed = True

    def read_loop(self):
        if self.before:
            self.before()
        yield from self.events


def fake_evdev(*devices: FakeDevice) -> SimpleNamespace:
    by_path = {d.path: d for d in devices}

    def input_device(path: str) -> FakeDevice:
        if path not in by_path:
            raise FileNotFoundError(2, "No such file or directory", path)
        return by_path[path]

    return SimpleNamespace(InputDevice=input_device, list_devices=lambda: list(by_path))
