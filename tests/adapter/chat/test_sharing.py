import asyncio
import sqlite3
import threading
import unittest
from unittest import mock

from invented import SHOWN, TEXTS_ONLY, refuses
from test_service import WAIT, ServiceCase

from puppetroid.adapter import connect
from puppetroid.adapter.chat import notification, outbox, service
from puppetroid.adapter.chat.model import State
from puppetroid.adapter.chat.outbox import FileSender, clock_ms, enqueue
from puppetroid.adapter.chat.payload import File
from puppetroid.adapter.request import PIECE, RequestError
from puppetroid.adapter.testing import LAUNCHER, SILENT, Screen, View

PACKAGE = "invented.app"
SHARED = ("share.send", PACKAGE)
HOME = ("input.key", "home")
EXECUTED = (State.EXECUTED, None)
UNKNOWN = (State.UNKNOWN, None)
IN_USE = (State.FAILED, "screen_in_use")
SENDING = State.SENDING


CONVERSATION = Screen(PACKAGE, View("list"))
WITH_THE_FILE = Screen(PACKAGE, View("list", children=(View("shown"),)))


class SharingCase(ServiceCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(service, "IDLE_S", 0.01))
        self.enterContext(mock.patch.object(notification, "LOOK_AGAIN_S", 0.01))
        self.owner.after[SHARED] = WITH_THE_FILE

    def file(self, key="key-1", chat_id="2002", name="a.png", data=b"invented"):
        sha256 = self.bodies.write(f"body-{key}", (data,))
        sent = File(name, sha256, f"body-{key}")
        return enqueue(self.store, "first", chat_id, sent, key, clock_ms(), 60_000)

    async def ended(self, queued, shown):
        await self.eventually(
            lambda: self.shown(queued)[0] not in (State.QUEUED, State.SENDING)
        )
        self.assertEqual(self.shown(queued), shown)


