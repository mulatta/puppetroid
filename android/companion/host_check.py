import base64
import contextlib
import hashlib
import json
import os
import queue
import secrets
import shlex
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

STARTED = time.monotonic()
CONTRACT = json.loads(Path(sys.argv[1]).read_text())
RECEIVER = CONTRACT["start"]["commands"]["broadcast"]
TEST_APP = "puppetroid.testapp"
TITLE = "퍼펫로이드 시험"
TEXT = "안녕하세요, 답장해 주세요"
REPLY = "네, 잘 받았어요 👍"
LATE_REPLY = "지워진 뒤의 답장"
SHORTCUT = "friend-7"
LATE_OPENS = "opens-after-3"
LATE_READS = "reads-for-3"
PEEKS = "only-peeks"
SHARED_NAME = "사진 1.png"
TEST_TAG = "PuppetroidTestApp"
PICTURES = "content://puppetroid.testapp.pictures"
MAX_LINE = CONTRACT["max_line"]
PERIOD = CONTRACT["heartbeat"]["period"]
SILENCE = CONTRACT["heartbeat"]["silence"]
PIECE = 180000
READ_TIMEOUT = 10
COMPANION = "puppetroid.companion"
SMS_PERMISSIONS = ("READ_SMS", "RECEIVE_SMS", "SEND_SMS")
SENDER = "5550100"
LONG_TEXT = "가나다라마바사아자차" * 20
EVERYTHING = {"sms": 0, "mms": 0}
CALLER = "5550111"
DIALED = "5550333"
REQUEST = "0123456789abcdef0123456789abcdef"
LATE = "1" * 32
EARLY = "2" * 32
NAMED = {"number": DIALED, "dialed": True, "app": False, "request": REQUEST}
OWN = {"dialed": False, "app": False}
APPS = {"number": None, "dialed": False, "app": True}
SETTLED = 2
BACK = 4
CALL = 5
ENDCALL = 6
LOOKS_FOR_A_LOST_CALL = 10
QUICK_ENDS = 15
SECOND = "5550122"
SECOND_ACCOUNT = f"{TEST_APP}/{TEST_APP}.VoipService second 0"
SECOND_SIM = f"{TEST_APP}/{TEST_APP}.VoipService sim 0"
SIM = "com.android.phone/com.android.services.telephony.TelephonyConnectionService 1 0"
DIALER = "android.app.role.DIALER"
SMS_APP = "android.app.role.SMS"
GRACE = CONTRACT["call_grace"]
IDLE, RINGING, OFF_HOOK = range(3)
SENT: list[dict] = []
SEND_CONF = bytes.fromhex("8c8198743100 8d92")
MMS_ACCEPTED = SEND_CONF + bytes.fromhex("92808b6d3100")
MMS_REFUSED = SEND_CONF + bytes.fromhex("9304ea6e6f0092e1")


def say(line: str) -> None:
    print(f"{time.monotonic() - STARTED:6.1f} s  {line}", flush=True)


def example(sender: str, type: str) -> dict:
    return next(m for m in CONTRACT[sender] if m["type"] == type)


def shapes(messages: list[dict]) -> set[tuple[str, tuple[str, ...]]]:
    found = set()

    def walk(value: Any, path: str) -> None:
        if isinstance(value, dict):
            found.add((path, tuple(sorted(value))))
            for name, inner in value.items():
                if name not in CONTRACT["free_form"]:
                    walk(inner, f"{path}.{name}")
        elif isinstance(value, list):
            for inner in value:
                walk(inner, f"{path}[]")

    for message in messages:
        walk(message, message["type"])
    return found


def told_by(path: str, names: tuple[str, ...]) -> str:
    if "request" in names:
        return "dials"
    if "explained" in names:
        return "beside"
    type = path.split(".")[0].removesuffix("[]")
    if type in ("call", "calls"):
        return "calls"
    return "texts" if type in ("rows", "row", "part", "sent") else "notifications"


def sends_what_the_contract_lists(part: str) -> None:
    say("the companion sends what the contract lists")
    sent, listed = shapes(SENT), shapes(CONTRACT["companion"])
    missing = {shape for shape in listed if told_by(*shape) == part} - sent
    assert sent <= listed and not missing, (
        f"sent, not in the contract: {sorted(sent - listed)}; "
        f"in the contract, never sent: {sorted(missing)}"
    )


def padded(message: dict, size: int) -> bytes:
    line = json.dumps(message).encode()
    return line[:-1] + b" " * (size - len(line)) + b"}\n"


def adb(*args: str) -> str:
    return subprocess.run(
        ["adb", *args], check=True, capture_output=True, text=True
    ).stdout


def shell(command: str) -> str:
    return adb("shell", command)


def jpeg(size: int) -> bytes:
    data = bytearray((i * 7 + (i >> 8) * 13) & 0xFF for i in range(size))
    data[:3] = b"\xff\xd8\xff"
    return bytes(data)


def ready(id: str, name: int) -> dict:
    return {
        "state": "ready",
        "id": id,
        "uri": f"{PICTURES}/{name}",
        "mime": "image/",
        "size": name,
        "sha256": hashlib.sha256(jpeg(name)).hexdigest(),
    }


def failed(name: str | int, reason: str, detail: str | None = None) -> dict:
    described = {
        "state": "failed",
        "uri": f"{PICTURES}/{name}",
        "mime": "image/",
        "reason": reason,
    }
    return described if detail is None else described | {"detail": detail}


class Peer:
    def __init__(self, conn: socket.socket, silent: bool) -> None:
        self.conn = conn
        self.lines: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
        self.arriving: dict[str, list[bytes]] = {}
        self.streams: dict[str, bytes] = {}
        self.keys: dict[str, str] = {}
        self.key_lines = 0
        self.pongs = 0
        self.silent = silent
        self.got = 0
        self.rate: int | None = None
        self.lock = threading.Lock()
        threading.Thread(target=self.beat, daemon=True).start()
        threading.Thread(target=self.listen, daemon=True).start()

    def beat(self) -> None:
        ping = json.dumps(example("owner", "ping")).encode() + b"\n"
        while not self.silent:
            try:
                self.send(ping)
            except OSError:
                return
            time.sleep(PERIOD)

    def listen(self) -> None:
        rest = b""
        with contextlib.suppress(OSError):
            while chunk := self.conn.recv(65536):
                *lines, rest = (rest + chunk).split(b"\n")
                for line in lines:
                    self.lines.put(line)
                self.got += len(chunk)
                if self.rate is not None:
                    time.sleep(len(chunk) / self.rate)
        self.lines.put(None)

    def send(self, data: bytes) -> None:
        with self.lock:
            self.conn.sendall(data)

    def read(self, timeout: float = 30) -> dict | None:
        deadline = time.monotonic() + timeout
        try:
            line = self.lines.get(timeout=max(timeout, 0))
        except queue.Empty:
            return None
        if line is None:
            self.lines.put(None)
            raise EOFError("companion closed the link")
        assert len(line) < MAX_LINE, len(line)
        message = json.loads(line)
        SENT.append(message)
        if message["type"] == "pong":
            self.pongs += 1
            return self.read(deadline - time.monotonic())
        if message["type"] != "piece":
            return message
        assert message["stream"] not in self.streams, message["stream"]
        pieces = self.arriving.setdefault(message["stream"], [])
        pieces.append(base64.b64decode(message["data"], validate=True))
        assert len(pieces[-1]) <= PIECE, len(pieces[-1])
        if message.get("last"):
            data = b"".join(self.arriving.pop(message["stream"]))
            assert hashlib.sha256(data).hexdigest() == message["sha256"], message
            self.streams[message["stream"]] = data
        return self.read(deadline - time.monotonic())

    def read_keys(self) -> None:
        last = False
        while not last:
            message = self.read()
            assert message is not None and message["type"] == "keys", message
            self.keys |= {
                stated["key"]: stated["package"] for stated in message["keys"]
            }
            self.key_lines += 1
            last = message["last"]

    def until(self, match, timeout: float = 30) -> dict:
        deadline = time.monotonic() + timeout
        while (message := self.read(deadline - time.monotonic())) is not None:
            if match(message):
                return message
        raise AssertionError("no matching message")

    def drain(self, seconds: float) -> list[dict]:
        messages = []
        while (message := self.read(seconds)) is not None:
            messages.append(message)
        return messages

    def ends(self, seconds: float) -> bool:
        try:
            self.drain(seconds)
        except EOFError:
            return True
        return False

    def write(self, message: dict) -> None:
        self.send(json.dumps(message, ensure_ascii=False).encode() + b"\n")

    def run(self, id: str, **request: object) -> dict:
        self.write({"id": id} | request)
        return self.until(lambda m: m["type"] == "result" and m["id"] == id)

    def ask(self, id: str, **request: object) -> dict:
        self.write({"id": id} | request)
        return self.until(lambda m: is_answer(m) and m["id"] == id)

    def rows(self, id: str, after: dict, limit: int = 1000) -> list[dict]:
        answer = self.ask(id, type="read", after=after, limit=limit)
        assert "rows" in answer, answer
        return answer["rows"]

    def new_row(self, table: str, after: int, timeout: float = 30) -> dict:
        return self.until(
            lambda m: m["type"] == "row" and m["table"] == table and m["id"] > after,
            timeout,
        )

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self.conn.shutdown(socket.SHUT_RDWR)
        self.conn.close()


