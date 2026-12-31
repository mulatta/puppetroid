import asyncio
import contextlib
import http.client
import io
import json
import re
import signal
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from invented import APP, SHOWN, posted
from test_live import TOKEN, WAIT, LiveCase

from puppetroid.adapter.chat.cli import main
from puppetroid.adapter.request import RequestError
from puppetroid.adapter.testing import SILENT, Screen, View

MODEL = Path(__file__).resolve().parents[3] / "spec/outbox_file_test.qnt"
PACKAGE = "invented.app"
SHARED = ("share.send", PACKAGE)
DATA = b"invented" * 50_000
EXECUTED = ("executed", None)
UNKNOWN = ("unknown", None)
IN_USE = ("failed", "screen_in_use")


class Designed(LiveCase):
    program = Path(__file__).with_name("quick_adapter.py")

    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.owner.after[SHARED] = Screen(PACKAGE, View("shown", text="a.png"))
        self.owner.post(posted(1, 3001))
        await self.start()
        await self.eventually(lambda: self.owner.acks)

    async def eventually(self, check):
        async with asyncio.timeout(WAIT):
            while not check():
                await asyncio.sleep(0.01)

    async def crash(self):
        self.adapter.send_signal(signal.SIGKILL)
        await self.adapter.wait()

    async def start(self):
        shown = json.dumps(SHOWN)
        self.adapter = await self.start_adapter("--sent-file-shown", shown)

    def post_file(self, key):
        given = {"chat_id": "2002", "client_key": key, "name": "a.png"}
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        with contextlib.closing(connection):
            connection.request(
                *("POST", f"/v1/outbox/files?{urlencode(given)}", DATA),
                {"Authorization": f"Bearer {TOKEN}"},
            )
            return json.loads(connection.getresponse().read())

    async def file(self, key="key-1"):
        return await self.reached(self.post_file, key)

    async def state_of(self, queued):
        path = f"/v1/outbox/{queued['id']}"
        found = await self.reached(self.request, "GET", path)
        return found["state"], found["reason"]

    async def reached(self, ask, *given):
        async with asyncio.timeout(WAIT):
            while True:
                try:
                    return await asyncio.to_thread(ask, *given)
                except ConnectionRefusedError:
                    await asyncio.sleep(0.01)

    async def ends(self, queued, state):
        async with asyncio.timeout(WAIT):
            while (found := await self.state_of(queued))[0] in ("queued", "sending"):
                await asyncio.sleep(0.01)
        self.assertEqual(found, state)

    async def in_use_until(self, ended):
        async with self.owner.using():
            await ended.wait()

    def bodies(self):
        directory = self.state / "outgoing"
        return list(directory.iterdir()) if directory.exists() else []

    async def nothing_stays_behind(self):
        await self.eventually(lambda: not self.bodies() and not self.owner.files)

    async def uploaded(self):
        await self.eventually(lambda: [*self.owner.files.values()] == [DATA])

    def assert_shared(self, times):
        shared = [
            file["data"] for share in self.owner.shares for file in share["files"]
        ]
        self.assertEqual(len(shared), times)
        self.assertTrue(all(data == DATA for data in shared))

    async def test_sent_once_and_nothing_stays_behind(self):
        queued = await self.file()
        await self.ends(queued, EXECUTED)
        self.assert_shared(1)
        await self.nothing_stays_behind()

    async def test_same_request_twice_is_one_file(self):
        async with self.owner._turn:
            first = await self.file()
            again = await self.file()
            self.assertEqual(again["id"], first["id"])
            self.assertEqual(len(self.bodies()), 1)
        await self.ends(first, EXECUTED)
        self.assertEqual(await self.file(), first | {"state": "executed"})
        await self.nothing_stays_behind()
        self.assert_shared(1)

    async def test_crash_in_the_upload_sends_it_again(self):
        pieces = []

        def kill(data, last):
            if not pieces:
                self.adapter.send_signal(signal.SIGKILL)
            pieces.append(last)

        self.owner.on_put = kill
        queued = await self.file()
        await self.adapter.wait()
        self.assertEqual(len(self.bodies()), 1)
        await self.start()
        await self.ends(queued, EXECUTED)
        self.assert_shared(1)

    async def test_link_that_breaks_in_the_upload_sends_it_again(self):
        broken = []

        def break_link(data, last):
            if last and not broken:
                broken.append(True)
                self.owner.hang_up()

        self.owner.on_put = break_link
        queued = await self.file()
        await self.ends(queued, EXECUTED)
        self.assertEqual((broken, self.owner.subscriptions), ([True], 2))
        self.assert_shared(1)

    async def test_phone_that_shares_nothing_gets_it_again(self):
        self.owner.share_answers = [{"outcome": "failed", "reason": "locked"}]
        queued = await self.file()
        await self.ends(queued, EXECUTED)
        self.assert_shared(2)
        self.assertEqual(self.owner.done.count(SHARED), 1)

    async def test_crash_after_the_share_is_unknown_and_final(self):
        self.owner.after[SHARED] = Screen(PACKAGE)
        queued = await self.file()
        await self.eventually(lambda: SHARED in self.owner.done)
        self.assertEqual((await self.state_of(queued))[0], "sending")
        await self.crash()
        await self.start()
        self.assertEqual(await self.file(), queued | {"state": "unknown"})
        await self.eventually(lambda: self.owner.subscriptions == 2)
        await self.nothing_stays_behind()
        await asyncio.sleep(0.2)
        self.assertEqual(await self.state_of(queued), UNKNOWN)
        self.assert_shared(1)

    async def test_file_that_nobody_saw_is_unknown(self):
        self.owner.after[SHARED] = Screen(PACKAGE)
        queued = await self.file()
        await self.ends(queued, UNKNOWN)
        self.assert_shared(1)
        await self.nothing_stays_behind()

    async def test_app_that_asks_first_leaves_the_file_unknown(self):
        self.owner.after[SHARED] = Screen(PACKAGE, View("ask", text="a.png?"))
        queued = await self.file()
        await self.ends(queued, UNKNOWN)
        self.owner.show(Screen(PACKAGE, View("shown", text="a.png")))
        await asyncio.sleep(0.2)
        self.assertEqual(await self.state_of(queued), UNKNOWN)
        self.assert_shared(1)

    async def test_app_that_never_opens_the_file_leaves_it_unknown(self):
        self.owner.app_fetches.clear()
        queued = await self.file()
        await self.ends(queued, UNKNOWN)
        self.assert_shared(1)
        await self.nothing_stays_behind()

    async def test_share_that_runs_after_the_crash_finds_no_file(self):
        self.owner.share_answers = [SILENT]
        queued = await self.file()
        await self.eventually(lambda: self.owner.shares)
        self.assertEqual([*self.owner.files.values()], [DATA])
        await self.crash()
        await self.eventually(lambda: not self.owner.files)
        await self.start()
        self.assertEqual(await self.state_of(queued), UNKNOWN)
        await self.eventually(lambda: self.owner.subscriptions == 2)
        await asyncio.sleep(0.2)
        self.assertEqual((self.owner.files, len(self.owner.shares)), ({}, 1))

    async def test_chat_denied_in_the_upload_gets_nothing(self):
        def deny(data, last):
            main(APP, ["--state-dir", str(self.state), "chats", "deny", "2002"])

        self.owner.on_put = deny
        queued = await self.file()
        await self.ends(queued, ("failed", "chat_not_allowed"))
        await self.nothing_stays_behind()
        self.assertEqual(self.owner.shares, [])

    async def test_text_waits_for_the_file_before_it(self):
        async with self.owner._turn:
            await self.file()
            await self.uploaded()
            text = await self.answer("invented", "key-2")
            await asyncio.sleep(0.2)
            self.assertEqual(await self.state_of(text), ("queued", None))
            self.assertEqual(self.owner.replies, [])

    async def test_text_goes_after_the_file(self):
        async with self.owner._turn:
            file = await self.file()
            text = await self.answer("invented", "key-2")
            await self.uploaded()
        await self.ends(text, EXECUTED)
        self.assertEqual(await self.state_of(file), EXECUTED)
        self.assertEqual(len(self.owner.replies), 1)
        self.assert_shared(1)

    async def test_file_that_finds_the_screen_in_use_ends_and_is_never_shared(self):
        async with self.owner.using():
            queued = await self.file()
            await self.ends(queued, IN_USE)
            await self.nothing_stays_behind()
        self.assertEqual((await self.file())["id"], queued["id"])
        await self.nothing_stays_behind()
        await asyncio.sleep(0.2)
        self.assertEqual(await self.state_of(queued), IN_USE)
        self.assertEqual(self.owner.shares, [])

    async def test_crash_before_the_refusal_is_stored_sends_it_again(self):
        async def refuse(peer, args):
            self.adapter.send_signal(signal.SIGKILL)
            raise RequestError("invented", "screen_in_use")

        with mock.patch.object(self.owner, "_open", refuse):
            queued = await self.file()
            await self.adapter.wait()
        await self.start()
        await self.ends(queued, EXECUTED)
        self.assert_shared(1)

    async def test_text_goes_after_a_file_that_found_the_screen_in_use(self):
        ended = asyncio.Event()
        async with self.owner._turn:
            uses = asyncio.create_task(self.in_use_until(ended))
            await asyncio.sleep(0)
            file = await self.file()
            text = await self.answer("invented", "key-2")
            await self.uploaded()
        await self.ends(file, IN_USE)
        await self.ends(text, EXECUTED)
        ended.set()
        await uses
        self.assertEqual(len(self.owner.replies), 1)
        self.assertEqual(self.owner.shares, [])

    async def test_file_that_went_nowhere_once_may_find_the_screen_in_use(self):
        self.owner.share_answers = [{"outcome": "failed", "reason": "locked"}]
        queued = await self.file()
        await self.eventually(lambda: self.owner.shares)
        async with self.owner.using():
            await self.ends(queued, IN_USE)
        self.assert_shared(1)
        self.assertNotIn(SHARED, self.owner.done)

    async def test_chat_denied_beside_the_refusal_keeps_its_reason(self):
        def deny(data, last):
            main(APP, ["--state-dir", str(self.state), "chats", "deny", "2002"])

        self.owner.on_put = deny
        async with self.owner.using():
            queued = await self.file()
            await self.ends(queued, ("failed", "chat_not_allowed"))
            await self.nothing_stays_behind()
        self.assertEqual(await self.state_of(queued), ("failed", "chat_not_allowed"))
        self.assertEqual(self.owner.shares, [])


class Paired(unittest.TestCase):
    def test_each_run_of_the_designed_model_has_a_test_of_its_name(self):
        designed = re.search(
            r"module designed \{(.*?)\n\}", MODEL.read_text(), re.DOTALL
        )
        assert designed is not None
        runs = re.findall(r"run (\w+)Test =", designed[1])
        self.assertTrue(runs)
        self.assertEqual(
            sorted(
                "test_" + re.sub("[A-Z]", lambda found: "_" + found[0].lower(), run)
                for run in runs
            ),
            sorted(name for name in vars(Designed) if name.startswith("test_")),
        )


if __name__ == "__main__":
    unittest.main()
