import contextlib
import errno
import hashlib
import hmac
import itertools
import json
import os
import queue
import re
import secrets
import shlex
import shutil
import socket
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace
from enum import Enum
from pathlib import Path
from typing import Any, ClassVar, Literal

from .adapter import stderr
from .contract import OWNER

IDENTIFIER = "puppetroid-audit"
JOURNAL = Path("/run/systemd/journal/socket")
KEPT_MONTHS = 3
CONTENT_DAYS = 30
PICTURE_BYTES = 2_000_000_000
OUTPUT_BYTES = 500_000_000
BLOCK = 4096
DAY = 86400
MASKED = re.compile(r"•+.?", re.DOTALL)
FILE = re.compile(r"metadata-(\d{4})-(\d{2})\.jsonl")
CONTENT = re.compile(
    r"(?:content-(\d{4}-\d{2}-\d{2})\.jsonl|(?:pictures|outputs)-(\d{4}-\d{2}-\d{2}))"
)
TAIL = 4096


class Arg(Enum):
    PLAIN = "plain"
    PRIVATE = "private"
    TEXT = "text"
    CODE = "code"
    SELECTOR = "selector"
    PLACE = "place"
    COUNT = "count"
    DIGEST = "digest"
    CALL = "call"
    REQUEST = "request"
    COMMAND = "command"
    DEVICE = "device"
    SECRET = "secret"


(
    PLAIN,
    PRIVATE,
    TEXT,
    CODE,
    SELECTOR,
    PLACE,
    COUNT,
    DIGEST,
    CALL,
    REQUEST,
    COMMAND,
    DEVICE,
    SECRET,
) = Arg
SHA256 = re.compile(r"sha256:[0-9a-f]{64}")
DIAL = re.compile(r"[0-9a-f]{32}")
HIDES = frozenset({PRIVATE, TEXT, CODE, SELECTOR, PLACE})

ARGS: dict[str, dict[str, Arg]] = {
    op: {name: Arg(arg["audit"]) for name, arg in entry["args"].items()}
    for op, entry in OWNER["ops"].items()
}
CODED = frozenset(op for op, rules in ARGS.items() if CODE in rules.values())
KINDS: dict[str, type] = {
    "string": str,
    "integer": int,
    "boolean": bool,
    "array": list,
    "object": dict,
    "point": dict,
}

type Rules = tuple[Arg, ...] | dict[str, Arg]

ADB: dict[str, Arg | tuple[Arg, ...]] = {
    "shell": COMMAND,
    "run_shell": (PRIVATE,),
    "stop_shells": PLAIN,
    "shell_stdin": COMMAND,
    "spawn": COMMAND,
    "install": PLAIN,
    "wait_booted": PLAIN,
    "reverse": (PRIVATE, PLAIN),
    "unreverse": (PLAIN, PRIVATE),
    "push": PLAIN,
    "forward": PLAIN,
    "unforward": PLAIN,
    "set_panel": PLAIN,
    "problem": PLAIN,
}

COMMANDS: dict[tuple[str, ...], Rules] = {
    ("cmd", "wifi", "add-suggestion"): (PRIVATE, PLAIN, PRIVATE),
    ("cmd", "wifi", "remove-suggestion"): (PRIVATE,),
    ("am", "broadcast"): {"token": PRIVATE, "address": PRIVATE},
    ("am", "start-foreground-service"): {"token": PRIVATE, "address": PRIVATE},
    ("am", "start"): {"-d": PRIVATE, "share": PRIVATE},
    ("cmd", "package", "resolve-activity"): {"-d": PRIVATE},
}

SHOWN = frozenset({"res_id", "class", "package", "index"})
HIDDEN = frozenset({"text", "desc"})


@dataclass(frozen=True)
class OpRecord:
    kind: ClassVar[str] = "op"
    peer: str
    device: str | None
    op: str | None
    args: Mapping[str, Any]
    ref: str | None
    result: str
    ms: int
    count: int | None = None
    adb: Sequence[int] | None = None
    run: int | None = None
    claim: str | None = None
    app: str | None = None
    capture: Mapping[str, Any] | None = None
    saw: int | None = None


@dataclass(frozen=True)
class MaintenanceRecord(OpRecord):
    kind: ClassVar[str] = "maintenance"


@dataclass(frozen=True)
class LeaseRecord:
    kind: ClassVar[str] = "lease"
    peer: str
    device: str
    event: Literal["opened", "ended"]
    timeout: int | None = None
    why: str | None = None
    grant: str | None = None


type HoldEnd = Literal[
    "done", "idle", "timeout", "lease", "gone", "unregistered", "taken", "returned"
]


@dataclass(frozen=True)
class HoldRecord:
    kind: ClassVar[str] = "hold"
    peer: str
    device: str
    event: Literal["began", "took", "ended"]
    why: HoldEnd | None = None
    taken_from: str | None = None
    cut: str | None = None