class Host:
    def __init__(self) -> None:
        self.server = socket.create_server(("127.0.0.1", 0))
        port = self.server.getsockname()[1]
        self.address = f"localabstract:puppetroid-{secrets.token_hex(16)}"
        adb("reverse", self.address, f"tcp:{port}")

    def accept(self, timeout: float, silent: bool = False) -> Peer | None:
        self.server.settimeout(timeout)
        try:
            conn, _ = self.server.accept()
        except TimeoutError:
            return None
        return Peer(conn, silent)

    def broadcast(self, token: str) -> None:
        extras = CONTRACT["start"]["extras"] | {
            "token": token,
            "address": self.address,
        }
        shell(
            f"am broadcast -n {RECEIVER} "
            + " ".join(f"--es {name} {value}" for name, value in extras.items())
        )

    def connect(self, silent: bool = False) -> tuple[Peer, dict]:
        token = secrets.token_hex(16)
        self.broadcast(token)
        peer = self.accept(30, silent)
        assert peer is not None, "companion did not connect"
        hello = peer.read()
        assert hello is not None
        assert hello["type"] == "hello", hello
        assert hello["token"] == token, hello
        assert hello["version"] == example("companion", "hello")["version"], hello
        assert isinstance(hello["session"], str) and hello["session"], hello
        assert hello["dropped"] == 0, hello
        peer.read_keys()
        return peer, hello


def call_state() -> int:
    registry = shell("dumpsys telephony.registry")
    return int(registry.split("mCallState=", 1)[1].split()[0])


def wait_for_call_state(state: int, timeout: float = 30) -> float:
    started = time.monotonic()
    while call_state() != state:
        assert time.monotonic() - started < timeout, call_state()
        time.sleep(0.5)
    return time.monotonic() - started


def call_line(state: str) -> Callable[[dict], bool]:
    return lambda message: message["type"] == "call" and message["state"] == state


def ring(peer: "Peer") -> str:
    adb("emu", "gsm", "call", CALLER)
    ringing = peer.until(call_line("ringing"))
    assert ringing["number"] == CALLER, ringing
    return ringing["call"]


def pick_up(peer: "Peer", id: str, call: str) -> None:
    result = peer.run(id, type="answer", call=call)
    assert result == {"type": "result", "id": id, "outcome": "executed"}, result
    active = peer.until(call_line("active"))
    assert (active["call"], active["number"]) == (call, CALLER), active
    assert call_state() == OFF_HOOK, call_state()


def hang_up(peer: "Peer", id: str, call: str) -> None:
    result = peer.run(id, type="end", call=call)
    assert result == {"type": "result", "id": id, "outcome": "executed"}, result
    peer.until(call_line("ended"))
    wait_for_call_state(IDLE)
    # Android plays a tone after a call and keeps its audio mode until the tone is over.
    time.sleep(SETTLED + 1)


def voip(do: str, *extras: str) -> None:
    shell(f"am start -n {TEST_APP}/.Voip --es do {do} {' '.join(extras)}")


def told(peer: "Peer", state: str, **fields: Any) -> dict:
    line = peer.until(lambda m: m["type"] == "call")
    assert line["state"] == state and fields.items() <= line.items(), (state, line)
    return line


def calls_told(messages: list[dict]) -> list[tuple[str, str]]:
    return [(m["call"], m["state"]) for m in messages if m["type"] == "call"]


def telecom_calls() -> list[str]:
    calls = shell("dumpsys telecom | grep -oE 'TC@[0-9]+, state=[A-Z_]+' || true")
    return sorted(line.split("state=")[1] for line in set(calls.splitlines()))


def held_by_an_app(peer: "Peer", call: str) -> str:
    voip("ring")
    ringing = told(peer, "ringing", **APPS)
    voip("answer")
    active = told(peer, "active", **APPS)
    assert active["call"] == ringing["call"], (ringing, active)
    told(peer, "held", call=call, explained=True)
    return active["call"]


def append(peer: "Peer", stream: str, data: bytes) -> None:
    encoded = base64.b64encode(data).decode()
    peer.write({"type": "piece", "stream": stream, "data": encoded, "last": False})


def put(peer: "Peer", id: str, stream: str, data: bytes) -> dict:
    cuts = [data[at : at + PIECE] for at in range(0, len(data), PIECE)]
    for cut in cuts[:-1]:
        append(peer, stream, cut)
    encoded = base64.b64encode(cuts[-1]).decode()
    return peer.ask(id, type="piece", stream=stream, data=encoded, last=True)


def share(peer: "Peer", id: str, shortcut: str, *streams: str, **asked: str) -> dict:
    listed = CONTRACT["share"]
    share = listed["extras"]["share"] | {
        "shortcut": shortcut,
        "files": [
            {"stream": stream, "name": SHARED_NAME, "mime": "image/png"}
            for stream in streams
        ],
    }
    share = shlex.quote(json.dumps(share | asked))
    shell(f"am start -n {listed['component']} --es id {id} --es share {share}")
    return peer.until(lambda m: m["type"] == "shared" and m["id"] == id)


def shown_by_the_app(count: int) -> str:
    deadline = time.monotonic() + 30
    while True:
        logged = shell(f"logcat -d -v raw -s {TEST_TAG}:I | grep '^shared: ' || true")
        shares = logged.splitlines()
        if len(shares) == count:
            return shares[-1].removeprefix("shared: ")
        assert time.monotonic() < deadline, (count, shares)
        time.sleep(0.2)


def fetched(stream: str) -> int:
    return SENT.count({"type": "fetched", "stream": stream})


def shares(host: "Host", peer: "Peer") -> "Peer":
    picture = jpeg(1 << 20)
    digests = [hashlib.sha256(data).hexdigest() for data in (picture, b"hi!")]
    described = [
        f"{SHARED_NAME} {size} image/png {digest}"
        for size, digest in zip((len(picture), 3), digests, strict=True)
    ]

    say("the companion answers the last piece with what it holds of the file")
    stored = put(peer, "f1", "large", picture)
    whole = {"size": len(picture), "sha256": digests[0]}
    assert stored == {"type": "stored", "id": "f1"} | whole, stored
    assert put(peer, "f10", "small", b"hi!")["sha256"] == digests[1]
    stored = put(peer, "f11", "none/such", b"hi!")
    assert stored["reason"] == "FileNotFoundException", stored

    say("the app gets every share, also one that differs from the last in its file")
    executed = {"type": "shared", "outcome": "executed"}
    for n, streams in enumerate((["large"], ["small"], ["large", "small"]), 1):
        shared = share(peer, f"h{n}", SHORTCUT, *streams)
        assert shared == executed | {"id": f"h{n}"}, shared
        files = " ".join(
            described[0] if stream == "large" else described[1] for stream in streams
        )
        assert shown_by_the_app(n) == f"{SHORTCUT} {files}", shown_by_the_app(n)
    peer.drain(1)
    assert (fetched("large"), fetched("small")) == (1, 1), SENT

    say("a file that the app only begins to read is not fetched")
    put(peer, "f12", "peeked", picture)
    assert share(peer, "h8", PEEKS, "peeked") == executed | {"id": "h8"}
    assert shown_by_the_app(4) == PEEKS, shown_by_the_app(4)
    peer.drain(1)
    assert fetched("peeked") == 0, SENT
    peer.write({"type": "clear", "streams": ["peeked"]})

    say("a share that cannot start names its reason")
    shared = share(peer, "h4", SHORTCUT, "half")
    assert (shared["outcome"], shared["reason"]) == ("failed", "lost"), shared
    shared = share(peer, "h5", SHORTCUT, "small", component=f"{TEST_APP}/.None")
    assert shared["reason"] == "rejected", shared
    assert shared["detail"] == "ActivityNotFoundException", shared

    say("a share runs neither on a phone that sleeps nor behind the keyguard")
    shell("input keyevent SLEEP")
    time.sleep(2)
    assert share(peer, "h6", SHORTCUT, "small")["reason"] == "asleep"
    shell("input keyevent WAKEUP")
    shell("locksettings set-pin 1234")
    shell("input keyevent SLEEP")
    time.sleep(6)
    shell("input keyevent WAKEUP")
    time.sleep(2)
    assert share(peer, "h7", SHORTCUT, "small")["reason"] == "locked"
    shell("input text 1234; input keyevent ENTER")
    time.sleep(2)
    shell("locksettings clear --old 1234")

    say("an app that opens a file after clear finds none, and an open one reads on")
    for n, (kind, shown) in enumerate(
        ((LATE_OPENS, "FileNotFoundException"), (LATE_READS, digests[0])), 5
    ):
        put(peer, f"g{n}", f"late{n}", picture)
        assert share(peer, f"i{n}", kind, f"late{n}")["outcome"] == "executed"
        time.sleep(1)
        peer.write({"type": "clear", "streams": [f"late{n}"]})
        assert shown_by_the_app(n).endswith(shown), shown_by_the_app(n)
    assert held_files() == ["large", "small"], held_files()

    say("an app gets nothing of a withdrawn file, whether it opened the file or not")
    for n, (kind, shown) in enumerate(
        ((LATE_OPENS, "FileNotFoundException"), (LATE_READS, "IOException")), 7
    ):
        put(peer, f"g{n}", f"late{n}", picture)
        assert share(peer, f"i{n}", kind, f"late{n}")["outcome"] == "executed"
        time.sleep(1)
        withdrawn = peer.ask(f"w{n}", type="withdraw")
        assert withdrawn["type"] == "withdrawn", withdrawn
        assert f"late{n}" in withdrawn["streams"], withdrawn
        assert shown_by_the_app(n).endswith(shown), shown_by_the_app(n)
        assert fetched(f"late{n}") == 0, SENT
    assert share(peer, "h9", SHORTCUT, "late8")["reason"] == "lost"
    assert peer.ask("w9", type="withdraw")["streams"] == []
    assert held_files() == [], held_files()
    for stream, data in (("large", picture), ("small", b"hi!")):
        put(peer, f"again-{stream}", stream, data)

    peer.write({"type": "clear", "streams": ["large", "small", "none"]})
    time.sleep(1)
    assert held_files() == [], held_files()

    say("the files go with the link, and with the process")
    append(peer, "half", b"hi!")
    put(peer, "f20", "whole", b"hi!")
    assert held_files() == ["half", "whole"], held_files()
    peer.close()
    time.sleep(1)
    assert held_files() == [], held_files()
    peer, _ = host.connect()
    return peer


