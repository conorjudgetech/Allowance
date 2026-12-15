import logging
import threading
from collections.abc import Awaitable, Callable

from anyio.abc import TaskGroup

log = logging.getLogger("allowance")


class Tasks:
    def __init__(self) -> None:
        self.group: TaskGroup | None = None
        self.busy = 0
        self.changed = threading.Condition()

    def run_in(self, group: TaskGroup) -> None:
        self.group = group

    def start[*A](self, work: Callable[[*A], Awaitable[None]], *args: *A) -> None:
        assert self.group is not None, "background work needs the app's lifespan to be running"
        with self.changed:
            self.busy += 1
        self.group.start_soon(self._run, work, *args)

    async def _run[*A](self, work: Callable[[*A], Awaitable[None]], *args: *A) -> None:
        try:
            await work(*args)
        except Exception:
            log.exception("background work failed: %s", getattr(work, "__name__", work))
        finally:
            with self.changed:
                self.busy -= 1
                self.changed.notify_all()

    def idle(self, timeout: float = 10.0) -> bool:
        with self.changed:
            return self.changed.wait_for(lambda: self.busy == 0, timeout)
