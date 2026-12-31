import asyncio
import contextlib
import hashlib
import http.client
import io
import json
import signal
import socket
import sys
import tempfile
import unittest
from pathlib import Path

from invented import (
    APP,
    ID,
    RIGHTS,
    SHOWN,
    picture,
    posted,
    ready,
    rights,
    unready,
)

from puppetroid.adapter.chat.cli import database, main
from puppetroid.adapter.chat.model import ChatClients, Kept
from puppetroid.adapter.chat.notification import SCHEMA
from puppetroid.adapter.chat.outbox import clock_ms, enqueue
from puppetroid.adapter.chat.payload import Text
from puppetroid.adapter.chat.store import Store
from puppetroid.adapter.request import PIECE
from puppetroid.adapter.testing import FakeOwner

ADAPTER = Path(__file__).with_name("adapter.py")
WAIT = 30
MESSAGES = 400
BEFORE_KILL = 250
KILL_AT = 100
SENT_AGAIN = 20
UNREAD = 50
TOKEN = "invented-token"
TOKEN_HASH = "sha256:" + hashlib.sha256(TOKEN.encode()).hexdigest()
OTHER_TOKEN = "invented-other-token"
OTHER_HASH = "sha256:" + hashlib.sha256(OTHER_TOKEN.encode()).hexdigest()


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Client:
    def __init__(self, port):
        self.port = port
        self.events = []
        self.streaming = asyncio.Event()

    async def read_all(self):
        while len(self.events) < MESSAGES:
            await self.read(until=MESSAGES)
            await asyncio.sleep(0.01)

    async def read(self, until):
        after = self.events[-1]["seq"] if self.events else 0
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        except OSError:
            return
        try:
            writer.write(
                f"GET /v1/events?after={after} HTTP/1.1\r\n"
                f"Host: 127.0.0.1\r\nAuthorization: Bearer {TOKEN}\r\n\r\n".encode()
            )
            while await reader.readline() not in (b"\r\n", b""):
                pass
            self.streaming.set()
            data = None
            while len(self.events) < until and (line := await reader.readline()):
                if line.startswith(b"data: ") and line.endswith(b"\n"):
                    data = json.loads(line.removeprefix(b"data: "))
                elif line == b"\n" and data is not None:
                    self.events.append(data)
                    data = None
        except OSError:
            pass
        finally:
            writer.close()


class LiveCase(unittest.IsolatedAsyncioTestCase):
    program = ADAPTER

    async def asyncSetUp(self):
        self.state = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.owner = FakeOwner("invented", RIGHTS, self.state / "owner.sock")
        await self.owner.start()
        self.addAsyncCleanup(self.owner.stop)
        self.port = free_port()
        store = Store(database(self.state), SCHEMA)
        store.declare(rights("first"))
        store.allow("2002")
        store.assign("2002", "first")
        store.close()

    async def start_adapter(
        self, *options, clients=(), port=None, stderr=asyncio.subprocess.DEVNULL
    ):
        adapter = await asyncio.create_subprocess_exec(
            sys.executable,
            *(str(self.program), "--state-dir", str(self.state), "serve"),
            *("--listen", f"127.0.0.1:{port or self.port}"),
            *(clients or ("--client", f"first={TOKEN_HASH}", "--send", "first=listed")),
            *("--socket", str(self.owner.path)),
            *options,
            stderr=stderr,
        )

        async def stop():
            if adapter.returncode is None:
                adapter.terminate()
            await adapter.wait()

        self.addAsyncCleanup(stop)
        return adapter

    def request(self, method, path, body=None, token=TOKEN):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        try:
            connection.request(
                method,
                path,
                body=None if body is None else json.dumps(body),
                headers={"Authorization": f"Bearer {token}"},
            )
            return json.loads(connection.getresponse().read())
        finally:
            connection.close()

    async def answer(self, text, client_key):
        body = {"chat_id": "2002", "text": text, "client_key": client_key}
        while True:
            try:
                return await asyncio.to_thread(self.request, "POST", "/v1/outbox", body)
            except ConnectionRefusedError:
                await asyncio.sleep(0.01)

    async def shown(self, queued):
        found = await asyncio.to_thread(
            self.request, "GET", f"/v1/outbox/{queued['id']}"
        )
        return found["state"], found["reason"]


