import threading


class Feed:
    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._seq = 0

    def publish(self, seq: int) -> None:
        with self._changed:
            self._seq = max(self._seq, seq)
            self._changed.notify_all()

    def latest(self) -> int:
        with self._changed:
            return self._seq

    def wait_past(self, seq: int, timeout: float) -> bool:
        with self._changed:
            return self._changed.wait_for(lambda: self._seq > seq, timeout)
