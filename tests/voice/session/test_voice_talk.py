import asyncio
import unittest
from collections.abc import AsyncIterator
from unittest import mock

from audio_helper.clock import Clock
from fakewire import PIECE_S, RATE, SAMPLES, Phone, piece

from puppetroid.call_client.audio import Audio
from puppetroid_voice.phone import Account, Piece, Resumed, Spoken, Talk, Why
from puppetroid_voice.sound import Sound
from puppetroid_voice.speech import Context
from puppetroid_voice.trace import Trace


class Scene(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock

    async def asyncSetUp(self) -> None:
        self.phone = Phone()
        self.others: asyncio.Queue[Audio | None] = asyncio.Queue()
        self.talk = Talk(self.phone.audio, self._others(), Trace())
        self.heard: list[bytes | Account | Resumed] = []
        self.at = 0
        self.listens = asyncio.Event()
        self.listens.set()
        self.hearing = asyncio.create_task(self._hear())
        self.carrying = asyncio.create_task(self.talk.carry())
        self.addAsyncCleanup(self._stop)
        await asyncio.sleep(0)

    async def _others(self) -> AsyncIterator[Audio]:
        while (audio := await self.others.get()) is not None:
            yield audio

    async def _hear(self) -> None:
        async for heard in self.talk.hears():
            self.heard.append(heard)
            await self.listens.wait()

    async def _stop(self) -> None:
        self.hearing.cancel()
        self.carrying.cancel()
        await asyncio.gather(self.hearing, self.carrying, return_exceptions=True)

    def begins(self, name: str, kept: bool = False) -> Context:
        contexts = self.talk.contexts
        if (last := contexts.open) is not None:
            contexts.end(last.name, last.kept)
        self.at += 1
        context = contexts.begin(name, kept, self.at)
        assert context is not None
        return context

    async def says(
        self, *numbers: int, name: str = "a", kept: bool = False
    ) -> list[bool]:
        context = self.talk.contexts.of(name) or self.begins(name, kept)
        context.made += len(numbers) * SAMPLES
        said = [
            await self.talk.say(Piece(context, Sound(RATE, piece(number))))
            for number in numbers
        ]
        await asyncio.sleep(0)
        return said

    def interrupts(self) -> tuple[Spoken, ...]:
        self.at += 1
        account = self.talk.cut(self.at)
        assert account is not None
        self.talk.contexts.passes(self.at)
        return account.spoken

    def count(self, name: str = "a") -> tuple[int, int]:
        context = self.talk.contexts.of(name)
        assert context is not None
        return context.sent, context.heard

    async def breaks(self) -> None:
        self.phone.audio.break_off()
        await asyncio.sleep(0.001)

    async def comes_back(self, rate: int = RATE) -> None:
        self.phone = Phone(rate, resumed=True)
        self.others.put_nowait(self.phone.audio)
        await asyncio.sleep(0.001)

    def now(self) -> float:
        return asyncio.get_running_loop().time()


class Speaking(Scene):
    async def test_sound_goes_out_as_it_is_played_with_a_lead_of_a_quarter_second(self):
        begun = self.now()
        speaking = asyncio.create_task(self.says(*range(1, 26)))
        for _ in range(25):
            await asyncio.sleep(PIECE_S)
            self.phone.takes(1)
        self.assertEqual(await speaking, [True] * 25)
        self.assertEqual(self.phone.socket.sounds, list(range(1, 26)))
        times = [
            at - begun
            for what, at in zip(
                self.phone.socket.wrote, self.phone.socket.at, strict=True
            )
            if isinstance(what, int)
        ]
        for number, at in enumerate(times):
            self.assertAlmostEqual(at, max(0, number * PIECE_S - 0.25), places=3)

    async def test_each_piece_is_followed_by_its_mark(self):
        await self.says(1, 2)
        self.assertEqual(self.phone.socket.wrote, [1, "mark", 2, "mark"])

    async def test_a_phone_that_takes_no_sound_gets_a_second_of_it_and_no_more(self):
        speaking = asyncio.create_task(self.says(*range(1, 76)))
        await asyncio.sleep(20)
        self.assertEqual(self.phone.socket.sounds, list(range(1, 27)))
        self.assertFalse(speaking.done())
        self.phone.takes(26)
        begun = self.now()
        for _ in range(49):
            await asyncio.sleep(PIECE_S)
            self.phone.takes(1)
        await speaking
        self.assertEqual(self.phone.socket.sounds, list(range(1, 76)))
        self.assertLess(self.now() - begun, 49 * PIECE_S + 0.01)

    async def test_the_end_of_an_utterance_waits_for_its_last_mark(self):
        await self.says(1, 2)
        silence = asyncio.create_task(self.talk.silence())
        self.phone.takes(1)
        await asyncio.sleep(30)
        self.assertFalse(silence.done())
        self.phone.takes(1)
        await asyncio.sleep(0.001)
        self.assertTrue(silence.done())


class Interrupted(Scene):
    async def test_a_clear_goes_out_once_and_tells_what_was_heard(self):
        await self.says(1, 2, 3)
        self.phone.takes(2)
        await asyncio.sleep(0)
        self.assertEqual(self.interrupts(), (Spoken("a", 3 * SAMPLES, 2 * SAMPLES),))
        self.assertEqual(self.interrupts(), ())
        await asyncio.sleep(0.001)
        self.assertEqual(self.phone.socket.wrote.count("clear"), 1)

    async def test_a_mark_that_is_back_counts_at_a_clear_in_the_same_step(self):
        await self.says(1, 2)
        self.phone.takes(1)
        self.assertEqual(self.interrupts(), (Spoken("a", 2 * SAMPLES, SAMPLES),))

    async def test_what_none_may_drop_stays_on_the_phone_when_nothing_else_is(self):
        await self.says(1, kept=True)
        resting = asyncio.create_task(self.says(*range(2, 12)))
        await asyncio.sleep(0.001)
        self.assertEqual(self.interrupts(), ())
        await asyncio.sleep(0.001)
        self.assertNotIn("clear", self.phone.socket.wrote)
        await resting
        self.assertEqual(self.phone.socket.sounds, list(range(1, 12)))

    async def test_no_clear_goes_out_when_all_has_left(self):
        await self.says(1)
        self.phone.takes(1)
        await asyncio.sleep(0)
        self.assertEqual(self.interrupts(), (Spoken("a", SAMPLES, SAMPLES),))
        await asyncio.sleep(0.001)
        self.assertNotIn("clear", self.phone.socket.wrote)

    async def test_a_sound_under_way_does_not_hold_the_clear_up(self):
        self.phone.socket.flows.clear()
        await self.says(1)
        self.assertEqual(self.interrupts(), (Spoken("a", SAMPLES, 0),))
        await asyncio.sleep(0)
        self.assertEqual(self.phone.socket.wrote, [1, "clear"])
        self.phone.socket.flows.set()
        await self.says(2, name="b")
        await asyncio.sleep(0.001)
        self.assertEqual(self.phone.socket.wrote, [1, "clear", 2, "mark"])

    async def test_a_mark_under_way_does_not_hold_the_clear_up(self):
        socket = self.phone.socket
        writes = socket.send_json

        async def stalls(order: dict[str, str]) -> None:
            socket.flows.clear()
            await writes(order)

        with mock.patch.object(socket, "send_json", stalls):
            await self.says(1)
            await asyncio.sleep(0.001)
        self.interrupts()
        await asyncio.sleep(0)
        self.assertEqual(socket.wrote, [1, "mark", "clear"])

    async def test_new_sound_waits_for_a_clear_under_way(self):
        await self.says(1)
        self.phone.socket.flows.clear()
        self.interrupts()
        speaking = asyncio.create_task(self.says(2, name="b"))
        await asyncio.sleep(1)
        self.assertEqual(self.phone.socket.wrote, [1, "mark", "clear"])
        self.phone.socket.flows.set()
        self.assertEqual(await speaking, [True])

    async def test_a_piece_that_rests_wakes_at_the_clear(self):
        await self.says(*range(1, 8))
        begun = self.now()
        resting = asyncio.create_task(self.says(8))
        await asyncio.sleep(0.001)
        self.assertFalse(resting.done())
        self.interrupts()
        self.assertEqual(await resting, [False])
        await self.says(9, name="b")
        self.assertAlmostEqual(self.now() - begun, 0.001)
        self.assertEqual(self.phone.socket.wrote[-3:], ["clear", 9, "mark"])

    async def test_a_piece_of_a_cut_answer_that_comes_late_is_not_said(self):
        await self.says(1)
        self.interrupts()
        self.assertEqual(await self.says(2), [False])
        await asyncio.sleep(0.001)
        self.assertEqual(self.phone.socket.sounds, [1])

    async def test_the_end_of_an_utterance_does_not_wait_after_a_clear(self):
        await self.says(1)
        silence = asyncio.create_task(self.talk.silence())
        await asyncio.sleep(0)
        self.interrupts()
        await asyncio.wait_for(silence, 1)

    async def test_the_marks_that_a_clear_brings_back_are_no_heard_sound(self):
        await self.says(1, 2)
        self.interrupts()
        self.phone.takes(2)
        await self.says(3, name="b")
        self.assertEqual(self.interrupts(), (Spoken("b", SAMPLES, 0),))
        self.assertEqual(self.count("a"), (2 * SAMPLES, 0))


class Kept(Scene):
    async def test_kept_sound_under_way_at_a_clear_is_followed_by_its_mark(self):
        await self.says(1)
        self.phone.takes(1)
        await asyncio.sleep(0)
        self.phone.socket.flows.clear()
        saying = asyncio.create_task(self.says(2, name="notice", kept=True))
        await asyncio.sleep(0.001)
        self.assertEqual(self.interrupts(), ())
        self.phone.socket.flows.set()
        self.assertEqual(await saying, [True])
        await asyncio.sleep(0.001)
        self.assertEqual(self.phone.socket.wrote, [1, "mark", 2, "mark"])

    async def test_what_was_cut_after_a_break_is_not_waited_for(self):
        await self.says(1, name="notice", kept=True)
        await self.says(2, 3)
        await self.breaks()
        self.phone = Phone(resumed=True)
        self.phone.socket.flows.clear()
        self.others.put_nowait(self.phone.audio)
        await asyncio.sleep(0.001)
        self.assertEqual(self.interrupts(), (Spoken("a", 2 * SAMPLES, 0),))
        self.phone.socket.flows.set()
        await asyncio.sleep(0.001)
        self.assertEqual(self.phone.socket.wrote, [1, "mark"])
        self.phone.takes(1)
        await asyncio.wait_for(self.talk.silence(), 1)

    async def test_kept_speech_counts_what_was_played_on_both_sides_of_a_break(self):
        await self.says(1, 2, 3, name="notice", kept=True)
        await self.says(4)
        self.phone.takes(1)
        await self.breaks()
        self.phone = Phone(resumed=True)
        self.phone.socket.flows.clear()
        self.others.put_nowait(self.phone.audio)
        await asyncio.sleep(0.001)
        self.assertEqual(self.interrupts(), (Spoken("a", SAMPLES, 0),))
        self.phone.socket.flows.set()
        await asyncio.sleep(0.001)
        self.assertEqual(self.phone.socket.sounds, [2, 3])
        self.assertEqual(self.count("notice"), (3 * SAMPLES, SAMPLES))
        self.phone.takes(2)
        await asyncio.wait_for(self.talk.silence(), 1)
        self.assertEqual(self.count("notice"), (3 * SAMPLES, 3 * SAMPLES))

    async def test_kept_speech_that_goes_out_again_counts_once(self):
        await self.says(1)
        await self.says(2, 3, name="notice", kept=True)
        self.interrupts()
        await asyncio.sleep(0.001)
        self.assertEqual(self.phone.socket.sounds, [1, 2, 3, 2, 3])
        self.phone.takes(5)
        await asyncio.wait_for(self.talk.silence(), 1)
        self.assertEqual(self.count("notice"), (2 * SAMPLES, 2 * SAMPLES))


class Broken(Scene):
    async def test_what_had_not_left_is_said_again_on_the_next_audio(self):
        await self.says(1, 2, 3, 4)
        self.phone.takes(2)
        await self.breaks()
        speaking = asyncio.create_task(self.says(5))
        await asyncio.sleep(2)
        await self.comes_back()
        await speaking
        self.assertEqual(self.phone.socket.wrote, [3, "mark", 4, "mark", 5, "mark"])
        self.phone.takes(3)
        await asyncio.wait_for(self.talk.silence(), 1)
        self.assertEqual(self.count(), (5 * SAMPLES, 5 * SAMPLES))

    async def test_sound_whose_mark_is_false_was_not_heard(self):
        await self.says(1, 2, 3)
        self.phone.takes(1)
        await self.breaks()
        self.assertEqual(self.interrupts(), (Spoken("a", 3 * SAMPLES, SAMPLES),))
        await self.comes_back()
        self.assertEqual(self.phone.socket.wrote, [])

    async def test_a_break_that_the_program_sees_late_proves_no_sound(self):
        self.listens.clear()
        self.phone.audio.put(b"\1\0")
        await self.says(1, 2)
        self.phone.audio.break_off()
        await asyncio.sleep(1)
        self.assertEqual(self.interrupts(), (Spoken("a", 2 * SAMPLES, 0),))

    async def test_an_audio_that_breaks_while_sound_is_said_again(self):
        await self.says(1, 2, 3)
        await self.breaks()
        await self.comes_back()
        self.phone.takes(1)
        await self.breaks()
        await self.comes_back()
        self.assertEqual(self.phone.socket.sounds, [2, 3])

    async def test_the_sound_after_a_break_has_the_lead_again(self):
        await self.says(1, 2, 3, 4)
        await self.breaks()
        await asyncio.sleep(3)
        await self.comes_back()
        begun = self.now()
        await self.says(5, 6, 7, 8)
        self.assertAlmostEqual(self.now() - begun, 7 * PIECE_S - 0.25, places=2)

    async def test_a_socket_that_takes_no_sound_does_not_keep_the_caller_unheard(self):
        await self.says(1, 2, 3)
        await self.breaks()
        self.phone = Phone(resumed=True)
        self.phone.socket.flows.clear()
        self.others.put_nowait(self.phone.audio)
        self.phone.audio.put(b"\5\0")
        await asyncio.sleep(0.001)
        resumed, sound = self.heard
        assert isinstance(resumed, Resumed)
        self.assertEqual(resumed.again_s, 3 * PIECE_S)
        self.assertEqual(sound, b"\5\0")

    async def test_what_is_said_again_goes_out_at_the_pace_of_all_sound(self):
        await self.says(*range(1, 21))
        await self.breaks()
        await self.comes_back()
        begun = self.now()
        await asyncio.sleep(2)
        self.assertEqual(self.phone.socket.sounds, list(range(1, 21)))
        last = self.phone.socket.at[-1] - begun
        self.assertAlmostEqual(last, 19 * PIECE_S - 0.25, places=2)

    async def test_another_rate_takes_over_what_was_heard(self):
        await self.says(1, 2, 3)
        self.phone.takes(1)
        await self.breaks()
        await self.comes_back(rate=8000)
        assert self.talk.after is not None
        after = Talk(self.talk.after, self._others(), Trace(), self.talk).hears()
        lost = await anext(after)
        self.assertEqual(lost, Account(RATE, (Spoken("a", 3 * SAMPLES, SAMPLES),)))
        self.assertIsInstance(await anext(after), Resumed)
        await after.aclose()

    async def test_it_says_how_long_the_caller_was_not_heard(self):
        self.phone.audio.put(b"\1\0")
        await asyncio.sleep(0)
        await asyncio.sleep(1)
        await self.breaks()
        await asyncio.sleep(0.5)
        await self.comes_back()
        self.phone.audio.put(b"\2\0")
        await asyncio.sleep(0)
        before, resumed, after = self.heard
        self.assertEqual((before, after), (b"\1\0", b"\2\0"))
        assert isinstance(resumed, Resumed)
        self.assertAlmostEqual(resumed.deaf_s, 1.5, places=2)
        self.assertEqual(resumed.again_s, 0)

    async def test_two_breaks_without_a_word_between_them_are_one_silence(self):
        self.phone.audio.put(b"\1\0")
        for _ in range(2):
            await self.breaks()
            await asyncio.sleep(1)
            await self.comes_back()
        *_, last = self.heard
        assert isinstance(last, Resumed)
        self.assertAlmostEqual(last.deaf_s, 2, places=1)

    async def test_it_says_how_much_of_its_own_sound_goes_out_again(self):
        await self.says(1, 2, 3)
        self.phone.takes(1)
        await self.breaks()
        await self.comes_back()
        (resumed,) = self.heard
        assert isinstance(resumed, Resumed)
        self.assertEqual(resumed.again_s, 2 * PIECE_S)

    async def test_another_rate_ends_the_talk_and_leaves_the_audio_to_the_next(self):
        await self.says(1)
        silence = asyncio.create_task(self.talk.silence())
        await self.breaks()
        await self.comes_back(rate=8000)
        await asyncio.wait_for(self.hearing, 1)
        await asyncio.wait_for(silence, 1)
        self.assertIs(self.talk.after, self.phone.audio)
        self.assertIs(self.talk.over.result(), Why.GONE)
        self.assertEqual(await self.says(2), [False])
        self.assertEqual(self.phone.socket.wrote, [])

    async def test_the_end_of_the_call_lets_go_of_all_that_waits(self):
        speaking = asyncio.create_task(self.says(*range(1, 76)))
        await asyncio.sleep(5)
        self.others.put_nowait(None)
        await self.breaks()
        self.assertFalse((await asyncio.wait_for(speaking, 1))[-1])
        self.assertIsNone(self.talk.after)


if __name__ == "__main__":
    unittest.main()