@dataclass(frozen=True)
class LinkRecord:
    kind: ClassVar[str] = "link"
    device: str
    event: Literal["up", "closed"]
    session: str | None = None
    why: str | None = None


type CallEvent = Literal["ringing", "dialed", "answered", "ended"]


@dataclass(frozen=True)
class CallRecord:
    kind: ClassVar[str] = "call"
    device: str
    event: CallEvent
    call: str
    number: str | None = None
    peer: str | None = None
    why: str | None = None
    ms: int | None = None
    audio_in: int | None = None
    audio_out: int | None = None


@dataclass(frozen=True)
class AudioLinkRecord:
    kind: ClassVar[str] = "audio_link"
    device: str
    event: Literal["connected", "closed", "up", "down", "ready", "lost"]
    why: str | None = None


@dataclass(frozen=True)
class AudioRecord:
    kind: ClassVar[str] = "audio_link"
    device: str
    why: Literal["start", "stop"]
    call: str | None
    rate: int
    ms: int
    audio_in: int
    audio_out: int
    event: Literal["audio"] = "audio"


@dataclass(frozen=True)
class PairingRecord:
    kind: ClassVar[str] = "pairing"
    device: str
    outcome: Literal[
        "stranger removed",
        "started",
        "bonded",
        "passkeys differ",
        "refused",
        "unknown screen",
        "timeout",
        "failed",
    ]


@dataclass(frozen=True)
class RunRecord:
    kind: ClassVar[str] = "run"
    device: str
    event: Literal["start", "end"]
    findings: int | None = None
    ms: int | None = None


@dataclass(frozen=True)
class PopupRecord:
    kind: ClassVar[str] = "popup"
    device: str
    app: str
    popup: str
    result: str
    ms: int


@dataclass(frozen=True)
class PicturesRecord:
    kind: ClassVar[str] = "pictures"
    count: int
    bytes: int
    event: Literal["deleted"] = "deleted"


@dataclass(frozen=True)
class OutputsRecord(PicturesRecord):
    kind: ClassVar[str] = "outputs"


@dataclass(frozen=True)
class ServerRecord:
    kind: ClassVar[str] = "server"
    device: str
    event: Literal["stopped", "failed"]
    why: Literal["idle", "stopping"]


@dataclass(frozen=True)
class RefusedRecord:
    kind: ClassVar[str] = "refused"
    count: int
    first: float
    last: float


@dataclass(frozen=True)
class AdbRecord:
    kind: ClassVar[str] = "adb"
    device: str
    argv: Sequence[str]
    status: int | str
    ms: int
    parent: int | None = None
    count: int | None = None
    first: float | None = None
    last: float | None = None


@dataclass
class Repeats:
    record: AdbRecord
    count: int = 0
    first: float = 0
    last: float = 0
    ms: int = 0

    def add(self, now: float, ms: int) -> None:
        if not self.count:
            self.first, self.ms = now, 0
        self.count += 1
        self.last = now
        self.ms = max(self.ms, ms)

    def folded(self) -> AdbRecord:
        return replace(
            self.record,
            ms=self.ms,
            count=self.count,
            first=self.first,
            last=self.last,
        )


@dataclass
class Work:
    parent: int | None
    repeats: dict[tuple[str, ...], Repeats] = field(default_factory=dict)


type Record = (
    OpRecord
    | LeaseRecord
    | HoldRecord
    | LinkRecord
    | CallRecord
    | AudioLinkRecord
    | AudioRecord
    | PairingRecord
    | RunRecord
    | PopupRecord
    | PicturesRecord
    | ServerRecord
    | RefusedRecord
    | AdbRecord
)
type Sink = Callable[[str, float], None]
type Last = tuple[int, str | None]


@dataclass(frozen=True)
class Picture:
    jpeg: bytes
    shown: Mapping[str, Any] = field(default_factory=dict)

    def encoded(self) -> bytes:
        return self.jpeg


@dataclass(frozen=True)
class Output:
    stdout: str
    stderr: str

    def encoded(self) -> bytes:
        return json.dumps(asdict(self), ensure_ascii=False).encode()

    @classmethod
    def decoded(cls, data: bytes) -> "Output":
        return cls(**json.loads(data))


type Attached = Picture | Output


def _named(attached: Attached | None) -> dict[str, Any]:
    if attached is None:
        return {}
    data = attached.encoded()
    named = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    match attached:
        case Picture(shown=shown):
            return {"picture": named | dict(shown)}
        case Output():
            return {"output": named}


@dataclass(frozen=True)
class Pending:
    id: int
    line: str
    at: float
    content: str | None = None
    attached: Attached | None = None


@dataclass(frozen=True)
class Held:
    record: dict[str, Any]
    content: dict[str, Any]
    picture: bytes | None = None
    output: Output | None = None
    lost: str | None = None


@dataclass(frozen=True)
class Gone:
    why: str
    record: dict[str, Any] | None = None


def private(op: str, given: Mapping[str, Any]) -> bool:
    return bool(clear(op, given))