class Declared(LiveCase):
    def in_store(self, read):
        store = Store(database(self.state), SCHEMA)
        try:
            return read(store)
        finally:
            store.close()

    async def test_service_declares_its_clients_and_names_one_that_it_lacks(self):
        self.in_store(lambda store: store.declare(rights("gone")))
        self.in_store(lambda store: store.assign("2002", "gone"))
        adapter = await self.start_adapter(stderr=asyncio.subprocess.PIPE)
        async with asyncio.timeout(WAIT):
            while b"gone" not in (line := await adapter.stderr.readline()):
                self.assertNotEqual(line, b"")
        self.assertIn(b"WARNING", line)
        self.assertEqual(self.in_store(Store.declared), rights("first"))
        self.assertEqual(
            self.in_store(Store.assigned),
            {"2002": ChatClients("gone", frozenset({"first"}))},
        )

    async def test_service_starts_for_an_answering_client_that_may_send_no_more(self):
        queued = self.in_store(
            lambda store: enqueue(
                store,
                "first",
                "2002",
                Text("invented answer"),
                "key-1",
                clock_ms(),
                60_000,
            )
        )
        adapter = await self.start_adapter(
            clients=("--client", f"first={TOKEN_HASH}", "--send", "first=none"),
            stderr=asyncio.subprocess.PIPE,
        )
        async with asyncio.timeout(WAIT):
            refused = await self.answer("invented other answer", "key-2")
            while b"first" not in (line := await adapter.stderr.readline()):
                self.assertNotEqual(line, b"")
            shown = await asyncio.to_thread(
                self.request, "GET", f"/v1/outbox/{queued.id}"
            )
        self.assertIn(b"WARNING", line)
        self.assertEqual(refused, {"error": "chat_not_allowed"})
        self.assertEqual(
            (shown["state"], shown["reason"]), ("failed", "chat_not_allowed")
        )
        self.assertEqual(self.in_store(Store.declared), rights(none=["first"]))
        self.assertEqual(self.in_store(Store.assigned), {"2002": ChatClients("first")})


class Largest(LiveCase):
    def post(self, data):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        with contextlib.closing(connection):
            path = "/v1/outbox/files?chat_id=2002&client_key=key-1&name=a.png"
            headers = {"Authorization": f"Bearer {TOKEN}"}
            connection.request("POST", path, data, headers)
            return connection.getresponse().status

    async def statuses(self, *sizes):
        while True:
            try:
                return [self.post(b"x" * size) for size in sizes]
            except ConnectionRefusedError:
                await asyncio.sleep(0.01)

    async def test_service_refuses_a_file_over_the_size_that_it_is_told(self):
        shown = ("--sent-file-shown", json.dumps(SHOWN))
        await self.start_adapter(*shown, "--max-sent-file-bytes", "10")
        self.assertEqual(await self.statuses(11, 10), [413, 202])

    async def test_service_that_is_told_no_sign_of_a_sent_file_takes_none(self):
        await self.start_adapter()
        self.assertEqual(await self.statuses(10), [415])


class Journal(LiveCase):
    async def test_lookup_reaches_the_journal_without_its_text(self):
        async with asyncio.timeout(WAIT):
            adapter = await self.start_adapter(stderr=asyncio.subprocess.PIPE)
            self.owner.post(posted(1, 3001, text="invented secret"))
            found = []
            while not found:
                try:
                    found = (
                        await asyncio.to_thread(
                            self.request, "GET", "/v1/messages?q=secret"
                        )
                    )["messages"]
                except ConnectionRefusedError:
                    await asyncio.sleep(0.01)
            adapter.terminate()
            said = (await adapter.stderr.read()).decode()
        self.assertEqual(found[0]["text"], "invented secret")
        self.assertEqual(
            [line for line in said.splitlines() if "lookup" in line][-1],
            "INFO: lookup by client first: every chat, 1 message(s)",
        )
        self.assertNotIn("secret", said)


