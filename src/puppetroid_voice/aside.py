import atexit
import logging
import queue
import threading
from collections.abc import Callable

MOST = 1000
AT_EXIT_S = 1.0

log = logging.getLogger(__name__)


class Aside:
    def __init__(self, most: int = MOST) -> None:
        self.missed = 0
        self._work: queue.Queue[Callable[[], object]] = queue.Queue(most)
        self._starting = threading.Lock()
        self._thread: threading.Thread | None = None

    def __call__(self, work: Callable[[], object]) -> None:
        if self._thread is None:
            self._start()
        try:
            self._work.put_nowait(work)
        except queue.Full:
            self.missed += 1

    def settle(self, seconds: float) -> bool:
        reached = threading.Event()
        self(reached.set)
        return reached.wait(seconds)

    def _start(self) -> None:
        with self._starting:
            if self._thread is None:
                self._thread = threading.Thread(
                    target=self._run, name="aside", daemon=True
                )
                self._thread.start()
                atexit.register(self.settle, AT_EXIT_S)

    def _run(self) -> None:
        while True:
            work = self._work.get()
            try:
                work()
            except Exception as failure:  # noqa: BLE001
                self.missed += 1
                log.warning("a record was not written: %s", type(failure).__name__)


aside = Aside()