def clear(op: str, given: Mapping[str, Any]) -> dict[str, Any]:
    rules = ARGS.get(op, {})
    return {name: value for name, value in given.items() if rules.get(name) in HIDES}


def chained(line: bytes) -> str:
    return "sha256:" + hashlib.sha256(line).hexdigest()


@dataclass(frozen=True)
class Intact:
    first: int | None
    last: int | None
    deleted_before: bool


@dataclass(frozen=True)
class Broken:
    id: int | None
    why: str


type Verdict = Intact | Broken


def verify(
    months: Sequence[tuple[str, Iterable[bytes]]], until: Last | None = None
) -> Verdict:
    last: tuple[int, bytes] | None = None
    first: int | None = None
    deleted = False
    for month, lines in months:
        for line in lines:
            if until is not None and last is not None and last[0] == until[0]:
                break
            try:
                record = json.loads(line)
                id = record["id"]
                if not isinstance(id, int):
                    raise TypeError
            except (ValueError, KeyError, TypeError):
                if last is None:
                    return Broken(None, f"the first line of {month} is not a record")
                return Broken(
                    last[0] + 1,
                    f"the line after id {last[0]} in {month} is not a record",
                )
            prev = record.get("prev")
            if last is None:
                first = id
                if prev is not None:
                    start = _index(months[-1][0]) - KEPT_MONTHS
                    if _index(month) != start:
                        return Broken(
                            id,
                            "the record before it is gone, and the retention"
                            f" keeps every month from {_name(start)}",
                        )
                    deleted = True
            elif prev != chained(last[1]):
                return _broken(last[0], id)
            last = id, line
    if until is not None:
        held = (0, None) if last is None else (last[0], chained(last[1]))
        if held[0] == until[0] and held != until:
            return Broken(held[0], f"the line of id {held[0]} was changed")
        if held[0] != until[0]:
            return _missing(held[0], until[0] + 1, "at the end of the files")
    return Intact(first, None if last is None else last[0], deleted)


def _broken(before: int, after: int) -> Broken:
    if after == before + 1:
        return Broken(
            before,
            f"the line of id {before} was changed, since id {after} names another hash",
        )
    if after > before:
        return _missing(before, after, f"before id {after}")
    return Broken(after, f"id {after} follows id {before}")


def _missing(before: int, after: int, where: str) -> Broken:
    first, last = before + 1, after - 1
    if first == last:
        return Broken(first, f"id {first} is missing {where}")
    return Broken(first, f"ids {first} to {last} are missing {where}")


def summary(response: Mapping[str, Any]) -> tuple[str, int | None]:
    if not response["ok"]:
        return f"error: {response['error']}", None
    result = response["result"]
    counted = next(
        (len(result[many]) for many in ("nodes", "rows", "findings") if many in result),
        None,
    )
    if "intact" in result:
        return ("intact" if result["intact"] else f"broken: id {result['id']}"), None
    if "found" in result:
        return ("found" if result["found"] else "not found"), counted
    if "outcome" in result:
        reason = result.get("reason")
        outcome = (
            result["outcome"] if reason is None else f"{result['outcome']}: {reason}"
        )
        return outcome, counted
    if "met" in result:
        return ("met" if result["met"] else "not met"), counted
    if "stopped" in result:
        return ("stopped" if result["stopped"] else "may go on"), counted
    if "status" in result:
        return f"exit {result['status']}", counted
    return "ok", counted