class Unread(LiveCase):
    @unittest.skipUnless(
        sys.platform == "linux",
        "a line waits for its reader where the system has no RWF_NOWAIT",
    )
    async def test_a_stderr_that_nobody_reads_does_not_stop_the_service(self):
        ours, theirs = socket.socketpair()
        theirs.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1)
        with ours:
            with theirs:
                adapter = await self.start_adapter(stderr=theirs)
            client = Client(self.port)
            for number in range(1, UNREAD + 1):
                self.owner.post(
                    posted(number, 3000 + number, media=unready("unreadable"))
                )
            async with asyncio.timeout(WAIT):
                while len(client.events) < UNREAD:
                    await client.read(until=UNREAD)
                    await asyncio.sleep(0.01)
                ours.setblocking(False)
                with contextlib.suppress(BlockingIOError):
                    while ours.recv(65536):
                        pass
                adapter.terminate()
                self.assertEqual(await adapter.wait(), 0)
            ours.setblocking(True)
            said = b"".join(iter(lambda: ours.recv(65536), b"")).decode()
        self.assertRegex(said, r"^\d+ log line\(s\) were dropped.*\nINFO: stopped\n$")


class Kill(LiveCase):
    def notification(self, number):
        return posted(number, 3000 + number, text=f"invented {number}")

    def post(self, numbers):
        for number in numbers:
            self.owner.post(self.notification(number))

    async def test_stream_resumes_after_sigkill_with_every_message_once(self):
        adapter = await self.start_adapter()
        client = Client(self.port)
        seen_at_kill = []

        def kill_at_the_ack(session, seq):
            if seq == KILL_AT and not seen_at_kill:
                adapter.send_signal(signal.SIGKILL)
                seen_at_kill.append(len(client.events))

        self.owner.on_ack = kill_at_the_ack
        async with asyncio.timeout(WAIT), asyncio.TaskGroup() as tasks:
            reading = tasks.create_task(client.read_all())
            await client.streaming.wait()
            self.post(range(1, BEFORE_KILL + 1))
            self.assertEqual(await adapter.wait(), -signal.SIGKILL)
            self.owner.unacknowledged[:0] = [
                self.notification(number)
                for number in range(KILL_AT - SENT_AGAIN, KILL_AT)
            ]
            self.post(range(BEFORE_KILL + 1, MESSAGES + 1))
            await self.start_adapter()
            await reading
        with self.assertRaises(TimeoutError):
            async with asyncio.timeout(0.3):
                await client.read(until=MESSAGES + 1)
        print(
            f"the client had {seen_at_kill[0]} of {BEFORE_KILL} messages at the"
            f" kill, and the owner sent {SENT_AGAIN} earlier ones again",
            file=sys.stderr,
        )
        self.assertGreater(seen_at_kill[0], 0)
        self.assertEqual(
            [event["message_id"] for event in client.events],
            [str(3000 + number) for number in range(1, MESSAGES + 1)],
        )
        seqs = [event["seq"] for event in client.events]
        self.assertEqual(seqs, sorted(set(seqs)))