def held_files() -> list[str]:
    return shell(f"su 0 ls /data/data/{COMPANION}/cache/files").split()


def without_dialer_role(peer: Peer) -> None:
    say("without the dialer role a call reaches no line")
    adb("emu", "gsm", "call", CALLER)
    wait_for_call_state(RINGING)
    assert not [m for m in peer.drain(3) if m["type"] == "call"]
    adb("emu", "gsm", "cancel", CALLER)
    wait_for_call_state(IDLE)
    # Telecom keeps the dialer of the last call bound for 2 s after the call.
    time.sleep(5)


def with_the_dialer_role(host: "Host") -> "Peer":
    shell(f"cmd role add-role-holder --user 0 {DIALER} {COMPANION}")
    holders = shell(f"cmd role get-role-holders --user 0 {DIALER}").strip()
    assert holders == COMPANION, holders
    peer, _ = host.connect()
    assert peer.until(lambda m: m["type"] == "calls")["calls"] == []
    return peer


def call_compatibility(api: int) -> None:
    from puppetroid.adb import Adb
    from puppetroid.reconcile import read_dialers

    phone = Adb("phone", os.environ["ANDROID_SERIAL"])
    assert int(shell("getprop ro.build.version.sdk")) == api
    host = Host()
    peer, _ = host.connect()
    say(f"API {api} delivers a chat notification")
    shell(f"am broadcast --include-stopped-packages -n {TEST_APP}/.Chat")
    chat = peer.until(is_test_post)
    assert chat["messages"][-1]["text"] == "알겠어요", chat
    shortcut = (None, None) if api == 30 else (SHORTCUT, "친구")
    assert (chat["shortcut_id"], chat["shortcut_label"]) == shortcut, chat

    original = read_dialers(phone)
    assert original == {shell("telecom get-default-dialer").strip()}
    assert COMPANION not in original
    without_dialer_role(peer)

    shell(f"cmd role add-role-holder --user 0 {DIALER} {COMPANION}")
    assert read_dialers(phone) == {COMPANION}
    peer, _ = host.connect()
    assert peer.until(lambda m: m["type"] == "calls")["calls"] == []
    call = ring(peer)
    pick_up(peer, "answer", call)

    say(f"API {api} keeps the phone call on hold while the app call is active")
    theirs = held_by_an_app(peer, call)
    during = calls_told(peer.drain(SETTLED + 1))
    assert (call, "active") not in during, during
    assert telecom_calls() == ["ACTIVE", "ON_HOLD"], telecom_calls()

    voip("end")
    ended = peer.until(lambda m: m["type"] == "call" and m["call"] in (theirs, call))
    assert (ended["call"], ended["state"]) == (theirs, "ended"), ended
    after = peer.drain(2 * SETTLED + 1)
    states = [m["state"] for m in after if m.get("call") == call]
    say(f"API {api} reported {states} for the phone call after the app call ended")
    if api == 30:
        assert states == ["held"], after
        assert telecom_calls() == ["ON_HOLD"], telecom_calls()
    else:
        assert states == ["held", "active"], after
        assert telecom_calls() == ["ACTIVE"], telecom_calls()
    hang_up(peer, "end", call)

    shell(f"cmd role remove-role-holder --user 0 {DIALER} {COMPANION}")
    assert read_dialers(phone) == original
    peer, _ = host.connect()
    without_dialer_role(peer)


def calls_beside_an_answered_one(host: "Host", peer: "Peer") -> "Peer":
    say("a call that goes out beside an answered one is told before it is active")
    call = ring(peer)
    pick_up(peer, "b1", call)
    shell(f"am start -a android.intent.action.CALL -d tel:{DIALED}")
    dialing = told(peer, "dialing", number=DIALED, dialed=True, app=False)
    held = told(peer, "held", call=call, explained=True)
    assert {k: held[k] for k in OWN} == OWN, held
    told(peer, "active", call=dialing["call"], dialed=True)

    say("a new link lists a call on hold and says that a call explains it")
    peer, _ = host.connect()
    listed = peer.until(lambda m: m["type"] == "calls")["calls"]
    described = {"number": CALLER, "state": "held", "explained": True, "answered": True}
    assert listed == [
        {"call": call} | OWN | described,
        {"call": dialing["call"], "state": "active", "number": DIALED, "app": False}
        | {"dialed": True, "answered": False},
    ], listed

    say("Android takes the answered call off hold after a dialed one")
    shell(f"input keyevent {ENDCALL}")
    told(peer, "ended", call=dialing["call"], dialed=True)
    told(peer, "held", call=call, explained=False)
    told(peer, "active", call=call)

    say("a call of a phone account without a SIM is told as the call of an app")
    voip("register")
    time.sleep(1)
    shell(f"telecom set-phone-account-enabled {SECOND_ACCOUNT}")
    voip("ring_second")
    second = told(peer, "ringing", **APPS | {"number": SECOND})["call"]
    assert calls_told(peer.drain(3)) == []
    shell(f"input keyevent {CALL}")
    told(peer, "active", call=second)
    told(peer, "held", call=call, explained=True)
    result = peer.run("b9", type="end", call=second)
    assert (result["outcome"], result["reason"]) == ("failed", "call of an app"), result
    voip("end")
    told(peer, "ended", call=second)
    told(peer, "held", call=call, explained=False)
    told(peer, "active", call=call)

    say("the call of an app is told, and no answer and no end reaches it")
    voip("ring")
    theirs = told(peer, "ringing", **APPS)["call"]
    result = peer.run("b2", type="answer", call=theirs)
    assert (result["outcome"], result["reason"]) == ("failed", "call of an app"), result
    voip("answer")
    told(peer, "active", call=theirs, **APPS)
    told(peer, "held", call=call, explained=True)
    unlisted = told(peer, "active", **APPS)["call"]
    result = peer.run("b3", type="end", call=theirs)
    assert (result["outcome"], result["reason"]) == ("failed", "call of an app"), result
    assert telecom_calls() == ["ACTIVE", "ON_HOLD"], telecom_calls()

    say("the companion takes the answered call off hold 2 s after the call of an app")
    voip("end")
    told(peer, "ended", call=theirs, cause="other", **APPS)
    told(peer, "held", call=call, explained=False)
    over = time.monotonic()
    told(peer, "active", call=call)
    took = time.monotonic() - over
    say(f"the answered call was active {took:.2f} s after the call of an app")
    assert SETTLED - 0.1 <= took <= SETTLED + 2, took
    told(peer, "ended", call=unlisted, **APPS)

    say("a voice that plays explains a hold, and an audio mode does not")
    theirs = held_by_an_app(peer, call)
    unlisted = told(peer, "active", **APPS)["call"]
    voip("play")
    time.sleep(1)
    voip("end")
    told(peer, "ended", call=theirs)
    time.sleep(SETTLED + 2)
    assert calls_told(peer.drain(1)) == []
    voip("stop")
    told(peer, "held", call=call, explained=False)
    told(peer, "active", call=call)
    told(peer, "ended", call=unlisted)

    say("a call of an app that hides is spared when it comes before the 2 s are over")
    theirs = held_by_an_app(peer, call)
    told(peer, "active", **APPS)
    voip("end")
    told(peer, "ended", call=theirs)
    told(peer, "held", call=call, explained=False)
    voip("ring_hidden")
    time.sleep(0.4)
    voip("answer")
    later = calls_told(peer.drain(2 * SETTLED + 1))
    assert (call, "active") not in later, later
    assert telecom_calls() == ["ACTIVE", "ON_HOLD"], telecom_calls()
    hang_up(peer, "b4", call)
    voip("end")
    peer.drain(SETTLED)

    say("the companion leaves a hold alone after the call of an app that hides")
    call = ring(peer)
    pick_up(peer, "b5", call)
    voip("ring_hidden")
    assert calls_told(peer.drain(1)) == []
    voip("answer")
    told(peer, "held", call=call, explained=False)
    unlisted = told(peer, "active", **APPS)["call"]
    voip("end")
    assert calls_told(peer.drain(2 * SETTLED + 1)) == []
    assert telecom_calls() == ["ON_HOLD"], telecom_calls()
    hang_up(peer, "b6", call)
    peer.drain(1)

    say("a call of an app that uses no Telecom is told while the answered one goes on")
    call = ring(peer)
    pick_up(peer, "b7", call)
    voip("talk")
    unlisted = told(peer, "active", **APPS)["call"]
    assert calls_told(peer.drain(1)) == []
    voip("hush")
    told(peer, "ended", call=unlisted, **APPS)

    say("the tone of Android after a call is no call of an app")
    adb("emu", "gsm", "cancel", CALLER)
    told(peer, "ended", call=call)
    assert calls_told(peer.drain(2 * SETTLED)) == []

    say("a voice that goes on 2 s after a call is one")
    call = ring(peer)
    pick_up(peer, "b8", call)
    voip("play", "--ei after 1000")
    adb("emu", "gsm", "cancel", CALLER)
    told(peer, "ended", call=call)
    over = time.monotonic()
    unlisted = told(peer, "active", **APPS)["call"]
    took = time.monotonic() - over
    assert SETTLED - 0.1 <= took <= SETTLED + 1, took
    voip("stop")
    told(peer, "ended", call=unlisted)
    return peer


