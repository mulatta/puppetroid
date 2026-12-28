import asyncio
import socket
import unittest
from unittest import mock

from audio_helper import clock

from puppetroid import audio
from puppetroid.adapter import frames
from puppetroid.adapter.frames import (
    Audio,
    Carried,
    Clear,
    Frame,
    Given,
    Mark,
    Start,
    Stop,
)
from puppetroid.audio import CallAudio, Cause, Line, Lost, Talk, Turn
from puppetroid.socket import Wire, carried
from puppetroid.tell import CarriedNothing, tell

RATE = 8000
SECOND = RATE * 2


class End:
    def __init__(self) -> None:
        self.sent: list[Frame] = []
        self.closed = False
        self.aborted = False

    def send(self, frame: Frame) -> bool:
        assert not self.closed
        self.sent.append(frame)
        return True

    def close(self) -> None:
        self.closed = True

    def abort(self) -> None:
        self.aborted = True

    def take(self) -> list[Frame]:
        sent, self.sent = self.sent, []
        return sent


class Lines(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.line = Line()
        self.phone = End()
        self.adapter = End()
        self.call = CallAudio()
        self.ended: list[Cause] = []

    def hang_up(self, cause: Cause, why: str) -> None:
        self.ended.append(cause)

    def received(self, frame: Frame) -> None:
        assert self.line.link is not None
        self.line.received(self.line.link, frame)

    def talking(self, given: bool = False) -> Talk:
        talk = self.line.open(self.call, lambda: True, given)
        assert isinstance(talk, Talk)
        talk.begin(self.adapter)
        return talk

    def carrying(self, given: bool = False) -> Talk:
        self.line.plug(self.phone)
        self.received(Start(RATE))
        self.line.began(self.call, self.hang_up)
        talk = self.talking(given)
        self.received(Audio(b"\x01\x00"))
        self.assertEqual(self.adapter.take(), [Start(RATE), Audio(b"\x01\x00")])
        self.assertEqual(self.phone.take(), [Audio(bytes(2))])
        return talk

    def heard(self, size: int) -> list[Frame]:
        self.received(Audio(bytes(size)))
        [spoken] = self.phone.take()
        assert isinstance(spoken, Audio)
        self.assertEqual(len(spoken.samples), size)
        got = self.adapter.take()
        self.assertEqual(got.pop(0), Audio(bytes(size)))
        return [spoken, *got]


class Clock(Lines):
    async def test_each_chunk_of_the_link_gets_one_of_its_size(self):
        talk = self.carrying()
        talk.told(Audio(b"\x01\x02\x03\x04\x05\x06"))
        self.assertEqual(self.heard(4), [Audio(b"\x01\x02\x03\x04")])
        self.assertEqual(self.heard(4), [Audio(b"\x05\x06\x00\x00")])
        self.assertEqual(self.heard(2), [Audio(b"\x00\x00")])

    async def test_audio_of_several_frames_fills_one_chunk(self):
        talk = self.carrying()
        for samples in (b"\x01\x02", b"\x03\x04", b"\x05\x06"):
            talk.told(Audio(samples))
        self.assertEqual(self.heard(4), [Audio(b"\x01\x02\x03\x04")])
        self.assertEqual(self.phone.take(), [])

    async def test_a_link_without_a_call_gets_silence(self):
        self.line.plug(self.phone)
        self.received(Start(RATE))
        self.received(Audio(b"\x01\x02"))
        self.assertEqual(self.phone.take(), [Audio(bytes(2))])

    async def test_an_adapter_hears_nothing_before_the_call_is_active(self):
        self.line.plug(self.phone)
        self.received(Start(RATE))
        self.talking()
        self.received(Audio(b"\x01\x02"))
        self.assertEqual(self.adapter.take(), [])
        self.line.began(self.call, self.hang_up)
        self.received(Audio(b"\x03\x04"))
        self.assertEqual(self.adapter.take(), [Start(RATE), Audio(b"\x03\x04")])


class Told(Lines):
    async def test_an_adapter_that_asks_is_told_which_samples_each_chunk_took(self):
        talk = self.carrying(given=True)
        talk.told(Audio(b"\x01\x02\x03\x04\x05\x06"))
        talk.told(Mark("a"))
        self.received(Audio(b"\x09\x09\x09\x09"))
        self.assertEqual(self.phone.take(), [Audio(b"\x01\x02\x03\x04")])
        self.assertEqual(
            self.adapter.take(),
            [Given(b"\x01\x02\x03\x04"), Audio(b"\x09\x09\x09\x09")],
        )
        self.received(Audio(b"\x08\x08\x08\x08"))
        self.assertEqual(self.phone.take(), [Audio(b"\x05\x06\x00\x00")])
        self.assertEqual(
            self.adapter.take(),
            [Given(b"\x05\x06"), Audio(b"\x08\x08\x08\x08"), Mark("a")],
        )

    async def test_an_adapter_is_told_nothing_for_a_chunk_that_took_silence(self):
        self.carrying(given=True)
        self.received(Audio(b"\x09\x09"))
        self.assertEqual(self.phone.take(), [Audio(bytes(2))])
        self.assertEqual(self.adapter.take(), [Audio(b"\x09\x09")])

    async def test_an_adapter_is_told_nothing_of_what_it_cleared(self):
        talk = self.carrying(given=True)
        talk.told(Audio(b"\x01\x02\x03\x04"))
        self.received(Audio(b"\x09\x09"))
        talk.told(Clear())
        self.received(Audio(b"\x08\x08"))
        self.assertEqual(self.phone.take(), [Audio(b"\x01\x02"), Audio(bytes(2))])
        self.assertEqual(
            self.adapter.take(),
            [Given(b"\x01\x02"), Audio(b"\x09\x09"), Audio(b"\x08\x08")],
        )

    async def test_an_adapter_is_not_told_of_samples_that_a_closing_link_did_not_take(
        self,
    ):
        talk = self.carrying(given=True)
        local, peer = socket.socketpair()
        with peer:
            reader, writer = await asyncio.open_connection(sock=local)
            wire = Wire(writer)
            assert self.line.link is not None
            self.line.link.end = wire
            talk.told(Audio(b"ab"))
            reader.feed_data(frames.encode(Audio(b"xy")))
            writer.close()
            await writer.wait_closed()
            await carried(reader, wire, self.received)
            self.assertEqual(peer.recv(32), b"")
        self.assertEqual(self.adapter.take(), [Audio(b"xy")])

    async def test_an_adapter_that_asks_is_told_at_the_end_how_much_was_exchanged(
        self,
    ):
        for name, end in (
            ("the call ended", lambda talk: self.line.finished(self.call)),
            ("the adapter left", lambda talk: talk.close()),
            ("the link came back at another rate", lambda talk: self.other_rate()),
        ):
            with self.subTest(name):
                self.setUp()
                talk = self.carrying(given=True)
                talk.told(Audio(b"\x01\x02"))
                self.received(Audio(bytes(4)))
                self.received(Audio(bytes(6)))
                self.adapter.take()
                end(talk)
                self.assertEqual(self.adapter.sent, [Carried(1 + 2 + 3)])
                talk.close()
                self.assertEqual(self.adapter.sent, [Carried(1 + 2 + 3)])

    def other_rate(self) -> None:
        self.line.take(Turn.WAITS)
        self.received(Stop())
        self.received(Start(2 * RATE))
        self.line.take(Turn.CARRIES)
        self.received(Audio(bytes(2)))

    async def test_a_link_at_another_rate_closes_the_connection_in_order(self):
        self.carrying()
        self.other_rate()
        self.assertTrue(self.adapter.closed)
        self.assertFalse(self.adapter.aborted)
        self.assertIsNone(self.call.talk)

    async def test_a_connection_that_the_owner_drops_gets_nothing_more(self):
        talk = self.carrying(given=True)
        talk.told(Audio(b"\x01\x02"))
        talk.drop()
        self.assertTrue(self.adapter.aborted)
        self.assertIsNone(self.call.talk)
        talk.close()
        self.received(Audio(bytes(2)))
        self.assertEqual(self.adapter.take(), [])
        self.assertEqual(self.phone.take(), [Audio(bytes(2))])

    async def test_an_adapter_that_did_not_ask_is_not_told_how_much_was_exchanged(
        self,
    ):
        talk = self.carrying()
        self.received(Audio(bytes(4)))
        self.adapter.take()
        talk.close()
        self.assertEqual(self.adapter.take(), [])

    async def test_an_adapter_that_did_not_ask_gets_the_frames_of_before(self):
        talk = self.carrying()
        talk.told(Audio(b"\x01\x02"))
        self.received(Audio(b"\x09\x09"))
        self.assertEqual(self.phone.take(), [Audio(b"\x01\x02")])
        self.assertEqual(self.adapter.take(), [Audio(b"\x09\x09")])


class Marks(Lines):
    async def test_a_mark_comes_back_with_the_last_chunk_before_it(self):
        talk = self.carrying()
        talk.told(Audio(b"\x01\x02\x03\x04"))
        talk.told(Mark("a"))
        talk.told(Audio(b"\x05\x06"))
        talk.told(Mark("b"))
        self.assertEqual(self.heard(2), [Audio(b"\x01\x02")])
        self.assertEqual(self.heard(2), [Audio(b"\x03\x04"), Mark("a")])
        self.assertEqual(self.heard(4), [Audio(b"\x05\x06\x00\x00"), Mark("b")])
        self.assertEqual(self.heard(2), [Audio(b"\x00\x00")])

    async def test_a_mark_with_no_audio_before_it_comes_back_at_once(self):
        talk = self.carrying()
        talk.told(Mark("a"))
        self.assertEqual(self.adapter.take(), [Mark("a")])
        self.assertEqual(self.heard(2), [Audio(bytes(2))])

    async def test_clear_drops_the_audio_and_sends_each_mark_back_once(self):
        talk = self.carrying()
        for name in ("a", "b"):
            talk.told(Audio(b"\x01\x02"))
            talk.told(Mark(name))
        talk.told(Clear())
        self.assertEqual(self.adapter.take(), [Mark("a"), Mark("b")])
        self.assertEqual(self.heard(4), [Audio(bytes(4))])
        talk.told(Audio(b"\x05\x06"))
        self.assertEqual(self.heard(2), [Audio(b"\x05\x06")])


class Limits(Lines):
    async def test_sixty_seconds_are_held_and_one_sample_more_is_not(self):
        talk = self.carrying()
        for _ in range(60):
            talk.told(Audio(bytes(SECOND)))
        with self.assertRaises(Lost):
            talk.told(Audio(bytes(2)))

    async def test_audio_that_left_or_was_cleared_makes_room(self):
        talk = self.carrying()
        for _ in range(60):
            talk.told(Audio(bytes(SECOND)))
        self.heard(4)
        talk.told(Audio(bytes(4)))
        with self.assertRaises(Lost):
            talk.told(Audio(bytes(2)))
        talk.told(Clear())
        for _ in range(60):
            talk.told(Audio(bytes(SECOND)))

    async def test_marks_that_wait_have_a_limit_too(self):
        talk = self.carrying()
        talk.told(Audio(bytes(2)))
        for _ in range(audio.MAX_MARKS):
            talk.told(Mark("m"))
        with self.assertRaises(Lost):
            talk.told(Mark("m"))

    async def test_a_frame_that_an_adapter_may_not_send_is_refused(self):
        talk = self.carrying()
        for frame in (Start(RATE), Stop(), Given(bytes(2)), Carried(1)):
            with self.subTest(frame=frame), self.assertRaises(Lost):
                talk.told(frame)

    async def test_a_frame_before_start_is_refused(self):
        self.line.plug(self.phone)
        talk = self.talking()
        with self.assertRaises(Lost):
            talk.told(Audio(bytes(2)))

    async def test_a_frame_that_the_link_may_not_send_is_refused(self):
        self.line.plug(self.phone)
        for frame in (Audio(bytes(2)), Stop(), Mark("m"), Clear()):
            with self.subTest(frame=frame), self.assertRaises(Lost):
                self.received(frame)
        self.received(Start(RATE))
        for frame in (Start(RATE), Given(bytes(2)), Carried(1)):
            with self.subTest(frame=frame), self.assertRaises(Lost):
                self.received(frame)


class Ends(Lines):
    loop_factory = clock.Clock

    async def test_a_link_that_stops_or_goes_ends_the_call_once(self):
        for name, drop in (
            ("stop", lambda: self.received(Stop())),
            ("unplug", lambda: self.line.unplug(self.line.link)),
        ):
            with self.subTest(drop=name):
                self.setUp()
                self.carrying()
                drop()
                self.assertEqual(len(self.ended), 1)
                self.assertTrue(self.adapter.closed)
                self.line.unplug(self.line.link)
                self.assertEqual(len(self.ended), 1)
                self.assertEqual(
                    self.line.open(self.call, lambda: True), "no_audio_link"
                )

    async def test_a_call_that_ended_is_not_ended_again(self):
        self.carrying()
        self.line.finished(self.call)
        self.assertTrue(self.adapter.closed)
        self.line.unplug(self.line.link)
        self.assertEqual(self.ended, [])

    async def test_a_call_that_stays_without_audio_ends_after_the_wait(self):
        self.enterContext(mock.patch.object(audio, "WAIT", 0.02))
        self.line.plug(self.phone)
        self.received(Start(RATE))
        self.line.began(self.call, self.hang_up)
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.ended), 1)

    async def test_a_link_that_brings_no_audio_for_ten_seconds_ends_its_call(self):
        self.carrying()
        await asyncio.sleep(9.9)
        self.assertEqual(self.ended, [])
        await asyncio.sleep(0.2)
        self.assertEqual(self.ended, ["audio_link"])

    async def test_a_call_ends_once_its_audio_stops_for_the_wait(self):
        self.enterContext(mock.patch.object(audio, "WAIT", 0.2))
        self.carrying()
        for _ in range(4):
            await asyncio.sleep(0.1)
            self.received(Audio(bytes(2)))
        self.assertEqual(self.ended, [])
        await asyncio.sleep(0.3)
        self.assertEqual(self.ended, ["audio_link"])

    async def test_the_helper_is_told_of_a_call_that_its_link_carried_nothing_for(self):
        self.enterContext(mock.patch.object(audio, "WAIT", 0.2))
        self.carrying()
        await asyncio.sleep(0.3)
        self.assertEqual(self.ended, ["audio_link"])
        self.assertEqual(self.phone.take(), [tell(CarriedNothing())])

    async def test_a_call_that_ends_for_another_reason_tells_the_helper_nothing(self):
        self.enterContext(mock.patch.object(audio, "WAIT", 0.2))
        for name, end in (
            ("stop", lambda: self.received(Stop())),
            ("hold", lambda: self.line.take(Turn.LEFT_ON_HOLD)),
        ):
            with self.subTest(end=name):
                self.setUp()
                self.carrying()
                end()
                await asyncio.sleep(0.3)
                self.assertEqual(self.ended, ["audio_link"])
                self.assertEqual(self.phone.take(), [])