class Audit:
    def __init__(
        self,
        key: bytes,
        sinks: Sequence[Sink] = (),
        last: Last = (0, None),
        clock: Callable[[], float] = time.time,
        log: Callable[[str], None] = stderr.log,
        ledger: "Ledger | None" = None,
    ):
        self.key = key
        self.ledger = ledger
        self.sinks = sinks
        self.id, self.prev = last
        self.clock = clock
        self.log = log
        self.lock = threading.Lock()
        self.works: dict[str, Work] | None = {}
        self.calls: set[str] = set()
        self.refused: RefusedRecord | None = None

    def hash(self, value: object) -> str:
        data = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
        digest = hmac.new(self.key, data.encode(errors="surrogatepass"), "sha256")
        return "h:" + digest.hexdigest()[:32]

    def last(self) -> Last:
        with self.lock:
            return self.id, self.prev

    def settled(self, id: int) -> Future[str | None]:
        if self.ledger is not None:
            return self.ledger.settled(id)
        done: Future[str | None] = Future()
        done.set_result(None)
        return done

    def unavailable(self) -> str | None:
        return None if self.ledger is None else self.ledger.error

    def turned(self) -> Future[None]:
        return Future() if self.ledger is None else self.ledger.turned()

    def verify(self) -> Verdict:
        until = self.last()
        return verify([(m, _lines(p)) for m, p in self._kept(until[0])], until)

    def find(self, value: str, device: str | None = None) -> tuple[str, list[str]]:
        hashed = self.hash(value)
        named = f'"{hashed}"'.encode()
        return hashed, [
            line.decode()
            for _, path in self._kept(self.last()[0])
            for line in _lines(path)
            if named in line and _tells_of(line, device)
        ]

    def content(self, id: int, device: str | None = None) -> Held | Gone:
        named = f'{{"id":{id},'.encode()
        found = next(
            (
                line
                for _, path in self._kept(self.last()[0])
                for line in _lines(path)
                if line.startswith(named)
            ),
            None,
        )
        if found is None or not _tells_of(found, device):
            return Gone("no record has this id")
        record = json.loads(found)
        if "content" not in record:
            return Gone("the record has no content", record)
        assert self.ledger is not None
        path = self.ledger.directory / f"content-{_day(record['time'])}.jsonl"
        try:
            lines = [line for line in _lines(path) if line.startswith(named)]
        except FileNotFoundError:
            return Gone("the content is no longer kept", record)
        for line in lines:
            if chained(line) == record["content"]:
                content = json.loads(line)["content"]
                day = _day(record["time"])
                if "picture" in content:
                    found = self.ledger.pictures.get(day, content["picture"]["sha256"])
                    if isinstance(found, Lost):
                        return Held(record, content, lost=found.why)
                    return Held(record, content, picture=found)
                if "output" in content:
                    found = self.ledger.outputs.get(day, content["output"]["sha256"])
                    if isinstance(found, Lost):
                        return Held(record, content, lost=found.why)
                    return Held(record, content, output=Output.decoded(found))
                return Held(record, content)
        return Gone(
            "the content was changed" if lines else "the content is missing", record
        )

    def expire(self) -> None:
        if self.ledger is not None:
            self.ledger.expire(self.clock())
            self.ledger.pictures.trim()
            self.ledger.outputs.trim()
            with self.lock:
                self._write_deleted(self.ledger)

    def keep(self, days: int, picture_bytes: int, output_bytes: int) -> None:
        if self.ledger is not None:
            self.ledger.content_days = days
            self.ledger.pictures.limit = picture_bytes
            self.ledger.outputs.limit = output_bytes

    def _kept(self, through: int) -> list[tuple[str, Path]]:
        if self.ledger is None:
            raise FileNotFoundError("the owner keeps no audit file")
        self.ledger.settled(through).result()
        return kept(self.ledger.directory)

    def args(self, op: str, given: Mapping[str, Any]) -> dict[str, Any]:
        kept: dict[str, Any] = {}
        for name, rule in ARGS.get(op, {}).items():
            if name not in given:
                continue
            value = given[name]
            match rule:
                case Arg.PLAIN:
                    listed = _listed(OWNER["ops"][op]["args"][name], value)
                    kept[name] = value if listed else self.hash(value)
                case Arg.PRIVATE:
                    kept[name] = self.hash(value)
                case Arg.TEXT:
                    kept[name] = self.hash(value)
                    if isinstance(value, str):
                        kept[f"{name}_len"] = len(value)
                case Arg.CODE:
                    code = _code(value)
                    kept[name] = self.hash(code)
                    if isinstance(code, str):
                        kept[f"{name}_len"] = len(code)
                case Arg.SELECTOR:
                    kept[name] = self._selector(value)
                case Arg.PLACE | Arg.SECRET:
                    pass
                case Arg.COUNT:
                    kept[name] = len(value) if isinstance(value, list | str) else None
                case Arg.DIGEST:
                    whole = isinstance(value, str) and SHA256.fullmatch(value)
                    kept[name] = value if whole else self.hash(value)
                case Arg.REQUEST:
                    whole = isinstance(value, str) and DIAL.fullmatch(value)
                    kept[name] = value if whole else self.hash(value)
                case Arg.CALL:
                    known = isinstance(value, str) and value in self.calls
                    kept[name] = value if known else self.hash(value)
        return kept

    def command(self, entry: str, argv: Sequence[str]) -> list[str]:
        rule = ADB[entry]
        verb, *words = argv
        if isinstance(rule, tuple):
            return [verb, *self._words(rule, words)]
        if rule is PLAIN:
            return list(argv)
        for size in range(len(words), 0, -1):
            rules = COMMANDS.get(tuple(words[:size]))
            if rules is not None:
                return [verb, *words[:size], *self._words(rules, words[size:])]
        return list(argv)

    def _words(self, rules: Rules, words: Sequence[str]) -> list[str]:
        if isinstance(rules, dict):
            private = {
                n + 2
                for n in range(len(words) - 2)
                if words[n] == "--es" and rules.get(words[n + 1]) is PRIVATE
            } | {
                n + 1
                for n in range(len(words) - 1)
                if words[n].startswith("-") and rules.get(words[n]) is PRIVATE
            }
        else:
            private = {n for n, rule in enumerate(rules) if rule is PRIVATE}
        return [self.hash(w) if n in private else w for n, w in enumerate(words)]

    def _selector(self, value: object) -> object:
        steps: list[dict[str, Any]] = []
        while isinstance(value, dict):
            steps.append(
                {field: v for field, v in value.items() if field in SHOWN}
                | {field: self.hash(v) for field, v in value.items() if field in HIDDEN}
            )
            value = value.get("within")
        inner = None if value is None else self.hash(value)
        for step in reversed(steps):
            if inner is not None:
                step["within"] = inner
            inner = step
        return inner

    def record(
        self,
        record: Record,
        content: Mapping[str, Any] | None = None,
        attached: Attached | None = None,
    ) -> int:
        with self.lock:
            if isinstance(record, RunRecord | LeaseRecord):
                self._write_pending(record.device)
            return self._write(record, content, attached)

    def fold(self, record: AdbRecord) -> None:
        with self.lock:
            if self.works is None:
                self._write(record)
                return
            work = self.works.get(record.device)
            if work is None or work.parent != record.parent:
                self._write_pending(record.device)
                work = self.works[record.device] = Work(record.parent)
            argv = tuple(record.argv)
            repeats = work.repeats.get(argv)
            if repeats is not None and repeats.record.status == record.status:
                repeats.add(round(self.clock(), 3), record.ms)
                return
            if repeats is not None:
                self._write_repeats(repeats)
            self._write(record)
            work.repeats[argv] = Repeats(record)

    def turn_away(self) -> None:
        with self.lock:
            now = round(self.clock(), 3)
            count, first = (
                (0, now)
                if self.refused is None
                else (self.refused.count, self.refused.first)
            )
            self.refused = RefusedRecord(count + 1, first, now)

    def flush(self, age: float) -> None:
        with self.lock:
            self._flush(age)

    def stop(self) -> None:
        with self.lock:
            self._flush(0)
            self.works = None
            if self.ledger is not None:
                self.ledger.finish()
                self._write_deleted(self.ledger)
                self.ledger.close()

    def _write_deleted(self, ledger: "Ledger") -> None:
        for shelf, kind in (
            (ledger.pictures, PicturesRecord),
            (ledger.outputs, OutputsRecord),
        ):
            deleted = shelf.told()
            if deleted:
                self._write(kind(len(deleted), sum(deleted)))

    def _flush(self, age: float) -> None:
        if self.refused is not None:
            self._write(self.refused)
            self.refused = None
        now = self.clock()
        for work in (self.works or {}).values():
            for repeats in work.repeats.values():
                if repeats.count and now - repeats.first >= age:
                    self._write_repeats(repeats)

    def _write_pending(self, device: str) -> None:
        work = (self.works or {}).get(device)
        for repeats in work.repeats.values() if work else ():
            self._write_repeats(repeats)

    def _write_repeats(self, repeats: Repeats) -> None:
        if repeats.count:
            self._write(repeats.folded())
            repeats.count = 0

    def _write(
        self,
        record: Record,
        content: Mapping[str, Any] | None = None,
        attached: Attached | None = None,
    ) -> int:
        fields = {k: v for k, v in asdict(record).items() if v is not None}
        if isinstance(record, AudioRecord):
            fields["call"] = record.call
        if isinstance(record, CallRecord):
            self.calls.add(record.call)
        now = round(self.clock(), 3)
        self.id += 1
        shown = None
        content = dict(content or {}) | _named(attached)
        if content:
            shown = json.dumps(
                {"id": self.id, "salt": secrets.token_hex(16), "content": content},
                separators=(",", ":"),
            )
            fields["content"] = chained(shown.encode())
        line = json.dumps(
            {"id": self.id, "time": now, "prev": self.prev, "kind": record.kind}
            | fields,
            separators=(",", ":"),
        )
        self.prev = chained(line.encode())
        if self.ledger is not None:
            self.ledger.submit(Pending(self.id, line, now, shown, attached))
        for sink in self.sinks:
            try:
                sink(line, now)
            except OSError as e:
                self.log(f"audit record {self.id} was not written: {e}")
        return self.id