def place(peer: "Peer", id: str) -> tuple[dict, float]:
    started = time.monotonic()
    peer.write({"id": id, "type": "dial", "number": DIALED, "request": REQUEST})
    result, dialing, took = None, None, 0.0
    while result is None or dialing is None:
        message = peer.read()
        assert message is not None, (result, dialing)
        if message["type"] == "result" and message["id"] == id:
            result = message
        elif call_line("dialing")(message):
            dialing, took = message, time.monotonic() - started
    assert result == {"type": "result", "id": id, "outcome": "executed"}, result
    assert NAMED.items() <= dialing.items(), dialing
    return dialing, took


def refused(peer: "Peer", id: str, reason: str, **given: str) -> None:
    asked = {"number": DIALED, "request": REQUEST} | given
    result = peer.run(id, type="dial", **asked)
    assert (result["outcome"], result["reason"]) == ("failed", reason), result


def dials_over(account: str) -> None:
    shell(f"telecom set-user-selected-outgoing-phone-account {account}")
    chosen = shell("dumpsys telecom | grep -m1 defaultOutgoing:")
    assert account.split("/")[0] in chosen, chosen


def a_dial_over_the_sim(peer: "Peer") -> None:
    say("a dial goes out over the SIM when an account without one is the default")
    voip("register", "--esal schemes tel")
    time.sleep(1)
    shell(f"telecom set-phone-account-enabled {SECOND_ACCOUNT}")
    dials_over(SECOND_ACCOUNT)
    dialing, _ = place(peer, "s1")
    end(peer, "s1e", dialing["call"])

    say("with two SIMs a dial takes the default one, and is refused without one")
    shell(f"telecom register-sim-phone-account {SECOND_SIM} second {SECOND}")
    shell(f"telecom set-phone-account-enabled {SECOND_SIM}")
    refused(peer, "s2", "no default SIM for calls")
    assert telecom_calls() == [], telecom_calls()
    dials_over(SIM)
    dialing, _ = place(peer, "s3")
    end(peer, "s3e", dialing["call"])
    for account in (SECOND_ACCOUNT, SECOND_SIM):
        shell(f"telecom unregister-phone-account {account}")


def a_dialed_call(host: "Host", peer: "Peer") -> "Peer":
    say("the companion dials no emergency number and no code of the carrier")
    refused(peer, "d1", "emergency number", number="112")
    refused(peer, "d2", "emergency number", number="911")
    refused(peer, "d3", "not a number", number="*21*5550100#")
    refused(peer, "d4", "not a number", number="#31#5550100")
    refused(peer, "d5", "not a request", request="table-1")
    assert telecom_calls() == [], telecom_calls()

    say("the companion dials nothing beside a call")
    ring(peer)
    refused(peer, "d6", "busy")
    adb("emu", "gsm", "cancel", CALLER)
    peer.until(call_line("ended"))
    wait_for_call_state(IDLE)

    say("a call that the companion dials carries the request in each of its lines")
    dialing, after = place(peer, "d7")
    assert telecom_calls() in (["CONNECTING"], ["DIALING"], ["ACTIVE"])
    result = peer.run("d7e", type="end", call=dialing["call"])
    assert result["outcome"] == "executed", result
    ended = told_of(peer, dialing["call"], "ended")
    assert NAMED.items() <= ended.items() and ended["cause"] == "host", ended
    wait_for_call_state(IDLE)
    time.sleep(SETTLED + 1)
    say(f"the call was told {after:.3f} s after the dial")

    dialing, _ = place(peer, "d12")
    active = told_of(peer, dialing["call"], "active")
    assert NAMED.items() <= active.items(), active
    console = adb("emu", "gsm", "list").replace("\r", "").strip()
    say(f"Telecom has {telecom_calls()}, and the console lists: {console!r}")

    say("a new link lists the dialed call with its request")
    peer, _ = host.connect()
    listed = peer.until(lambda m: m["type"] == "calls")["calls"]
    assert listed == [
        {"call": dialing["call"], "state": "active", "answered": False} | NAMED
    ], listed

    say("a call that another app dials has no request, blocks a dial, and is ended")
    end(peer, "d12e", dialing["call"])
    voip("dial", f"--es number {DIALED}")
    unnamed = told(peer, "dialing", number=DIALED, dialed=True, app=False)
    assert "request" not in unnamed, unnamed
    refused(peer, "d13", "busy")
    end(peer, "d13e", unnamed["call"])

    a_dial_over_the_sim(peer)

    say(
        "a dialed call ends after the grace time, and a host that never pings is no link"
    )
    dialing, _ = place(peer, "d14")
    wait_for_call_state(OFF_HOOK)
    peer.close()
    closed = time.monotonic()
    time.sleep(1)
    assert "*walarm*:puppetroid" in shell("dumpsys alarm"), "no alarm wakes the phone"
    time.sleep(GRACE / 3)
    mute, _ = host.connect(silent=True)
    assert mute.ends(SILENCE + 5), "the companion kept a link that brought no line"
    wait_for_call_state(IDLE, GRACE + 15)
    took = time.monotonic() - closed
    say(f"the companion ended the dialed call {took:.1f} s after the link closed")
    assert GRACE - 2 <= took <= GRACE + 5, took
    peer, _ = host.connect()
    ended = peer.until(call_line("ended"))
    assert (ended["call"], ended["cause"]) == (dialing["call"], "link"), ended
    assert peer.until(lambda m: m["type"] == "calls")["calls"] == []
    return peer


def ends_right_after_the_dial(peer: "Peer") -> None:
    say("an end right after a call showed leaves the modem without a call")
    for number in range(QUICK_ENDS):
        dialing, _ = place(peer, f"q{number}")
        time.sleep(number * 0.05)
        end(peer, f"q{number}e", dialing["call"])
        assert (telecom_calls(), call_state()) == ([], IDLE), (number, call_state())


def the_first_call_after_a_dial(peer: "Peer") -> None:
    say("the first call that goes out after a dial has its request, and no second")
    took_without_a_call(peer, "l1", LATE)
    voip_dials_again(SECOND)
    named = peer.until(call_line("dialing"))
    assert (named["request"], named["number"]) == (LATE, SECOND), named
    end(peer, "l2", named["call"])
    voip("dial", f"--es number {DIALED}")
    unnamed = peer.until(call_line("dialing"))
    assert "request" not in unnamed, unnamed
    end(peer, "l3", unnamed["call"])


def only_adb_starts_the_test_calls() -> None:
    say("only adb starts the activity of the test app that places a call")
    activity = shell(f"cmd package resolve-activity -n {TEST_APP}/.Voip")
    assert "permission=android.permission.DUMP" in activity, activity
    shell(f"pm grant {TEST_APP} android.permission.CALL_PHONE")


def end(peer: "Peer", id: str, call: str) -> None:
    result = peer.run(id, type="end", call=call)
    assert result == {"type": "result", "id": id, "outcome": "executed"}, result
    told_of(peer, call, "ended")
    wait_for_call_state(IDLE)
    time.sleep(SETTLED + 1)


def took_without_a_call(peer: "Peer", id: str, request: str) -> None:
    # Android takes the dial of a user with this restriction, shows a dialog, and places no call.
    shell("su 0 pm set-user-restriction no_outgoing_calls 1")
    result = peer.run(id, type="dial", number=DIALED, request=request)
    assert result["outcome"] == "executed", result


def voip_dials_again(number: str, before: str = "true") -> None:
    shell(
        f"{before}; su 0 pm set-user-restriction no_outgoing_calls 0; "
        f"input keyevent {BACK}; "
        f"am start -n {TEST_APP}/.Voip --es do dial --es number {number}"
    )


def kill_the_companion() -> str:
    return f"su 0 kill -9 $(pidof {COMPANION})"