class Connections(Lines):
    async def test_one_connection_has_the_audio_of_a_call(self):
        first = self.carrying()
        first.told(Audio(b"\x01\x02"))
        self.assertEqual(self.line.open(self.call, lambda: True), "busy")
        first.close()
        self.adapter = End()
        self.talking()
        self.assertEqual(self.heard_first(4), [Audio(bytes(4))])

    def heard_first(self, size: int) -> list[Frame]:
        self.received(Audio(bytes(size)))
        self.assertEqual(self.adapter.take(), [Start(RATE), Audio(bytes(size))])
        return self.phone.take()

    async def test_no_link_gives_no_audio(self):
        self.assertEqual(self.line.open(self.call, lambda: True), "no_audio_link")

    async def test_a_call_that_ended_before_the_answer_closes_the_connection(self):
        self.line.plug(self.phone)
        talk = self.line.open(self.call, lambda: True)
        assert isinstance(talk, Talk)
        self.line.finished(self.call)
        talk.begin(self.adapter)
        self.assertTrue(self.adapter.closed)

    async def test_a_second_link_is_refused_while_the_first_is_connected(self):
        first = self.line.plug(self.phone)
        self.assertIsNone(self.line.plug(End()))
        self.line.unplug(first)
        self.assertTrue(self.phone.closed)
        self.assertIsNotNone(self.line.plug(End()))

    async def test_a_link_that_was_replaced_changes_nothing_any_more(self):
        old = self.line.plug(self.phone)
        assert old is not None
        self.line.unplug(old)
        self.phone = End()
        self.carrying()
        self.line.received(old, Stop())
        self.line.unplug(old)
        self.assertEqual(self.ended, [])

    async def test_the_bytes_are_counted_from_the_moment_the_call_is_active(self):
        self.line.plug(self.phone)
        self.received(Start(RATE))
        self.received(Audio(bytes(6)))
        self.assertIsNone(self.call.carried)
        self.line.began(self.call, self.hang_up)
        self.assertEqual(self.call.carried, 0)
        self.received(Audio(bytes(4)))
        self.assertEqual(self.call.carried, 4)


if __name__ == "__main__":
    unittest.main()
