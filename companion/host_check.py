import json
import secrets
import socket
import subprocess
import sys
import time

RECEIVER = "puppetroid.companion/.TokenReceiver"
TEST_APP = "puppetroid.testapp"
TITLE = "퍼펫로이드 시험"
TEXT = "안녕하세요, 답장해 주세요"
REPLY = "네, 잘 받았어요 👍"
MAX_LINE = 262144


def adb(*args: str) -> str:
    return subprocess.run(
        ["adb", *args], check=True, capture_output=True, text=True
    ).stdout


def shell(command: str) -> str:
    return adb("shell", command)


class Peer:
    def __init__(self, conn: socket.socket) -> None:
        self.conn = conn
        self.buffer = b""

    def read(self, timeout: float = 30) -> dict | None:
        deadline = time.monotonic() + timeout
        while b"\n" not in self.buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            self.conn.settimeout(remaining)
            try:
                chunk = self.conn.recv(65536)
            except TimeoutError:
                return None
            if not chunk:
                raise EOFError("companion closed the link")
            self.buffer += chunk
        line, _, self.buffer = self.buffer.partition(b"\n")
        assert len(line) < MAX_LINE, len(line)
        return json.loads(line)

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

    def write(self, message: dict) -> None:
        self.conn.sendall(json.dumps(message, ensure_ascii=False).encode() + b"\n")

    def close(self) -> None:
        self.conn.close()


class Host:
    def __init__(self, address: str) -> None:
        self.server = socket.create_server(("127.0.0.1", 0))
        port = self.server.getsockname()[1]
        kind, _, name = address.partition(":")
        adb("reverse", f"{kind}:{name}", f"tcp:{port}")
        self.address = address

    def accept(self, timeout: float) -> Peer | None:
        self.server.settimeout(timeout)
        try:
            conn, _ = self.server.accept()
        except TimeoutError:
            return None
        return Peer(conn)

    def broadcast(self, token: str) -> None:
        shell(
            f"am broadcast -n {RECEIVER} --es token {token} --es address {self.address}"
        )

    def connect(self) -> tuple[Peer, dict]:
        token = secrets.token_hex(16)
        self.broadcast(token)
        peer = self.accept(30)
        assert peer is not None, "companion did not connect"
        hello = peer.read()
        assert hello is not None
        assert hello["type"] == "hello", hello
        assert hello["token"] == token, hello
        assert hello["version"] == 1, hello
        assert isinstance(hello["session"], str) and hello["session"], hello
        assert hello["dropped"] == 0, hello
        return peer, hello


def is_test_post(message: dict) -> bool:
    return message["type"] == "posted" and message["package"] == TEST_APP


def test_app_log() -> list[str]:
    return adb("logcat", "-d", "-v", "raw", "-s", "PuppetroidTestApp:I").splitlines()


def main(address: str) -> None:
    host = Host(address)

    print("a broadcast connects the companion, which says hello with the token")
    peer, hello = host.connect()
    session = hello["session"]

    print("a Korean notification of the test app arrives as posted")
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

    print("a Korean reply reaches the test app")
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
    deadline = time.monotonic() + 30
    while f"reply: {REPLY}" not in test_app_log():
        assert time.monotonic() < deadline, test_app_log()
        time.sleep(1)

    print("a reply to an unknown key fails")
    peer.write({"type": "reply", "id": "r2", "key": "0|none", "action": 0, "text": "x"})
    result = peer.until(lambda m: m["type"] == "result")
    assert result["id"] == "r2" and result["outcome"] == "failed", result
    assert result["reason"], result

    print("a host that rejects the token closes, and the companion does not retry")
    expected = secrets.token_hex(16)
    host.broadcast(secrets.token_hex(16))
    rejected = host.accept(30)
    assert rejected is not None
    hello = rejected.read()
    assert hello is not None and hello["token"] != expected, hello
    rejected.close()
    assert host.accept(10) is None, "companion reconnected on its own"

    print("a new broadcast sends the unacknowledged notifications again")
    peer, hello = host.connect()
    assert hello["session"] == session, hello
    again = peer.until(is_test_post)
    assert again["seq"] == posted["seq"], again

    print("an acknowledged notification is not sent again")
    peer.write({"type": "ack", "seq": posted["seq"]})
    peer.write({"type": "reply", "id": "r3", "key": "0|none", "action": 0, "text": "x"})
    peer.until(lambda m: m["type"] == "result" and m["id"] == "r3")
    peer, hello = host.connect()
    resent = [m for m in peer.drain(5) if m["type"] == "posted"]
    assert all(m["seq"] > posted["seq"] for m in resent), resent

    print("a broadcast from an app without DUMP does not reach the companion")
    shell(
        f"am broadcast --include-stopped-packages -n {TEST_APP}/.Intrude "
        f"--es token {secrets.token_hex(16)} --es address {address}"
    )
    assert host.accept(10) is None, "an app without DUMP connected the companion"
    assert "intruder sent" in test_app_log(), test_app_log()
    assert peer.read(1) is None
    for line in adb("logcat", "-d").splitlines():
        if "DUMP" in line or "Permission Denial" in line:
            print(line)


main(sys.argv[1])