def a_call_that_the_companion_lost(host: "Host", peer: "Peer", call: str) -> "Peer":
    shell(kill_the_companion())
    peer, _ = host.connect()
    started = time.monotonic()
    listed = peer.until(lambda m: m["type"] == "calls")["calls"]
    assert call not in [listed_call["call"] for listed_call in listed], listed
    say(f"after its restart the companion lists {len(listed)} calls")
    if listed:
        end(peer, "r2", listed[0]["call"])
        return peer
    refused(peer, "r1", "busy")
    wait_for_call_state(IDLE, 2 * LOOKS_FOR_A_LOST_CALL)
    say(f"the lost call was over {time.monotonic() - started:.1f} s after the link")
    time.sleep(SETTLED + 1)
    return peer


def a_companion_that_started_again(host: "Host", session: str) -> None:
    peer, _ = host.connect()
    say("a companion that lost an answered call ends it")
    call = ring(peer)
    pick_up(peer, "r0", call)
    peer = a_call_that_the_companion_lost(host, peer, call)

    say("a companion that lost a dialed call ends it")
    dialing, _ = place(peer, "r3")
    told_of(peer, dialing["call"], "active")
    peer = a_call_that_the_companion_lost(host, peer, dialing["call"])

    say("a companion that starts without a link counts the grace time from its start")
    took_without_a_call(peer, "r4", EARLY)
    peer.close()
    voip_dials_again(DIALED, kill_the_companion())
    started = time.monotonic()
    wait_for_call_state(OFF_HOOK)
    wait_for_call_state(IDLE, GRACE + 15)
    took = time.monotonic() - started
    say(f"a companion without a link ended its call {took:.1f} s after its start")
    assert GRACE - 5 <= took <= GRACE + 5, took
    peer, hello = host.connect()
    assert hello["session"] != session, hello
    ended = peer.until(call_line("ended"))
    assert "request" not in ended and ended["cause"] == "link", ended
    assert peer.until(lambda m: m["type"] == "calls")["calls"] == []


def told_of(peer: "Peer", call: str, state: str) -> dict:
    return peer.until(lambda m: call_line(state)(m) and m["call"] == call)


def a_call_beside_files(peer: "Peer") -> None:
    say("the lines of a call pass the files that wait for the link")
    size = 16 << 20
    peer.write({"type": "limits", "file": size, "total": 4 * size})
    peer.run("f1", type="act", key="0|none", action=0)
    peer.rate = 2 << 20
    post_pictures(size - 1)
    deadline = time.monotonic() + 30
    while not peer.arriving:
        assert time.monotonic() < deadline, "no file is on its way beside the call"
        peer.read(0.1)
    before = peer.got
    call = ring(peer)
    say(f"{peer.got - before} bytes came between the ring and its line")
    assert peer.arriving, "the file was through before the call"
    result = peer.run("f2", type="end", call=call)
    assert result["outcome"] == "executed", result
    assert peer.arriving, "the file was through before the result of the end"
    peer.rate = None
    posted = peer.until(is_picture)
    (whole,) = pictures(posted)
    assert whole["state"] == "ready", whole
    assert peer.streams[whole["id"]] == jpeg(size - 1)
    peer.write({"type": "ack", "seq": posted["seq"]})
    peer.write(example("owner", "limits"))
    wait_for_call_state(IDLE)
    time.sleep(SETTLED + 1)


def read_part(peer: "Peer", id: str, part: int, size: int) -> bytes:
    data = b""
    while True:
        answer = peer.ask(f"{id}-{len(data)}", type="part", part=part, offset=len(data))
        assert answer.get("size") == size, answer
        data += peer.streams.pop(answer["id"])
        if len(data) == size:
            return data


def insert_sms(text: str) -> None:
    shell(
        f"content insert --uri content://sms/inbox --bind address:s:{SENDER}"
        f" --bind body:s:'{text}'"
    )


def insert_row(box: int) -> None:
    shell(
        f"content insert --uri content://mms --bind msg_box:i:{box} --bind m_type:i:132"
        f" --bind date:l:{int(time.time())} --bind thread_id:l:1"
    )


def insert_address(row: int, type: int) -> None:
    shell(
        f"content insert --uri content://mms/{row}/addr --bind address:s:{SENDER}"
        f" --bind type:i:{type} --bind charset:i:106"
    )


def insert_sender(row: int) -> None:
    insert_address(row, 137)


def insert_text(row: int, text: str) -> None:
    shell(
        f"content insert --uri content://mms/{row}/part --bind seq:i:0"
        f" --bind ct:s:text/plain --bind text:s:{text}"
    )


def insert_mms(row: int, box: int, pictures: list[bytes]) -> list[int]:
    part = f"content://mms/{row}/part"
    for name in range(len(pictures)):
        shell(
            f"content insert --uri {part} --bind seq:i:{name} --bind ct:s:image/jpeg"
            f" --bind name:s:{name}.jpg --bind cl:s:{name}.jpg"
        )
    listed = shell(f"content query --uri {part} --projection _id --sort seq")
    ids = [int(line.split("_id=")[1]) for line in listed.splitlines()]
    for id, data in zip(ids, pictures, strict=True):
        subprocess.run(
            ["adb", "shell", f"content write --uri content://mms/part/{id}"],
            check=True,
            input=data,
        )
    insert_sender(row)
    insert_row(box)
    return ids


