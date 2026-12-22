import asyncio
import logging
import tempfile
import unittest
from pathlib import Path

from invented import REJECTED, RIGHTS, picture, posted, ready

from puppetroid.adapter import NotSent
from puppetroid.adapter.notifications import (
    Connected,
    Disconnected,
    Dropped,
    Media,
    Notifications,
    Outcome,
    Posted,
    Ran,
    Ready,
    Removed,
    ReplyTarget,
    Subscribed,
)
from puppetroid.adapter.testing import EXECUTED, FakeOwner

WAIT = 5
SESSION = "invented-session"


class LinkCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.owner = FakeOwner("invented", RIGHTS, root / "owner.sock")
        await self.owner.start()
        self.addAsyncCleanup(self.owner.stop)
        self.notifications = Notifications("invented", self.owner.path, retry_s=0.01)
        self.events = self.notifications.events()
        self.addAsyncCleanup(self.close)
        quiet = logging.NullHandler()
        logger = logging.getLogger("puppetroid.adapter.notifications")
        logger.addHandler(quiet)
        logger.propagate = False
        self.addCleanup(setattr, logger, "propagate", True)
        self.addCleanup(logger.removeHandler, quiet)

    async def close(self):
        await self.events.aclose()

    async def next(self):
        async with asyncio.timeout(WAIT):
            return await anext(self.events)

    async def subscribe(self):
        self.assertEqual(await self.next(), Connected("phone"))
        self.assertEqual(await self.next(), Ready())
        self.assertEqual(await self.next(), Subscribed())

    async def eventually(self, check):
        async with asyncio.timeout(WAIT):
            while not check():
                await asyncio.sleep(0.002)


class Subscribe(LinkCase):
    async def test_it_waits_for_the_phone_and_lets_the_caller_report_first(self):
        self.assertEqual(await self.next(), Connected("phone"))
        self.assertEqual(await self.next(), Ready())
        self.assertEqual(self.owner.ops, ["hello", "device.wait_ready"])
        await self.notifications.report([{"path": "invented", "detail": "x"}])
        self.assertEqual(await self.next(), Subscribed())
        self.assertEqual(
            self.owner.ops,
            ["hello", "device.wait_ready", "health.report", "notifications.subscribe"],
        )
        self.assertEqual(self.owner.health, [{"path": "invented", "detail": "x"}])

    async def test_events_arrive_typed(self):
        await self.subscribe()
        event = posted(1, 3001)
        self.owner.post(event)
        self.owner.tell(
            {"event": "removed", "session": SESSION, "key": "k", "reason": "app"}
        )
        self.owner.tell(
            {"event": "dropped", "where": "owner", "session": SESSION, "count": 2}
        )
        self.assertEqual(await self.next(), Posted(SESSION, 1, event))
        self.assertEqual(await self.next(), Removed(SESSION, "k", "app"))
        self.assertEqual(await self.next(), Dropped("owner", SESSION, 2))

    async def test_it_tries_again_while_the_owner_refuses_it(self):
        self.owner.adapter = "another"
        task = asyncio.ensure_future(self.next())
        await self.eventually(lambda: self.owner.ops.count("hello") >= 3)
        self.assertFalse(task.done())
        self.owner.adapter = "invented"
        self.assertEqual(await task, Connected("phone"))


class Acknowledge(LinkCase):
    async def test_event_is_acknowledged_only_when_the_caller_says_it_is_stored(self):
        await self.subscribe()
        self.owner.post(posted(1, 3001))
        await self.next()
        await asyncio.sleep(0.02)
        self.assertEqual(self.owner.acks, [])
        await self.notifications.ack(SESSION, 1)
        self.assertEqual(self.owner.acks, [(SESSION, 1)])
        self.assertEqual(self.owner.unacknowledged, [])

    async def test_same_place_is_acknowledged_once_per_connection(self):
        await self.subscribe()
        await self.notifications.ack(SESSION, 1)
        await self.notifications.ack(SESSION, 1)
        self.assertEqual(self.owner.acks, [(SESSION, 1)])
        self.owner.hang_up()
        self.assertIsInstance(await self.next(), Disconnected)
        await self.subscribe()
        await self.notifications.ack(SESSION, 1)
        self.assertEqual(self.owner.acks, [(SESSION, 1), (SESSION, 1)])

    async def test_refused_acknowledgement_ends_the_connection(self):
        await self.subscribe()
        self.owner.refuse["notifications.ack"] = "invented refusal"
        await self.notifications.ack(SESSION, 1)
        lost = await self.next()
        assert isinstance(lost, Disconnected)
        self.assertIn("invented refusal", lost.why)
        del self.owner.refuse["notifications.ack"]
        await self.subscribe()


class Reconnect(LinkCase):
    async def test_lost_owner_is_told_and_reached_again(self):
        await self.subscribe()
        self.owner.hang_up()
        self.assertIsInstance(await self.next(), Disconnected)
        self.owner.post(posted(2, 3002))
        await self.subscribe()
        self.assertEqual(await self.next(), Posted(SESSION, 2, posted(2, 3002)))
        self.assertEqual(self.owner.subscriptions, 2)


class Act(LinkCase):
    target = ReplyTarget(SESSION, "invented-key-2002", 1)

    async def test_reply_runs_on_the_notification(self):
        await self.subscribe()
        self.owner.answers = [EXECUTED, REJECTED]
        self.assertEqual(
            await self.notifications.reply(self.target, "invented answer"),
            Outcome(Ran.EXECUTED),
        )
        self.assertEqual(
            await self.notifications.reply(self.target, "invented other"),
            Outcome(Ran.FAILED, "rejected", "unknown key"),
        )
        self.assertEqual(
            self.owner.replies[0],
            {
                "session": SESSION,
                "key": "invented-key-2002",
                "action": 1,
                "text": "invented answer",
            },
        )

    async def test_action_without_text_runs_on_the_notification(self):
        await self.subscribe()
        outcome = await self.notifications.act(SESSION, "invented-key-2002", 0)
        self.assertEqual(outcome, Outcome(Ran.EXECUTED))
        self.assertEqual(
            self.owner.acts,
            [{"session": SESSION, "key": "invented-key-2002", "action": 0}],
        )

    async def test_nothing_is_sent_without_a_connection(self):
        with self.assertRaises(NotSent):
            await self.notifications.reply(self.target, "invented answer")

    async def test_media_is_read_in_pieces(self):
        await self.subscribe()
        data = picture(400_000)
        event = posted(1, 3001, media=ready("invented-media", data))
        self.owner.hold(event, {"invented-media": data})
        self.owner.post(event)
        arrived = await self.next()
        assert isinstance(arrived, Posted)
        described = ready("invented-media", data)
        media = Media("invented-media", described["sha256"], len(data), "image/jpeg")
        self.assertEqual(await self.notifications.media(arrived, media), data)
        self.assertEqual(len(self.owner.reads), 3)


if __name__ == "__main__":
    unittest.main()