class KillDuringPicture(LiveCase):
    def notification(self, pictures):
        event = posted(1, 0)
        entry = event["messages"].pop()
        for message_id, (media, data) in pictures.items():
            extras = {ID: message_id}
            described = ready(media, data)
            event["messages"].append(entry | {"extras": extras, "media": described})
        self.owner.hold(event, dict(pictures.values()))
        return event

    def held(self):
        store = Store(database(self.state), SCHEMA)
        try:
            stored = {
                s.message.message_id: [file.file for file in s.files]
                for s in store.messages("2002")
            }
        finally:
            store.close()
        directory = self.state / "files"
        on_disk = {path.name: path.read_bytes() for path in directory.iterdir()}
        return stored, on_disk

    def fetch(self, file_id):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        try:
            connection.request(
                "GET",
                f"/v1/files/{file_id}",
                headers={"Authorization": f"Bearer {TOKEN}"},
            )
            response = connection.getresponse()
            return response.status, response.getheader("Content-Type"), response.read()
        finally:
            connection.close()

    async def test_kill_between_a_picture_s_file_and_its_message_leaves_no_half(self):
        first, second = picture(1000), picture(2 * PIECE, fill=1)
        kept = [
            Kept(hashlib.sha256(d).hexdigest(), "image/jpeg", len(d))
            for d in (first, second)
        ]
        adapter = await self.start_adapter()
        at_kill = []

        def kill_in_the_second_picture(media, offset):
            if media == "invented-second" and offset and not at_kill:
                at_kill.append(self.held())
                adapter.send_signal(signal.SIGKILL)

        self.owner.on_read = kill_in_the_second_picture
        async with asyncio.timeout(WAIT):
            self.owner.post(
                self.notification(
                    {3001: ("invented-first", first), 3002: ("invented-second", second)}
                )
            )
            self.assertEqual(await adapter.wait(), -signal.SIGKILL)
            self.assertEqual(at_kill, [({}, {kept[0].sha256: first})])
            self.assertEqual(self.held(), at_kill[0])
            self.assertEqual(self.owner.acks, [])
            await self.start_adapter()
            while not self.owner.acks:
                await asyncio.sleep(0.01)
            client = Client(self.port)
            await client.read(until=2)
        self.assertEqual(
            self.held(),
            (
                {"3001": [kept[0]], "3002": [kept[1]]},
                {kept[0].sha256: first, kept[1].sha256: second},
            ),
        )
        self.assertEqual(
            [media for media, offset in self.owner.reads if offset == 0],
            ["invented-first", "invented-second"] * 2,
        )
        self.assertEqual(
            [
                (event["message_id"], [file["state"] for file in event["files"]])
                for event in client.events
            ],
            [("3001", ["ready"]), ("3002", ["ready"])],
        )
        fetched = [
            await asyncio.to_thread(self.fetch, event["files"][0]["id"])
            for event in client.events
        ]
        self.assertEqual(
            fetched, [(200, "image/jpeg", first), (200, "image/jpeg", second)]
        )


class Reset(LiveCase):
    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(APP, ["--state-dir", str(self.state), *words])
        return code, out.getvalue(), err.getvalue()

    async def serving(self):
        adapter = await self.start_adapter()
        while self.owner.subscriptions == 0:
            await asyncio.sleep(0.01)
        return adapter

    async def test_reset_is_refused_while_the_service_runs(self):
        async with asyncio.timeout(WAIT):
            adapter = await self.serving()
            code, out, err = self.run_command("account", "reset")
            self.assertEqual((code, out), (1, ""))
            self.assertIn("Stop it", err)
            self.assertIn("2002\tallowed", self.run_command("chats", "list")[1])
            adapter.send_signal(signal.SIGKILL)
            await adapter.wait()
        self.assertEqual(self.run_command("account", "reset")[:2], (0, "2002\n"))
        self.assertEqual(self.run_command("chats", "list")[1], "")

    async def test_second_service_on_one_store_ends_at_once(self):
        async with asyncio.timeout(WAIT):
            await self.serving()
            second = await self.start_adapter(port=free_port())
            self.assertEqual(await second.wait(), 1)
        self.assertEqual(self.owner.subscriptions, 1)


