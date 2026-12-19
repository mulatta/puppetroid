from collections.abc import Mapping
from dataclasses import dataclass, field

from puppetroid.adapter.conversation.model import FailureReason

type Counts = Mapping[FailureReason, int]
type Finding = dict[str, str]


@dataclass(frozen=True, slots=True)
class Down:
    since_ms: int


@dataclass(frozen=True, slots=True)
class Up:
    since_ms: int
    device_ready: bool = False


@dataclass(frozen=True, slots=True)
class Status:
    owner: Up | Down
    last_event_ms: int | None = None
    parse_failures: Counts = field(default_factory=dict)
    skipped: Counts = field(default_factory=dict)
    dropped: int = 0

    def findings(self, halted: bool, title: str) -> list[Finding]:
        found = []
        if halted:
            found.append(
                {
                    "path": "account",
                    "detail": f"a notification named another {title} account,"
                    " so the adapter stopped storing and sending",
                }
            )
        if self.parse_failures:
            found.append(
                {
                    "path": "parse",
                    "detail": f"{sum(self.parse_failures.values())} notification(s)"
                    " could not be read since the adapter started"
                    f" ({_by_reason(self.parse_failures)})",
                }
            )
        if self.skipped:
            found.append(
                {
                    "path": "entries",
                    "detail": f"{sum(self.skipped.values())} entries of notifications"
                    " were left out since the adapter started, counted each time"
                    f" a notification listed them ({_by_reason(self.skipped)})",
                }
            )
        if self.dropped:
            found.append(
                {
                    "path": "dropped",
                    "detail": f"{self.dropped} notification(s) were lost before the"
                    " adapter read them, since the adapter started",
                }
            )
        return found


class Board:
    def __init__(self, status: Status) -> None:
        self._status = status

    def post(self, status: Status) -> None:
        self._status = status

    def read(self) -> Status:
        return self._status


def _by_reason(counts: Counts) -> str:
    return ", ".join(
        f"{reason.value}: {count}"
        for reason, count in sorted(counts.items(), key=lambda entry: entry[0].value)
    )