class Shared(SharingCase):
    async def test_file_reaches_the_conversation_of_its_chat(self):
        self.serve()
        await self.live()
        data = bytes(range(256)) * (PIECE // 128)
        queued = self.file(data=data)
        await self.ended(queued, EXECUTED)
        self.assertEqual(
            self.owner.shares,
            [
                {
                    "package": PACKAGE,
                    "shortcut": "invented-shortcut-2002",
                    "ref": f"outbox:{queued.id}",
                    "files": [{"name": "a.png", "mime": "image/png", "data": data}],
                }
            ],
        )
        self.assertEqual(self.owner.done, [SHARED, HOME])
        await self.eventually(lambda: not self.owner.files and not self.bodies.names())

    async def test_file_of_a_kind_that_nobody_knows_is_shared_as_bytes(self):
        self.serve()
        await self.live()
        for name in ("notes", "notes.tar.gz"):
            with self.subTest(name=name):
                await self.ended(self.file(name, name=name), EXECUTED)
                (file,) = self.owner.shares[-1]["files"]
                self.assertEqual(file["mime"], "application/octet-stream")

    async def test_file_waits_until_a_notification_names_its_conversation(self):
        self.serve()
        self.store.allow("2002")
        queued = self.file()
        await asyncio.sleep(0.05)
        self.assertEqual(self.shown(queued), (State.QUEUED, "no_share_target"))
        await self.live()
        await self.ended(queued, EXECUTED)

    async def test_file_that_the_app_does_not_show_in_time_is_unknown(self):
        self.enterContext(mock.patch.object(notification, "LOOK_S", 0))
        for number, screen in enumerate((CONVERSATION, Screen(LAUNCHER))):
            with self.subTest(shown=screen.app):
                self.owner.after[SHARED] = screen
                if number == 0:
                    self.serve()
                    await self.live()
                await self.ended(self.file(f"key-{number}"), UNKNOWN)
                self.assertEqual(self.owner.done[-1], HOME)

    async def test_file_that_shows_late_is_executed(self):
        self.owner.delay = 0.05
        self.serve()
        await self.live()
        await self.ended(self.file(), EXECUTED)

    async def test_file_that_the_app_reads_late_is_executed(self):
        self.owner.app_fetches.clear()
        self.serve()
        await self.live()
        queued = self.file()
        await self.eventually(lambda: self.owner.shares)
        await asyncio.sleep(0.05)
        self.assertEqual((self.shown(queued)[0], self.owner.done), (SENDING, [SHARED]))
        self.owner.app_fetches.set()
        await self.ended(queued, EXECUTED)
        self.assertEqual(self.owner.done, [SHARED, HOME])

    async def test_older_file_on_the_screen_does_not_stand_for_the_new_one(self):
        self.enterContext(mock.patch.object(notification, "LOOK_S", 0))
        self.owner.app_fetches.clear()
        self.serve()
        await self.live()
        await self.ended(self.file(), UNKNOWN)
        self.assertEqual(self.owner.done, [SHARED, HOME])

    async def test_any_of_the_nodes_that_the_app_names_shows_the_file(self):
        app = TEXTS_ONLY.sharing(refuses, [{"text": "invented bubble"}, SHOWN])
        self.serve(app=app)
        await self.live()
        await self.ended(self.file(), EXECUTED)
        self.owner.after[SHARED] = Screen(PACKAGE, View(text="invented bubble"))
        await self.ended(self.file("key-2"), EXECUTED)

    async def test_screen_that_nobody_can_look_at_gets_no_share(self):
        self.owner.refuse = {"screen.wait": "the uiautomator server did not start"}
        self.serve(retry_s=0.05)
        await self.live()
        queued = self.file()
        await self.eventually(lambda: self.shown(queued) == (State.QUEUED, "refused"))
        self.assertEqual(self.owner.shares, [])
        self.owner.refuse = {}
        await self.ended(queued, EXECUTED)
        self.assertEqual(len(self.owner.shares), 1)

    async def test_share_that_nobody_can_vouch_for_is_unknown(self):
        self.owner.share_answers = [{"outcome": "unknown"}]
        self.serve()
        await self.live()
        await self.ended(self.file(), UNKNOWN)
        self.assertEqual((len(self.owner.shares), self.owner.done[-1]), (1, HOME))


class NotShared(SharingCase):
    async def test_reason_that_can_pass_sends_the_file_again(self):
        self.owner.share_answers = [
            {"outcome": "failed", "reason": reason}
            for reason in ("locked", "asleep", "lost")
        ]
        self.serve()
        await self.live()
        await self.ended(self.file(), EXECUTED)
        self.assertEqual(len(self.owner.shares), 4)
        self.assertEqual(self.owner.done, [SHARED, HOME])

    async def test_reason_that_cannot_pass_ends_the_file(self):
        reasons = ("no_handler", "unknown_shortcut", "rejected", "error")
        self.serve()
        await self.live()
        for reason in reasons:
            with self.subTest(reason=reason):
                self.owner.share_answers = [{"outcome": "failed", "reason": reason}]
                await self.ended(self.file(reason), (State.FAILED, reason))
        self.assertEqual(len(self.owner.shares), len(reasons))

    async def test_refusal_that_does_not_say_what_happened_is_unknown(self):
        self.owner.refuse = {"share.send": "the owner failed: OSError"}
        self.serve()
        await self.live()
        queued = self.file()
        await self.ended(queued, UNKNOWN)
        self.owner.refuse = {}
        await asyncio.sleep(0.05)
        self.assertEqual((self.shown(queued), self.owner.shares), (UNKNOWN, []))

    async def test_share_of_a_file_that_the_owner_does_not_hold_goes_again(self):
        self.serve(retry_s=0.05)
        await self.live()
        async with self.owner._turn:
            queued = self.file()
            await self.eventually(lambda: [*self.owner.files.values()] == [b"invented"])
            for peer in self.owner._peers:
                peer.files.clear()
        await self.eventually(
            lambda: self.shown(queued) == (State.QUEUED, "unknown_file")
        )
        await self.ended(queued, EXECUTED)
        self.assertEqual(len(self.owner.shares), 1)

    async def test_file_that_finds_the_screen_in_use_ends_at_once(self):
        self.serve()
        await self.live()
        async with self.owner.using():
            await self.ended(self.file(), IN_USE)
            await self.eventually(
                lambda: not self.owner.files and not self.bodies.names()
            )
        await self.ended(self.file("key-2"), EXECUTED)
        self.assertEqual(self.shown(self.file()), IN_USE)
        self.assertEqual(len(self.owner.shares), 1)

    async def test_file_waits_for_a_share_of_its_own_adapter(self):
        self.serve()
        await self.live()
        own = await connect(self.owner.adapter, self.owner.path)
        self.addAsyncCleanup(own.close)
        async with own.screen("share"):
            queued = self.file()
            await self.eventually(lambda: self.owner.ops.count("lease.open") == 2)
            await asyncio.sleep(0.05)
            self.assertEqual(self.shown(queued), (State.QUEUED, None))
        await self.ended(queued, EXECUTED)

    async def test_upload_that_fails_waits_before_the_next_try(self):
        puts = []

        def lose(data, last):
            puts.append(asyncio.get_running_loop().time())
            raise RequestError("the file did not reach the phone whole", "lost")

        self.owner.on_put = lose
        self.serve(retry_s=0.1)
        await self.live()
        queued = self.file()
        await self.eventually(lambda: len(puts) == 3)
        self.assertEqual(self.shown(queued), (State.QUEUED, "lost"))
        self.assertGreater(puts[2] - puts[0], 0.19)
        self.assertEqual(self.owner.shares, [])


class Beside(SharingCase):
    async def test_file_leaves_under_a_limit_that_later_texts_use_up(self):
        self.enterContext(mock.patch.object(outbox, "WINDOW_MS", 200))
        self.serve(sends_per_minute=1)
        await self.live()
        await self.live(2, 3002, "2003")
        queued = self.file()
        texts = [self.answer(f"invented {n}", f"text-{n}", "2003") for n in range(20)]
        await self.ended(queued, EXECUTED)
        self.assertEqual(self.shown(texts[-1]), (State.QUEUED, None))

    async def test_text_of_another_chat_passes_a_file_on_its_way(self):
        self.serve()
        await self.live()
        await self.live(2, 3002, "2003")
        going_up = threading.Event()
        answered = []

        def answer(data, last):
            if not going_up.is_set():
                going_up.set()
                answered.append(self.answer("invented first", "key-2", "2003"))

        self.owner.on_put = answer
        self.owner.after[SHARED] = CONVERSATION
        async with self.owner._turn:
            queued = self.file()
            await self.eventually(lambda: answered)
            await self.eventually(lambda: self.shown(answered[0]) == EXECUTED)
            self.assertEqual(self.shown(queued), (State.QUEUED, None))
        await self.eventually(lambda: self.shown(queued)[0] is State.SENDING)
        second = self.answer("invented second", "key-3", "2003")
        behind = self.answer("invented third", "key-4", "2002")
        await self.eventually(lambda: self.shown(second) == EXECUTED)
        self.assertEqual(self.shown(queued)[0], State.SENDING)
        self.assertEqual(self.shown(behind), (State.QUEUED, None))
        self.owner.show(WITH_THE_FILE)
        await self.ended(queued, EXECUTED)
        await self.ended(behind, EXECUTED)

    async def test_owner_lost_after_the_share_leaves_the_file_unknown(self):
        self.owner.share_answers = [SILENT]
        self.serve()
        await self.live()
        queued = self.file()
        await self.eventually(lambda: self.owner.shares)
        self.owner.hang_up()
        await self.ended(queued, UNKNOWN)
        await self.subscribed(2)
        await self.ended(self.file("key-2"), EXECUTED)
        self.assertEqual(len(self.owner.shares), 2)

    async def test_file_that_breaks_each_link_lets_one_of_another_chat_pass(self):
        def break_link(data, last):
            if data == b"breaks":
                self.owner.hang_up()

        self.owner.on_put = break_link
        self.serve(retry_s=0.05)
        await self.live()
        await self.live(2, 3002, "2003")
        breaks = self.file("key-1", data=b"breaks")
        await self.ended(self.file("key-2", "2003"), EXECUTED)
        self.assertEqual(self.shown(breaks)[0], State.QUEUED)

    async def test_service_ends_with_the_error_that_ended_the_sender_of_files(self):
        error = sqlite3.OperationalError("invented failure of the store")
        with (
            mock.patch.object(FileSender, "send_next", side_effect=error),
            self.assertRaises(sqlite3.OperationalError) as raised,
        ):
            async with asyncio.timeout(WAIT):
                await self.service().run()
        self.assertIs(raised.exception, error)

    async def test_service_that_stops_waits_for_the_file_that_it_shared(self):
        self.owner.after[SHARED] = CONVERSATION
        serving = self.serve()
        await self.live()
        queued = self.file()
        await self.eventually(lambda: self.owner.shares)
        serving.cancel()
        await asyncio.sleep(0.05)
        self.assertFalse(serving.done())
        self.owner.show(WITH_THE_FILE)
        with self.assertRaises(asyncio.CancelledError):
            await serving
        self.assertEqual(self.shown(queued), EXECUTED)

    async def test_service_that_stops_leaves_a_file_that_waits_for_the_screen(self):
        serving = self.serve()
        await self.live()
        async with self.owner._turn:
            queued = self.file()
            await self.eventually(lambda: "lease.open" in self.owner.ops)
            serving.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await serving
        self.assertEqual(self.shown(queued), (State.QUEUED, None))
        self.assertEqual(self.owner.shares, [])


if __name__ == "__main__":
    unittest.main()