class Expired(LiveCase):
    async def test_reply_older_than_its_lifetime_is_not_sent_after_a_restart(self):
        lifetime = ("--reply-lifetime", "1")
        async with asyncio.timeout(WAIT):
            adapter = await self.start_adapter(*lifetime)
            waiting = await self.answer("invented first", "key-1")
            self.assertEqual(
                (waiting["state"], waiting["reason"]), ("queued", "no_reply_target")
            )
            adapter.send_signal(signal.SIGKILL)
            self.assertEqual(await adapter.wait(), -signal.SIGKILL)
            await asyncio.sleep(1.1)
            self.owner.post(posted(1, 3001))
            await self.start_adapter(*lifetime)
            sent = await self.answer("invented second", "key-2")
            while await self.shown(sent) != ("executed", None):
                await asyncio.sleep(0.01)
        self.assertEqual(
            [reply["text"] for reply in self.owner.replies], ["invented second"]
        )
        self.assertEqual(await self.shown(waiting), ("failed", "expired"))


class Paced(LiveCase):
    async def settled(self, queued):
        while (shown := await self.shown(queued))[0] in ("queued", "sending"):
            await asyncio.sleep(0.01)
        return shown

    async def serving(self, sends_per_minute, times):
        adapter = await self.start_adapter(
            *("--sends-per-minute", sends_per_minute, "--reply-lifetime", "2")
        )
        await self.subscribed(times)
        return adapter

    async def subscribed(self, times):
        while self.owner.subscriptions < times:
            await asyncio.sleep(0.01)

    async def test_serve_without_the_option_holds_nothing_back(self):
        async with asyncio.timeout(WAIT):
            self.owner.post(posted(1, 3001))
            await self.start_adapter()
            await self.subscribed(1)
            queued = [
                await self.answer(f"invented {number}", f"key-{number}")
                for number in range(25)
            ]
            for item in queued:
                self.assertEqual(await self.settled(item), ("executed", None))
        self.assertEqual(len(self.owner.replies), 25)

    async def test_serve_sends_as_many_a_minute_as_its_option_says(self):
        async with asyncio.timeout(WAIT):
            self.owner.post(posted(1, 3001))
            adapter = await self.serving("1", times=1)
            first = await self.answer("invented first", "key-1")
            second = await self.answer("invented second", "key-2")
            self.assertEqual(await self.settled(first), ("executed", None))
            self.assertEqual(await self.settled(second), ("failed", "expired"))
            adapter.terminate()
            await adapter.wait()
            await self.serving("2", times=2)
            third = await self.answer("invented third", "key-3")
            self.assertEqual(await self.settled(third), ("executed", None))
        self.assertEqual(
            [reply["text"] for reply in self.owner.replies],
            ["invented first", "invented third"],
        )

    async def test_later_piece_of_a_reply_has_the_lifetime_of_the_option(self):
        body = {
            "chat_id": "2002",
            "texts": ["invented first", "invented second"],
            "client_key": "key-1",
        }
        async with asyncio.timeout(WAIT):
            self.owner.post(posted(1, 3001))
            await self.serving("1", times=1)
            queued = await asyncio.to_thread(self.request, "POST", "/v1/replies", body)
            first, second = queued["items"]
            self.assertEqual(await self.settled(first), ("executed", None))
            self.assertEqual(await self.settled(second), ("failed", "expired"))
        self.assertEqual(
            [reply["text"] for reply in self.owner.replies], ["invented first"]
        )


class Results(LiveCase):
    async def told(self, until):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        try:
            writer.write(
                "GET /v1/events?after=0 HTTP/1.1\r\n"
                f"Host: 127.0.0.1\r\nAuthorization: Bearer {TOKEN}\r\n\r\n".encode()
            )
            while await reader.readline() not in (b"\r\n", b""):
                pass
            told, fields = [], {}
            while line := await reader.readline():
                if line == b"\n" and fields:
                    told.append((fields["event"], json.loads(fields["data"])))
                    if until(*told[-1]):
                        return told
                    fields = {}
                elif not line.startswith(b":"):
                    name, _, value = line.decode().rstrip("\n").partition(": ")
                    fields[name] = value
            return told
        finally:
            writer.close()

    async def test_stream_tells_the_result_of_a_reply(self):
        async with asyncio.timeout(WAIT):
            await self.start_adapter()
            queued = await self.answer("invented answer", "key-1")
            self.owner.post(posted(1, 3001))
            told = await self.told(
                lambda kind, data: kind == "item" and data["state"] == "executed"
            )
        self.assertIn("3001", [data.get("message_id") for _, data in told])
        self.assertEqual(
            {data["id"] for kind, data in told if kind == "item"}, {queued["id"]}
        )
        self.assertEqual(
            [reply["text"] for reply in self.owner.replies], ["invented answer"]
        )

    async def test_a_reply_names_its_outbox_item_to_the_owner(self):
        async with asyncio.timeout(WAIT):
            await self.start_adapter()
            queued = await self.answer("invented answer", "key-1")
            self.owner.post(posted(1, 3001))
            while not self.owner.refs:
                await asyncio.sleep(0.01)
        self.assertEqual(self.owner.refs, [f"outbox:{queued['id']}"])