@dataclass(frozen=True)
class Scope:
    audit: Audit
    parent: int | None = None
    ids: list[int] | None = None
    evidence: "Evidence | None" = None
    op: str | None = None


SCOPE: ContextVar[Scope | None] = ContextVar("SCOPE", default=None)


def is_field(kind: object, text: object) -> bool:
    return str(kind).endswith("EditText") or MASKED.fullmatch(str(text)) is not None


def _without_fields(selector: object) -> object:
    steps: list[dict[str, Any]] = []
    while isinstance(selector, dict):
        field = is_field(selector.get("class"), selector.get("text"))
        dropped = {"within", "text"} if field else {"within"}
        steps.append({k: v for k, v in selector.items() if k not in dropped})
        selector = selector.get("within")
    inner = selector
    for step in reversed(steps):
        inner = step if inner is None else step | {"within": inner}
    return inner


def _code(value: object) -> object:
    match value:
        case list() if all(isinstance(word, str) for word in value):
            return shlex.join(value)
    return value


@dataclass
class Evidence:
    shown: dict[str, Any] = field(default_factory=dict)
    attached: Attached | None = None

    def forget(self) -> None:
        self.shown.clear()
        self.attached = None

    def gave(self, output: Output) -> None:
        if output != Output("", ""):
            self.attached = output

    def told(self, op: str, args: Mapping[str, Any]) -> dict[str, Any]:
        content = {"args": clear(op, args), **self.shown}
        return {name: value for name, value in content.items() if value}