class Mmsc:
    def __init__(self) -> None:
        self.got: list[bytes] = []
        self.status = 200
        self.answer = MMS_ACCEPTED
        self.open = threading.Event()
        self.open.set()
        mmsc = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                mmsc.got.append(self.rfile.read(int(self.headers["Content-Length"])))
                mmsc.open.wait()
                self.send_response(mmsc.status)
                self.send_header("Content-Length", str(len(mmsc.answer)))
                self.end_headers()
                self.wfile.write(mmsc.answer)

            def log_message(self, format: str, *args: Any) -> None:
                pass

        server = ThreadingHTTPServer(("0.0.0.0", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        # `content` takes no value with a colon, so the MMSC is a proxy, not a URL.
        shell(
            "su 0 content update --uri content://telephony/carriers"
            f" --bind mmsproxy:s:10.0.2.2 --bind mmsport:s:{server.server_address[1]}"
            " --where \"numeric='310260'\""
        )


def carrier(**values: int | bool) -> None:
    for key, value in values.items():
        wanted = str(value).lower()
        shell(f"su 0 cmd phone cc set-value {key} {wanted}")
        deadline = time.monotonic() + 10
        while shell(f"su 0 cmd phone cc get-value {key}").split()[-1] != wanted:
            assert time.monotonic() < deadline, key
            time.sleep(0.1)


def is_answer(message: dict) -> bool:
    return message["type"] in ("rows", "sent", "part", "stored", "withdrawn")


def is_test_post(message: dict) -> bool:
    return message["type"] == "posted" and message["package"] == TEST_APP


def is_chat(message: dict) -> bool:
    return is_test_post(message) and message["shortcut_id"] == SHORTCUT


def is_picture(message: dict) -> bool:
    if not is_test_post(message):
        return False
    return [entry["text"] for entry in message["messages"]][:1] == ["사진 보낼게요"]


def picture_after(seq: int) -> Callable[[dict], bool]:
    return lambda message: is_picture(message) and message["seq"] > seq


def post_pictures(*names: str | int) -> None:
    pictures = ",".join(map(str, names))
    shell(
        f"am broadcast --include-stopped-packages -n {TEST_APP}/.Picture"
        f" --es pictures {pictures}"
    )


def pictures(posted: dict) -> list[dict]:
    return [message["media"] for message in posted["messages"][1:]]


def test_app_log() -> list[str]:
    return adb("logcat", "-d", "-v", "raw", "-s", "PuppetroidTestApp:I").splitlines()


def wait_for_log(line: str) -> None:
    deadline = time.monotonic() + 30
    while line not in test_app_log():
        assert time.monotonic() < deadline, test_app_log()
        time.sleep(1)


def notifications() -> None:
    host = Host()

    say("a broadcast connects the companion, which says hello with the token")
    peer, hello = host.connect()
    session = hello["session"]

    say("a Korean notification of the test app arrives as posted")
    shell(f"am broadcast --include-stopped-packages -n {TEST_APP}/.Post")
    posted = peer.until(is_test_post)
    assert posted["title"] == f"{TITLE}: 친구", posted
    assert posted["extras"]["android.conversationTitle"] == TITLE, posted
    assert posted["text"] == TEXT, posted
    assert posted["messages"][-1]["text"] == TEXT, posted
    assert posted["messages"][-1]["sender"] == "친구", posted
    assert posted["actions"] == [{"index": 0, "title": "답장", "inputs": ["reply"]}], (
        posted
    )
    assert posted["extras"]["android.title"] == posted["title"], posted
    assert isinstance(posted["seq"], int), posted

    say("a Korean reply reaches the test app")
    peer.write(
        {
            "type": "reply",
            "id": "r1",
            "key": posted["key"],
            "action": 0,
            "text": REPLY,
        }
    )
    result = peer.until(lambda m: m["type"] == "result")
    assert result == {"type": "result", "id": "r1", "outcome": "executed"}, result
    wait_for_log(f"reply: {REPLY}")

    say("a reply to an unknown key fails")
    peer.write({"type": "reply", "id": "r2", "key": "0|none", "action": 0, "text": "x"})
    result = peer.until(lambda m: m["type"] == "result")
    assert result["id"] == "r2" and result["outcome"] == "failed", result
    assert result["reason"], result

    say("a host that rejects the token closes, and the companion does not retry")
    expected = secrets.token_hex(16)
    peer.silent = True
    host.broadcast(secrets.token_hex(16))
    rejected = host.accept(30)
    assert rejected is not None
    assert peer.ends(2), "the broadcast left the old link open"
    hello = rejected.read()
    assert hello is not None and hello["token"] != expected, hello
    rejected.close()
    assert host.accept(5) is None, "companion reconnected on its own"

    say("a new broadcast sends the unacknowledged notifications again")
    peer, hello = host.connect()
    assert hello["session"] == session, hello
    again = peer.until(is_test_post)
    assert again["seq"] == posted["seq"], again

    say("an acknowledged notification is not sent again")
    peer.write({"type": "ack", "seq": posted["seq"]})
    peer.write({"type": "reply", "id": "r3", "key": "0|none", "action": 0, "text": "x"})
    peer.until(lambda m: m["type"] == "result" and m["id"] == "r3")
    peer, hello = host.connect()
    resent = [m for m in peer.drain(5) if m["type"] == "posted"]
    assert all(m["seq"] > posted["seq"] for m in resent), resent

    say("a new link states the key and the package of an acknowledged notification")
    assert peer.keys[posted["key"]] == TEST_APP, peer.keys

    say("a broadcast from an app without DUMP does not reach the companion")
    shell(
        f"am broadcast --include-stopped-packages -n {TEST_APP}/.Intrude "
        f"--es token {secrets.token_hex(16)} --es address {host.address}"
    )
    assert host.accept(5) is None, "an app without DUMP connected the companion"
    assert "intruder sent" in test_app_log(), test_app_log()
    assert peer.read(1) is None
    for line in adb("logcat", "-d").splitlines():
        if "DUMP" in line or "Permission Denial" in line:
            say(line)

    say("each message has its own extras and the key of its sender")
    shell(f"am broadcast --include-stopped-packages -n {TEST_APP}/.Chat")
    chat = peer.until(is_chat)
    assert [
        (m["text"], m["extras"], m["sender"], m["sender_key"]) for m in chat["messages"]
    ] == [
        ("네", {"id": 101}, "친구", "person-7"),
        ("네", {"id": 102}, "친구", "person-7"),
        ("알겠어요", {"id": 103}, "친구", "person-7"),
    ], chat
    assert chat["shortcut_label"] == "친구", chat
    assert chat["truncated"] == 0, chat
    assert chat["actions"] == [
        {"index": 0, "title": "답장", "inputs": ["reply"]},
        {"index": 1, "title": "읽음", "inputs": []},
    ], chat
    key = chat["key"]

    say("act runs an action without a text, and reply refuses it")
    result = peer.run("a1", type="act", key=key, action=1)
    assert result == {"type": "result", "id": "a1", "outcome": "executed"}, result
    wait_for_log("marked as read")
    result = peer.run("a2", type="reply", key=key, action=1, text="x")
    assert (result["outcome"], result["reason"]) == (
        "failed",
        "action takes no text",
    ), result

    say("act refuses an action that takes a text")
    result = peer.run("a3", type="act", key=key, action=0)
    assert (result["outcome"], result["reason"]) == (
        "failed",
        "action takes a text",
    ), result
    assert test_app_log().count("marked as read") == 1, test_app_log()

    say("a notification that the app cancels arrives as removed")
    shell(f"am broadcast --include-stopped-packages -n {TEST_APP}/.Cancel")
    removed = peer.until(lambda m: m["type"] == "removed" and m["key"] == key)
    assert removed == {
        "type": "removed",
        "package": TEST_APP,
        "key": key,
        "reason": "app",
    }, removed

    say("the reply action of a removed notification still runs")
    result = peer.run("a4", type="reply", key=key, action=0, text=LATE_REPLY)
    assert result["outcome"] == "executed", result
    wait_for_log(f"reply: {LATE_REPLY}")

    say("a new link does not state the key of a removed notification")
    peer.write({"type": "ack", "seq": chat["seq"]})
    peer.run("a5", type="act", key="0|none", action=0)
    peer, _ = host.connect()
    assert posted["key"] in peer.keys and key not in peer.keys, peer.keys

    say("messages that do not fit the line leave from the front and are counted")
    shell(f"am broadcast --include-stopped-packages -n {TEST_APP}/.Chat --ei pad 30")
    large = peer.until(is_chat)
    kept = [m["extras"]["id"] for m in large["messages"]]
    assert (large["truncated"], kept) == (1, [102, 103]), (large["truncated"], kept)

    say("a picture of a message arrives in pieces ahead of its posted line")
    post_pictures(300000, PIECE, "missing")
    picture = peer.until(is_picture)
    assert picture["messages"][0]["media"] is None, picture
    whole, one_piece, missing = pictures(picture)
    assert whole == ready(whole["id"], 300000), whole
    assert one_piece == ready(one_piece["id"], PIECE), one_piece
    assert peer.streams[whole["id"]] == jpeg(300000)
    assert peer.streams[one_piece["id"]] == jpeg(PIECE)

    say("a URI that the companion cannot read says why on its entry")
    assert missing == failed("missing", "unreadable", "FileNotFoundException"), missing

    say("a file that the host did not acknowledge is sent whole again")
    peer, _ = host.connect()
    again = peer.until(is_picture)
    assert (again["seq"], pictures(again)) == (picture["seq"], pictures(picture)), again
    assert peer.streams[whole["id"]] == jpeg(300000)

    say("a file of an acknowledged notification is not sent again")
    peer.write({"type": "ack", "seq": picture["seq"]})
    peer.run("m1", type="act", key="0|none", action=0)
    peer, _ = host.connect()
    peer.drain(5)
    assert not peer.streams and not peer.arriving, peer.streams.keys()

    say("a file over the limit of the host is not read")
    peer.write({"type": "limits", "file": 1000, "total": 3000})
    peer.run("m2", type="act", key="0|none", action=0)
    post_pictures(1001, 1000)
    limited = peer.until(is_picture)
    over, under = pictures(limited)
    assert over == failed(1001, "too_large"), over
    assert under == ready(under["id"], 1000), under
    assert peer.streams == {under["id"]: jpeg(1000)}, peer.streams.keys()

    say("past the total of the host the oldest file goes")
    post_pictures(999, 998, 997)
    crowded = peer.until(is_picture)
    kept = pictures(crowded)
    assert kept == [ready(m["id"], n) for m, n in zip(kept, (999, 998, 997))], kept
    peer, _ = host.connect()
    resent = peer.until(lambda m: is_picture(m) and m["seq"] == limited["seq"])
    assert pictures(resent) == [over, failed(1000, "dropped")], resent
    peer.until(lambda m: is_picture(m) and m["seq"] == crowded["seq"])
    assert peer.streams == {m["id"]: jpeg(m["size"]) for m in kept}, peer.streams.keys()

    say("a provider that does not answer costs the notification its media only")
    started = time.monotonic()
    post_pictures(996, "slow", 995)
    slow = peer.until(is_picture, timeout=READ_TIMEOUT + 30)
    took = time.monotonic() - started
    read, hung, late = pictures(slow)
    assert read == ready(read["id"], 996), read
    assert hung == failed("slow", "unreadable", "timeout"), hung
    assert late == failed(995, "unreadable", "timeout"), late
    assert READ_TIMEOUT <= took < READ_TIMEOUT + 15, took
    post_pictures(994)
    after = peer.until(picture_after(slow["seq"]))
    assert pictures(after) == [ready(pictures(after)[0]["id"], 994)], after

    peer.write(example("owner", "limits"))
    shares(host, peer)

    say("the companion answers the pings of the host")
    peer, _ = host.connect()
    peer.drain(3 * PERIOD)
    assert peer.pongs >= 2, peer.pongs

    say("a host that falls silent loses the link once the silence passes")
    peer.silent = True
    started = time.monotonic()
    assert peer.ends(SILENCE + 10), "the companion kept a silent link"
    took = time.monotonic() - started
    say(f"the companion closed a silent link after {took:.1f} s")
    assert SILENCE - PERIOD - 1 <= took <= SILENCE + 2, took

    say("keys that do not fit one line arrive on several")
    peer, _ = host.connect()
    tags = [f"wide-{n}-" for n in range(3)]
    for tag in tags:
        # org.json writes each slash as two characters.
        shell(f"cmd notification post -t wide {tag}{'/' * 45000} wide")
        peer.until(lambda m, tag=tag: m["type"] == "posted" and tag in m["key"])
    peer, _ = host.connect()
    assert peer.key_lines == 2, peer.key_lines
    stated = [key for key in peer.keys if any(tag in key for tag in tags)]
    assert len(stated) == len(tags), len(stated)

    sends_what_the_contract_lists("notifications")


def texts() -> None:
    host = Host()
    peer, _ = host.connect()

    say("a read without READ_SMS says why")
    answer = peer.ask("s0", type="read", after=EVERYTHING, limit=10)
    assert answer == {"type": "rows", "id": "s0", "error": "SecurityException"}, answer
    answer = peer.ask("p0", type="part", part=1, offset=0)
    assert answer == {
        "type": "part",
        "id": "p0",
        "reason": "unreadable",
        "detail": "SecurityException",
    }, answer

    say("with the SMS permissions a read sees the store")
    for permission in SMS_PERMISSIONS:
        shell(f"pm grant {COMPANION} android.permission.{permission}")
    before = peer.rows("s1", EVERYTHING)
    newest = {
        table: max((r["id"] for r in before if r["table"] == table), default=0)
        for table in EVERYTHING
    }

    say("an SMS added to the inbox is announced as a row")
    shell("cmd appops set com.android.shell WRITE_SMS allow")
    insert_sms("puppetroid one")
    first = peer.new_row("sms", newest["sms"])
    insert_sms("puppetroid two")
    second = peer.new_row("sms", first["id"])

    say("a read returns rows oldest first and resumes from a pair of ids")
    (one,) = peer.rows("s2", newest, limit=1)
    assert {k: one[k] for k in ("table", "address", "type", "body", "media")} == {
        "table": "sms",
        "address": SENDER,
        "type": "inbox",
        "body": "puppetroid one",
        "media": [],
    }, one
    (two,) = peer.rows("s3", newest | {"sms": one["id"]})
    assert (two["body"], two["thread_id"]) == ("puppetroid two", one["thread_id"]), two
    assert (one["id"], two["id"]) == (first["id"], second["id"])
    assert two["date"] >= one["date"], (one, two)

    say("an MMS in the store is a row with its text and its media parts")
    shell(
        "content insert --uri content://mms --bind msg_box:i:1 --bind m_type:i:132"
        f" --bind date:l:{int(time.time())} --bind thread_id:l:{one['thread_id']}"
    )
    mms = peer.new_row("mms", newest["mms"])["id"]
    insert_sender(mms)
    for seq, part in enumerate(
        (
            "--bind ct:s:application/smil --bind text:s:smil",
            "--bind ct:s:text/plain --bind text:s:'puppetroid picture'",
            "--bind ct:s:image/jpeg --bind name:s:picture.jpg",
        )
    ):
        shell(
            f"content insert --uri content://mms/{mms}/part --bind seq:i:{seq} {part}"
        )
    (picture,) = peer.rows("s4", {"sms": two["id"], "mms": mms - 1})
    (media,) = picture["media"]
    assert {k: picture[k] for k in ("table", "id", "address", "type", "body")} == {
        "table": "mms",
        "id": mms,
        "address": SENDER,
        "type": "inbox",
        "body": "puppetroid picture",
    }, picture
    assert (media["mime"], media["name"]) == ("image/jpeg", "picture.jpg"), media
    assert isinstance(media["part"], int), media

    say("each picture of an MMS arrives though another app is the SMS app")
    holder = shell(f"cmd role get-role-holders --user 0 {SMS_APP}").strip()
    assert holder and holder != COMPANION, holder
    peer.write(example("owner", "limits"))
    pictures_sent = [jpeg(2 * PIECE + 1), jpeg(PIECE), jpeg(1000)]
    ids = insert_mms(mms + 1, 1, pictures_sent)
    peer.new_row("mms", mms)
    (row,) = peer.rows("p1", {"sms": two["id"], "mms": mms})
    assert [(m["part"], m["name"]) for m in row["media"]] == [
        (id, f"{name}.jpg") for name, id in enumerate(ids)
    ], row
    for id, data in zip(ids, pictures_sent, strict=True):
        assert read_part(peer, f"p{id}", id, len(data)) == data, id
    answer = peer.ask("p2", type="part", part=ids[2], offset=1000)
    assert (answer["size"], peer.streams["p2"]) == (1000, b""), answer

    say("a part that is not in the store, or whose row a read leaves out, is gone")
    (draft,) = insert_mms(mms + 2, 3, [jpeg(1000)])
    for id, part in (("p3", 99999), ("p4", draft)):
        answer = peer.ask(id, type="part", part=part, offset=0)
        assert answer == {"type": "part", "id": id, "reason": "gone"}, answer

    say("a part over the limit of the host is not read")
    peer.write({"type": "limits", "file": PIECE, "total": 4 * PIECE})
    answer = peer.ask("p5", type="part", part=ids[0], offset=0)
    assert answer == {"type": "part", "id": "p5", "reason": "too_large"}, answer
    assert read_part(peer, "p6", ids[1], PIECE) == pictures_sent[1]
    assert not peer.arriving and "p5" not in peer.streams

    say("an MMS that is still being written holds back itself and the next MMS")
    held = {"sms": two["id"], "mms": mms + 2}
    insert_row(1)
    writing = peer.new_row("mms", mms + 2)["id"]
    assert peer.rows("w1", held) == []
    insert_text(writing, "steps")
    assert peer.rows("w2", held) == []
    (after,) = insert_mms(writing + 1, 1, [jpeg(1000)])
    peer.new_row("mms", writing)
    assert peer.rows("w3", held) == []
    insert_sender(writing)
    peer.new_row("mms", mms + 2)
    both = peer.rows("w4", held)
    assert [(r["id"], r["address"], r["body"]) for r in both] == [
        (writing, SENDER, "steps"),
        (writing + 1, SENDER, None),
    ], both
    assert [m["part"] for m in both[1]["media"]] == [after], both

    say("an MMS that never gets a sender holds back the next one for 30 s")
    held["mms"] = writing + 1
    insert_row(1)
    nameless = peer.new_row("mms", writing + 1)["id"]
    assert peer.rows("w5", held) == []
    waited = time.monotonic()
    insert_mms(nameless + 1, 1, [jpeg(1000)])
    peer.new_row("mms", nameless)
    assert peer.rows("w6", held) == []
    peer.new_row("mms", writing + 1, timeout=60)
    assert 25 < time.monotonic() - waited < 35, time.monotonic() - waited
    given = peer.rows("w7", held)
    assert [(r["id"], r["address"]) for r in given] == [
        (nameless, None),
        (nameless + 1, SENDER),
    ], given
    mms = nameless + 1

    say("an MMS that another app sent is announced and reads as sent")
    shell(
        "content insert --uri content://mms/sent --bind m_type:i:128"
        f" --bind date:l:{int(time.time())} --bind thread_id:l:1"
    )
    before, mms = mms, peer.new_row("mms", mms)["id"]
    insert_text(mms, "outbound")
    insert_address(mms, 151)
    (row,) = peer.rows("w8", {"sms": two["id"], "mms": before})
    assert (row["type"], row["address"], row["body"]) == ("sent", SENDER, "outbound")

    say("a long text leaves in parts and is executed once every part is")
    sent = peer.ask("t1", type="send", address=SENDER, text=LONG_TEXT)
    assert sent == {"type": "sent", "id": "t1", "outcome": "executed"}, sent
    deadline = time.monotonic() + 30
    while not any(
        (r["type"], r["body"]) == ("sent", LONG_TEXT)
        for r in peer.rows("s5", {"sms": two["id"], "mms": mms})
    ):
        assert time.monotonic() < deadline, "the sent SMS never reached the store"
        time.sleep(1)

    say("the carrier's values say which text leaves as an MMS")
    mmsc = Mmsc()
    apart = {"enableMultipartSMS": False, "smsToMmsTextThreshold": -1}
    texts_by_values = (
        ({"enabledMMS": True, "smsToMmsTextLengthThreshold": 80}, "a" * 80, False),
        ({}, "a" * 81, True),
        ({}, "가" * 40, False),
        ({}, "가" * 41, True),
        ({"enabledMMS": False}, "가" * 41, False),
        (
            {
                "enabledMMS": True,
                "smsToMmsTextLengthThreshold": -1,
                "smsToMmsTextThreshold": 3,
            },
            "가" * 201,
            False,
        ),
        ({}, "가" * 202, True),
        (apart, "가" * 70, False),
        ({}, "가" * 71, True),
        ({"sendMultipartSmsAsSeparateMessages": True}, "가" * 71, False),
    )
    # Android takes back its right to read an MMS after it gave the result, so an
    # id that is used again at once can lose the right for the next MMS.
    for number, (values, text, is_mms) in enumerate(texts_by_values):
        id = f"m1-{number}"
        carrier(**values)
        before = len(mmsc.got)
        sent = peer.ask(id, type="send", address=SENDER, text=text)
        assert sent == {"type": "sent", "id": id, "outcome": "executed"}, sent
        assert len(mmsc.got) - before == is_mms, (values, len(text), is_mms)
    carrier(
        enableMultipartSMS=True,
        sendMultipartSmsAsSeparateMessages=False,
        smsToMmsTextLengthThreshold=80,
    )

    say("Android reads the MMS back as one sent message with the whole text")
    time.sleep(1)
    held = {"sms": 0, "mms": 0} | {
        r["table"]: r["id"] for r in peer.rows("m2", EVERYTHING)
    }
    texts = ("첫 줄\n둘째 줄 👍 " + LONG_TEXT, "나" * 30000)
    for number, text in enumerate(texts):
        id = f"m3-{number}"
        before = len(mmsc.got)
        sent = peer.ask(id, type="send", address="+1 555-0100", text=text)
        assert sent == {"type": "sent", "id": id, "outcome": "executed"}, sent
        assert len(mmsc.got) == before + 1, len(mmsc.got)
    rows = peer.rows("m4", held)
    assert [
        (r["table"], r["type"], r["address"], r["body"], r["media"]) for r in rows
    ] == [("mms", "sent", "+15550100", text, []) for text in texts], rows
    assert all(abs(r["date"] / 1000 - time.time()) < 60 for r in rows), rows
    held["mms"] = rows[-1]["id"]

    say("an MMS that the MMSC refuses fails and never reads as sent")
    mmsc.answer = MMS_REFUSED
    for attempt in range(20):
        id = f"m5-{attempt}"
        peer.write({"type": "send", "id": id, "address": SENDER, "text": LONG_TEXT})
        ended = None
        while ended is None:
            peer.write(example("owner", "read") | {"id": f"{id}-read", "after": held})
            message = peer.until(is_answer)
            if message["type"] == "sent":
                ended = message
                message = peer.until(is_answer)
            assert message["rows"] == [], message
        assert ended == {
            "type": "sent",
            "id": id,
            "outcome": "failed",
            "reason": "generic_failure",
            "detail": "response status 225",
        }, ended
    assert peer.rows("m6", held) == []

    say("an MMS whose end Android cannot tell is unknown")
    for status, answer, requests in ((200, b"", 1), (503, MMS_ACCEPTED, 3)):
        mmsc.status, mmsc.answer, before = status, answer, len(mmsc.got)
        sent = peer.ask(f"m7-{status}", type="send", address=SENDER, text=LONG_TEXT)
        assert sent == {"type": "sent", "id": f"m7-{status}", "outcome": "unknown"}, (
            sent
        )
        assert len(mmsc.got) == before + requests, len(mmsc.got) - before
        assert len(set(mmsc.got[before:])) == 1, "Android repeated another MMS"
    mmsc.status, mmsc.answer = 200, MMS_ACCEPTED

    say("an MMS without mobile data fails before it leaves")
    before = len(mmsc.got)
    shell("svc data disable")
    time.sleep(5)
    sent = peer.ask("m8", type="send", address=SENDER, text=LONG_TEXT)
    shell("svc data enable")
    assert sent == {
        "type": "sent",
        "id": "m8",
        "outcome": "failed",
        "reason": "no_service",
        "detail": "result 8",
    }, sent
    assert len(mmsc.got) == before, len(mmsc.got) - before
    time.sleep(5)

    say("an MMS that is on its way when the link ends leaves once")
    mmsc.open.clear()
    peer.write({"type": "send", "id": "m9", "address": SENDER, "text": LONG_TEXT})
    deadline = time.monotonic() + 30
    while len(mmsc.got) == before:
        assert time.monotonic() < deadline, "the MMS never left"
        time.sleep(0.1)
    peer.close()
    peer, _ = host.connect()
    assert peer.rows("m10", held) == []
    mmsc.open.set()
    peer.new_row("mms", held["mms"])
    peer.drain(2)
    (row,) = peer.rows("m11", held)
    assert (row["type"], row["body"]) == ("sent", LONG_TEXT), row
    assert len(mmsc.got) == before + 1, len(mmsc.got) - before
    mms = row["id"]
    shell("su 0 cmd phone cc clear-values")

    say("a send without service fails")
    for registration in ("voice", "data"):
        adb("emu", "gsm", registration, "unregistered")
    time.sleep(5)
    sent = peer.ask("t2", type="send", address=SENDER, text="puppetroid off")
    for registration in ("voice", "data"):
        adb("emu", "gsm", registration, "home")
    say(f"without service: {sent}")
    assert sent["outcome"] == "failed" and sent["detail"], sent

    say("a send that Android refuses fails with the exception")
    sent = peer.ask("t3", type="send", address="", text="puppetroid")
    assert sent == {
        "type": "sent",
        "id": "t3",
        "outcome": "failed",
        "reason": "generic_failure",
        "detail": "IllegalArgumentException",
    }, sent

    say("a new link names the newest row, though it came while no link was up")
    newest = max(r["id"] for r in peer.rows("s6", EVERYTHING) if r["table"] == "sms")
    peer.close()
    insert_sms("puppetroid three")
    assert "puppetroid three" in shell(
        "content query --uri content://sms --projection body"
    )
    time.sleep(2)
    peer, _ = host.connect()
    peer.new_row("sms", newest)

    sends_what_the_contract_lists("texts")


def calls() -> None:
    host = Host()
    peer, _ = host.connect()
    without_dialer_role(peer)

    say("with the dialer role a call arrives as ringing with its number")
    peer = with_the_dialer_role(host)
    call = ring(peer)
    assert call_state() == RINGING, call_state()

    say("a new link lists the call that rings")
    peer, _ = host.connect()
    listed = peer.until(lambda m: m["type"] == "calls")["calls"]
    described = {"call": call, "state": "ringing", "number": CALLER} | OWN
    described["answered"] = False
    assert listed == [described], listed

    say("an answer makes the call active, and a second answer fails")
    pick_up(peer, "k1", call)
    result = peer.run("k2", type="answer", call=call)
    assert (result["outcome"], result["reason"]) == ("failed", "not ringing"), result

    say("an end ends the call, and a second end ends nothing")
    result = peer.run("k3", type="end", call=call)
    assert result == {"type": "result", "id": "k3", "outcome": "executed"}, result
    ended = peer.until(call_line("ended"))
    assert (ended["call"], ended["cause"], ended["number"]) == (call, "host", CALLER)
    assert isinstance(ended["ms"], int) and ended["ms"] >= 0, ended
    wait_for_call_state(IDLE)
    result = peer.run("k4", type="end", call=call)
    assert (result["outcome"], result["reason"]) == ("failed", "unknown call"), result

    say("an end declines a call that rings")
    call = ring(peer)
    result = peer.run("k5", type="end", call=call)
    assert result["outcome"] == "executed", result
    ended = peer.until(call_line("ended"))
    assert (ended["call"], ended["cause"], ended["ms"]) == (call, "host", None), ended
    wait_for_call_state(IDLE)

    say("an end takes a call that became active without an answer")
    call = ring(peer)
    shell(f"input keyevent {CALL}")
    told_of(peer, call, "active")
    end(peer, "k5b", call)

    say("a call that the other party gives up ends as remote")
    call = ring(peer)
    adb("emu", "gsm", "cancel", CALLER)
    ended = peer.until(call_line("ended"))
    assert (ended["call"], ended["cause"], ended["ms"]) == (call, "remote", None), ended
    call = ring(peer)
    pick_up(peer, "k6", call)
    adb("emu", "gsm", "cancel", CALLER)
    ended = peer.until(call_line("ended"))
    assert (ended["call"], ended["cause"]) == (call, "remote"), ended
    assert isinstance(ended["ms"], int), ended
    time.sleep(SETTLED + 1)
    peer.drain(1)

    a_call_beside_files(peer)

    say("a link that returns within the grace time keeps an answered call")
    call = ring(peer)
    pick_up(peer, "k7", call)
    peer.close()
    time.sleep(GRACE / 2)
    peer, _ = host.connect()
    listed = peer.until(lambda m: m["type"] == "calls")["calls"]
    described = {"call": call, "state": "active", "number": CALLER} | OWN
    described["answered"] = True
    assert listed == [described], listed
    time.sleep(GRACE / 2 + 3)
    assert call_state() == OFF_HOOK, call_state()

    say("an answered call ends once the link was down for the grace time")
    peer.close()
    took = wait_for_call_state(IDLE, GRACE + 15)
    say(f"the companion ended the call {took:.1f} s after the link closed")
    assert GRACE - 2 <= took <= GRACE + 5, took
    peer, _ = host.connect()
    ended = peer.until(call_line("ended"))
    assert (ended["call"], ended["cause"]) == (call, "link"), ended
    assert peer.until(lambda m: m["type"] == "calls")["calls"] == []

    sends_what_the_contract_lists("calls")


def beside() -> None:
    host = Host()
    calls_beside_an_answered_one(host, with_the_dialer_role(host))
    sends_what_the_contract_lists("beside")


def dials() -> None:
    host = Host()
    peer = with_the_dialer_role(host)
    only_adb_starts_the_test_calls()
    peer = a_dialed_call(host, peer)
    the_first_call_after_a_dial(peer)

    say("the companion takes every line the contract says the owner sends")
    for message in CONTRACT["owner"]:
        peer.write(message)
    placed = peer.until(call_line("dialing"))
    assert placed["number"] == example("owner", "dial")["number"], placed
    end(peer, "c0", placed["call"])
    peer.run("c1", type="act", key="0|none", action=0)

    say("a line of the size in the contract arrives, and a longer one closes")
    peer.send(padded(example("owner", "ack"), MAX_LINE))
    peer.run("c2", type="act", key="0|none", action=0)
    peer.send(padded(example("owner", "ack"), MAX_LINE + 1))
    assert peer.ends(10), "a line over the limit did not close the link"

    sends_what_the_contract_lists("dials")


def quick_ends() -> None:
    ends_right_after_the_dial(with_the_dialer_role(Host()))
    sends_what_the_contract_lists("quick_ends")


def restarts() -> None:
    host = Host()
    _, hello = host.connect()
    with_the_dialer_role(host)
    only_adb_starts_the_test_calls()
    a_companion_that_started_again(host, hello["session"])
    sends_what_the_contract_lists("restarts")


PARTS = {
    part.__name__: part
    for part in (notifications, texts, calls, beside, dials, quick_ends, restarts)
}

if sys.argv[2] in PARTS:
    PARTS[sys.argv[2]]()
else:
    call_compatibility(int(sys.argv[2]))