class Interjects(LiveCase):
    async def queue(self, token, replies):
        return [
            item
            for texts in replies
            for item in (
                await asyncio.to_thread(
                    self.request,
                    "POST",
                    "/v1/replies",
                    {"chat_id": "2002", "texts": texts, "client_key": texts[0]},
                    token,
                )
            )["items"]
        ]

    async def executed(self, token, queued):
        path = f"/v1/outbox/{queued['id']}"
        while (await asyncio.to_thread(self.request, "GET", path, None, token))[
            "state"
        ] != "executed":
            await asyncio.sleep(0.01)

    async def test_replies_of_two_clients_to_one_chat_arrive_whole_and_once(self):
        store = Store(database(self.state), SCHEMA)
        store.declare(rights("first", "second"))
        store.add_reader("2002", "second")
        store.close()
        sent = {
            TOKEN: [["aa1", "aa2", "aa3"], ["bb1", "bb2"]],
            OTHER_TOKEN: [["xx1", "xx2", "xx3"], ["yy1", "yy2"]],
        }
        async with asyncio.timeout(WAIT):
            await self.start_adapter(
                *("--send", "first=listed", "--send", "second=any"),
                clients=(
                    *("--client", f"first={TOKEN_HASH}"),
                    *("--client", f"second={OTHER_HASH}"),
                ),
            )
            first_piece_taken = asyncio.Event()
            self.owner.answers.append(first_piece_taken)
            self.owner.post(posted(1, 3001))
            while not self.owner.acks:
                await asyncio.sleep(0.01)
            queued = await asyncio.gather(
                *(self.queue(token, replies) for token, replies in sent.items())
            )
            first_piece_taken.set()
            for token, items in zip(sent, queued, strict=True):
                for item in items:
                    await self.executed(token, item)
        arrived = [reply["text"] for reply in self.owner.replies]
        whole = [texts for replies in sent.values() for texts in replies]
        self.assertCountEqual(arrived, [piece for texts in whole for piece in texts])
        for texts in whole:
            at = arrived.index(texts[0])
            self.assertEqual(arrived[at : at + len(texts)], texts)