@dataclass
class Witness(Evidence):
    app: str | None = None
    touched: dict[str, Any] | None = None
    typed_openly: bool = False
    typed_secretly: bool = False
    captured: dict[str, Any] | None = None
    saw: int | None = None

    def forget(self) -> None:
        super().forget()
        self.captured = None

    def showed_screen(self) -> bool:
        return (
            self.attached is not None or "read" in self.shown or "matches" in self.shown
        )

    def front(self) -> str | None:
        return self.app or self.shown.get("read", {}).get("app") or None

    def told(self, op: str, args: Mapping[str, Any]) -> dict[str, Any]:
        given = {
            name: _without_fields(value) if isinstance(value, dict) else value
            for name, value in clear(op, args).items()
        }
        if not self.typed_openly:
            given.pop("text", None)
        content: dict[str, Any] = {
            "args": given,
            "touched": self.touched,
            "password": self.typed_secretly,
            **self.shown,
        }
        return {name: value for name, value in content.items() if value}


WITNESS: ContextVar[Witness | None] = ContextVar("WITNESS", default=None)


@contextlib.contextmanager
def witnessed(witness: Witness | None) -> Iterator[None]:
    token = WITNESS.set(witness)
    try:
        yield
    finally:
        WITNESS.reset(token)


def ran(
    device: str, entry: str, argv: Sequence[str], status: int | str, ms: int
) -> None:
    scope = SCOPE.get()
    if scope is None:
        return
    argv = scope.audit.command(entry, argv)
    record = AdbRecord(device, argv, status, ms, scope.parent)
    if scope.ids is None:
        scope.audit.fold(record)
    else:
        scope.ids.append(scope.audit.record(record))


def _listed(arg: Mapping[str, Any], value: object) -> bool:
    if value is None:
        return True
    return type(value) is KINDS[arg["kind"]] and value in arg.get("enum", (value,))


def _tells_of(line: bytes, device: str | None) -> bool:
    return device is None or json.loads(line).get("device") == device


def _month(at: float) -> str:
    return time.strftime("%Y-%m", time.gmtime(at))


def _day(at: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(at))


def _index(month: str) -> int:
    year, number = month.split("-")
    return int(year) * 12 + int(number) - 1


def _name(index: int) -> str:
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def kept(directory: Path) -> list[tuple[str, Path]]:
    return sorted(
        (f"{found[1]}-{found[2]}", path)
        for path in directory.iterdir()
        if (found := FILE.fullmatch(path.name)) and path.is_file()
    )


def _lines(path: Path) -> Iterator[bytes]:
    with path.open("rb") as file:
        for line in file:
            yield line.rstrip(b"\n")


def _last_line(path: Path) -> bytes:
    with path.open("rb") as file:
        end = file.seek(0, os.SEEK_END)
        size = TAIL
        while True:
            start = max(0, end - size)
            file.seek(start)
            lines = file.read(end - start).rstrip(b"\n").split(b"\n")
            if len(lines) > 1 or start == 0:
                return lines[-1]
            size *= 2


def _joined(lines: Iterable[str]) -> bytes:
    return b"".join(f"{line}\n".encode() for line in lines)


def _part(path: Path) -> Path:
    return path.with_suffix(".part")