class OperatorSends(LiveCase):
    async def run_cli(self, *words, text=None):
        ran = await asyncio.create_subprocess_exec(
            sys.executable,
            *(str(ADAPTER), "--state-dir", str(self.state), *words),
            stdin=asyncio.subprocess.DEVNULL
            if text is None
            else asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await ran.communicate(None if text is None else text.encode())
        return ran.returncode, out.decode(), err.decode()

    async def settled(self, item_id):
        while True:
            _, out, _ = await self.run_cli("outbox", "show", item_id)
            shown = out.rstrip("\n").split("\t")
            if shown[3] not in ("queued", "sending"):
                return shown
            await asyncio.sleep(0.02)

    async def serving(self, *chats):
        await self.start_adapter()
        for number, chat_id in enumerate(chats, 1):
            self.owner.post(posted(number, 3000 + number, chat_id))
        while len(self.owner.acks) < len(chats):
            await asyncio.sleep(0.01)

    async def test_send_reaches_the_owner_with_the_ref_of_its_item(self):
        async with asyncio.timeout(WAIT):
            await self.serving("2003")
            code, out, err = await self.run_cli(
                "send", "--chat", "2003", "invented from the operator"
            )
            self.assertEqual((code, err), (0, ""))
            item_id, state = out.rstrip("\n").split("\t")
            self.assertEqual(state, "queued")
            shown = await self.settled(item_id)
        self.assertEqual(
            shown,
            [item_id, "2003", "@cli", "executed", "-", "invented from the operator"],
        )
        self.assertEqual(
            [
                (reply["text"], ref)
                for reply, ref in zip(self.owner.replies, self.owner.refs)
            ],
            [("invented from the operator", f"outbox:{item_id}")],
        )

    async def test_send_reads_its_text_from_standard_input(self):
        async with asyncio.timeout(WAIT):
            await self.serving("2003")
            code, out, _ = await self.run_cli(
                "send", "--chat", "2003", text="invented first line\nsecond line\n"
            )
            self.assertEqual(code, 0)
            await self.settled(out.split("\t")[0])
        self.assertEqual(
            [reply["text"] for reply in self.owner.replies],
            ["invented first line\nsecond line"],
        )

    async def test_send_names_a_chat_by_its_alias(self):
        async with asyncio.timeout(WAIT):
            await self.serving("2003")
            self.assertEqual(
                (await self.run_cli("chats", "alias", "2003", "invented-alias"))[0], 0
            )
            _, out, _ = await self.run_cli(
                "send", "--chat", "invented-alias", "invented"
            )
            self.assertEqual((await self.settled(out.split("\t")[0]))[1], "2003")

    async def test_send_without_a_text_or_a_chat_queues_nothing(self):
        for words, text in (
            (("send", "--chat", "2003"), ""),
            (("send", "--chat", "2003", ""), None),
            (("send", "--chat", "invented-nothing", "invented"), None),
        ):
            with self.subTest(words=words):
                code, out, err = await self.run_cli(*words, text=text)
                self.assertEqual((code, out), (1, ""))
                self.assertNotEqual(err, "")
        self.assertEqual((await self.run_cli("send", "invented"))[0], 2)
        self.assertEqual((await self.run_cli("outbox", "show", "1"))[0], 1)

    async def test_send_to_a_chat_that_cannot_take_one_says_why_it_waits(self):
        async with asyncio.timeout(WAIT):
            code, out, err = await self.run_cli("send", "--chat", "2009", "invented")
            item_id, state = out.rstrip("\n").split("\t")
            self.assertEqual((code, state), (0, "queued"))
            self.assertIn("no_reply_target", err)
            self.assertIn(f"outbox show {item_id}", err)

    async def test_item_of_the_operator_is_no_item_of_a_client(self):
        async with asyncio.timeout(WAIT):
            await self.serving("2002")
            _, out, _ = await self.run_cli("send", "--chat", "2002", "invented")
            item_id = out.split("\t")[0]
            await self.settled(item_id)
            found = await asyncio.to_thread(
                self.request, "GET", f"/v1/outbox/{item_id}"
            )
            mine = await self.answer("invented answer", "key-1")
            self.assertEqual((await self.settled(str(mine["id"])))[2], "first")
        self.assertEqual(found, {"error": "not_found"})

    async def test_item_of_the_operator_stays_when_its_chat_is_denied(self):
        async with asyncio.timeout(WAIT):
            _, out, _ = await self.run_cli("send", "--chat", "2009", "invented")
            item_id = out.split("\t")[0]
            await self.run_cli("chats", "allow", "2009")
            await self.run_cli("chats", "deny", "2009")
            await self.run_cli("chats", "deny", "2002", "--client", "first")
            _, shown, _ = await self.run_cli("outbox", "show", item_id)
        self.assertEqual(
            shown.rstrip("\n").split("\t")[2:5], ["@cli", "queued", "no_reply_target"]
        )


if __name__ == "__main__":
    unittest.main()