def _write_whole(path: Path, data: bytes) -> None:
    day = path.parent
    day.mkdir(mode=0o700, exist_ok=True)
    if path.exists() and path.read_bytes() == data:
        os.utime(path)
        return
    part = _part(path)
    try:
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        part.rename(path)
    except OSError:
        part.unlink(missing_ok=True)
        raise
    for directory in (day, day.parent):
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _on_disk(size: int) -> int:
    return -(-size // BLOCK) * BLOCK


@dataclass(frozen=True)
class Lost:
    why: str


class Shelf:
    def __init__(
        self,
        directory: Path,
        one: str,
        suffix: str,
        limit: int,
        log: Callable[[str], None],
    ):
        self.directory = directory
        self.one = one
        self.suffix = suffix
        self.limit = limit
        self.log = log
        self.lock = threading.Lock()
        self.sizes: OrderedDict[Path, int] | None = None
        self.taken = 0
        self.deleted: list[int] = []
        self.unread: str | None = None
        self.failed: str | None = None

    def _path(self, day: str, sha256: str) -> Path:
        return self.directory / f"{self.one}s-{day}" / f"{sha256}{self.suffix}"

    def put(self, day: str, data: bytes) -> None:
        path = self._path(day, hashlib.sha256(data).hexdigest())
        with self.lock:
            counted, self.sizes = self.sizes, None
            _write_whole(path, data)
            if counted is None:
                self._count()
            else:
                self.sizes = counted
                for old in (path, _part(path)):
                    if old in counted:
                        self._forget(old)
                counted[path] = len(data)
                self.taken += _on_disk(len(data))
            self._trim(given=path)

    def get(self, day: str, sha256: str) -> bytes | Lost:
        try:
            held = self._path(day, sha256).read_bytes()
        except FileNotFoundError:
            return Lost(f"the {self.one} is no longer kept")
        except OSError as e:
            return Lost(f"the {self.one} cannot be read: {e.strerror}")
        if hashlib.sha256(held).hexdigest() != sha256:
            return Lost(f"the {self.one} was changed")
        return held

    def trim(self) -> None:
        with self.lock:
            if self.sizes is None or self.unread is not None:
                self._count()
            self._trim()

    def told(self) -> list[int]:
        with self.lock:
            deleted, self.deleted = self.deleted, []
        return deleted

    def drop(self, day: Path) -> None:
        with self.lock:
            shutil.rmtree(day)
            for path in [path for path in self.sizes or () if path.parent == day]:
                self._forget(path)

    def _count(self) -> None:
        held: list[tuple[str, int, Path, int]] = []
        self.unread = None
        for day in self.directory.glob(f"{self.one}s-*"):
            try:
                for path in day.iterdir():
                    stat = path.stat()
                    held.append((day.name, stat.st_mtime_ns, path, stat.st_size))
            except OSError as e:
                self.unread = str(e)
        self.sizes = OrderedDict((path, size) for _, _, path, size in sorted(held))
        self.taken = sum(map(_on_disk, self.sizes.values()))

    def _forget(self, path: Path) -> int:
        assert self.sizes is not None
        size = self.sizes.pop(path)
        self.taken -= _on_disk(size)
        return size

    def _trim(self, given: Path | None = None) -> None:
        over, failed = self.taken - self.limit, self.unread
        gone: list[Path] = []
        for path, size in (self.sizes or {}).items():
            if over <= 0 or path == given:
                break
            try:
                path.unlink(missing_ok=True)
            except OSError as e:
                failed = failed or str(e)
                continue
            gone.append(path)
            over -= _on_disk(size)
        self.deleted += map(self._forget, gone)
        self._say(failed)

    def _say(self, failed: str | None) -> None:
        if failed is not None and failed != self.failed:
            self.log(f"audit: {self.one}s over the limit stay: {failed}")
        self.failed = failed


class Growing:
    def __init__(self) -> None:
        self.path: Path | None = None
        self.fd: int | None = None

    def turn(self, path: Path) -> bool:
        if path == self.path:
            return False
        new = not path.exists()
        fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
        self.close()
        self.fd, self.path = fd, path
        return new

    def append(self, data: bytes) -> None:
        assert self.fd is not None
        if os.fstatvfs(self.fd).f_bavail == 0:
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        size = os.fstat(self.fd).st_size
        if size and os.pread(self.fd, 1, size - 1) != b"\n":
            data = b"\n" + data
        try:
            left = memoryview(data)
            while left:
                left = left[os.write(self.fd, left) :]
            os.fsync(self.fd)
        except OSError:
            with contextlib.suppress(OSError):
                os.ftruncate(self.fd, size)
            raise

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)
            self.fd, self.path = None, None


class Ledger:
    def __init__(self, directory: Path, log: Callable[[str], None] = stderr.log):
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory = directory
        self.log = log
        self.content_days = CONTENT_DAYS
        self.pictures = Shelf(directory, "picture", ".jpg", PICTURE_BYTES, log)
        self.outputs = Shelf(directory, "output", ".json", OUTPUT_BYTES, log)
        self.records = Growing()
        self.contents = Growing()
        self.content_lost = False
        self.undeleted: str | None = None
        self.lock = threading.Lock()
        self.queue: queue.SimpleQueue[Pending | None] = queue.SimpleQueue()
        self.writer: threading.Thread | None = None
        self.closed = False
        self.through = 0
        self.failed: list[tuple[int, int, str]] = []
        self.waiting: list[tuple[int, Future[str | None]]] = []
        self.error: str | None = None
        self.watching: list[Future[None]] = []

    def last(self) -> Last:
        for _, path in reversed(kept(self.directory)):
            line = _last_line(path)
            if not line:
                continue
            try:
                self.through = json.loads(line)["id"]
                return self.through, chained(line)
            except (ValueError, KeyError, TypeError):
                self._drop_last_line(path)
                return self.last()
        return 0, None

    def _drop_last_line(self, path: Path) -> None:
        whole = path.read_bytes()
        keep = whole.rstrip(b"\n").rfind(b"\n") + 1
        with path.open("r+b") as file:
            file.truncate(keep)
            os.fsync(file.fileno())
        self.log(
            f"audit: dropped {len(whole) - keep} bytes at the end of {path}, "
            "a record that was not written whole"
        )

    def submit(self, item: Pending) -> None:
        with self.lock:
            if not self.closed:
                if self.writer is None:
                    self.writer = threading.Thread(
                        target=self._run, name="audit-file", daemon=True
                    )
                    self.writer.start()
                self.queue.put(item)
                return
        if self.writer is not None:
            self.writer.join()
        self._take([item])

    def settled(self, id: int) -> Future[str | None]:
        future: Future[str | None] = Future()
        with self.lock:
            if id > self.through:
                self.waiting.append((id, future))
                return future
            failed = next(
                (error for first, last, error in self.failed if first <= id <= last),
                None,
            )
        future.set_result(failed)
        return future

    def turned(self) -> Future[None]:
        future: Future[None] = Future()
        with self.lock:
            self.watching.append(future)
        return future

    def _run(self) -> None:
        while True:
            batch = [self.queue.get()]
            while not self.queue.empty():
                batch.append(self.queue.get())
            pending = [item for item in batch if item is not None]
            if pending:
                self._take(pending)
            if None in batch:
                return

    def _take(self, pending: list[Pending]) -> None:
        error = None
        try:
            self._write_attached(pending)
            self._append_contents(pending)
        except OSError as e:
            error = str(e)
        self.content_lost = error is not None
        try:
            for month, items in itertools.groupby(pending, lambda p: _month(p.at)):
                self._append_records(month, _joined(p.line for p in items))
        except OSError as e:
            error = str(e)
        turned = (error is None) != (self.error is None)
        if turned:
            self.log(
                f"audit: the file takes no records from id {pending[0].id}: {error}"
                if error
                else f"audit: the file takes records again from id {pending[0].id}"
            )
        with self.lock:
            self.error = error
            first, self.through = pending[0].id, pending[-1].id
            if error is not None:
                if self.failed and self.failed[-1][1:] == (first - 1, error):
                    first = self.failed.pop()[0]
                self.failed.append((first, self.through, error))
            ready = [future for id, future in self.waiting if id <= self.through]
            self.waiting = [(id, f) for id, f in self.waiting if id > self.through]
            watching: list[Future[None]] = []
            if turned:
                watching, self.watching = self.watching, watching
        for future in ready:
            if future.set_running_or_notify_cancel():
                future.set_result(error)
        for watcher in watching:
            if watcher.set_running_or_notify_cancel():
                watcher.set_result(None)

    def _append_records(self, month: str, data: bytes) -> None:
        if self.records.turn(self.directory / f"metadata-{month}.jsonl"):
            self._expire(month)
        self.records.append(data)

    def _write_attached(self, pending: list[Pending]) -> None:
        for item in pending:
            match item.attached:
                case Picture() as picture:
                    self.pictures.put(_day(item.at), picture.encoded())
                case Output() as output:
                    self.outputs.put(_day(item.at), output.encoded())

    def _append_contents(self, pending: list[Pending]) -> None:
        kept = [p for p in pending if p.content is not None]
        if not kept and self.content_lost:
            kept = pending[-1:]
        for day, items in itertools.groupby(kept, lambda p: _day(p.at)):
            data = _joined(p.content for p in items if p.content is not None)
            self.contents.turn(self.directory / f"content-{day}.jsonl")
            self.contents.append(data)

    def expire(self, now: float) -> None:
        oldest = _day(now - self.content_days * DAY)
        failed = None
        try:
            paths = sorted(self.directory.iterdir())
        except OSError as e:
            paths, failed = [], str(e)
        for path in paths:
            found = CONTENT.fullmatch(path.name)
            if found and (found[1] or found[2]) < oldest:
                try:
                    if found[2]:
                        pictured = path.name.startswith("pictures-")
                        (self.pictures if pictured else self.outputs).drop(path)
                    else:
                        path.unlink(missing_ok=True)
                except OSError as e:
                    failed = failed or str(e)
        if failed is not None and failed != self.undeleted:
            self.log(f"audit: old content stays: {failed}")
        self.undeleted = failed

    def _expire(self, month: str) -> None:
        for month_kept, path in kept(self.directory):
            if _index(month_kept) < _index(month) - KEPT_MONTHS:
                path.unlink(missing_ok=True)

    def finish(self) -> None:
        with self.lock:
            self.closed = True
            if self.writer is not None:
                self.queue.put(None)
        if self.writer is not None:
            self.writer.join()

    def close(self) -> None:
        self.finish()
        self.records.close()
        self.contents.close()


class Journal:
    def __init__(self, path: Path = JOURNAL):
        self.path = str(path)
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.socket.setblocking(False)

    def send(self, line: str, at: float) -> None:
        fields = f"SYSLOG_IDENTIFIER={IDENTIFIER}\nPRIORITY=6\nMESSAGE={line}\n"
        self.socket.sendto(fields.encode(), self.path)

    def close(self) -> None:
        self.socket.close()
