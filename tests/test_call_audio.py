import asyncio
import concurrent.futures
import contextlib
import json
import unittest
from types import MappingProxyType
from typing import Any
from unittest import mock

from audio_helper.clock import Clock
from fakecompanion import WAIT, Phone, described
from fakelink import FakeLink
from test_bond import ENDS, HOST
from test_bond import PHONE as ADDRESS
from test_call_ops import CONFIG, NUMBER, OwnerSocket

from puppetroid import audio as audio_module
from puppetroid import companion
from puppetroid.adapter import Connection, Refused, calls, connect, frames
from puppetroid.adapter.calls import CallAudio, Failed
from puppetroid.adapter.frames import Audio, Carried, Given, Mark, Start
from puppetroid.bond import Bonds, Policy
from puppetroid.socket import Wire
from puppetroid.tell import LinkState, Moved, Want, tell

RATE = 8000
CHUNK = 320
ADAPTERS: dict[str, dict[str, Any]] = {
    "agent": {
        "device": "phone",
        "user": "agent",
        "requires": {"calls": True},
        "claims": ["calls"],
    },
    "reader": {"device": "phone", "user": "messenger", "requires": {"calls": True}},
}
LINKED: dict[str, Any] = {
    "version": 1,
    "devices": {"phone": {"calls": True, "audioLink": "audio"}},
    "adapters": ADAPTERS,
}


def tone(size: int, start: int = 0) -> bytes:
    return bytes((start + i) % 251 + 1 for i in range(size))


class Linked(OwnerSocket):
    config = LINKED
    fake_helper = True
    loop_factory = Clock

    async def asyncSetUp(self):
        await super().asyncSetUp()
        settled = self.recorded.audit.settled

        def written(id: int) -> concurrent.futures.Future[str | None]:
            future = settled(id)
            concurrent.futures.wait([future])
            return future

        self.enterContext(mock.patch.object(self.recorded.audit, "settled", written))

    async def up(self) -> Phone:
        phone = await super().up()
        if self.fake_helper and len(self.companion.starts) == 1:
            phone.calls()
        await self.plug_helper()
        return phone

    async def plug_helper(self) -> None:
        link = self.owner.audio_links.get("phone")
        if self.fake_helper and link is not None and link.helper is None:
            await self.owner.settle()

            def sent(frame: frames.Frame) -> None:
                if frame == tell(Want.UP):
                    asyncio.get_running_loop().call_soon(
                        link.told, tell(Moved(LinkState.IDLE))
                    )

            end = mock.Mock()
            end.send.side_effect = sent
            link.plug(end)
            link.bonds = Bonds(
                ADDRESS, frozenset({HOST}), MappingProxyType({HOST: Policy.FORBIDDEN})
            )
            link.told(tell(ENDS))

    def link(self) -> FakeLink:
        line = self.owner.companions["phone"].line
        assert line is not None
        return FakeLink(line)

    async def sounding(self) -> FakeLink:
        await self.plug_helper()
        link = self.link()
        link.start(RATE)
        self.assertEqual(await link.exchange(b"\x07\x07"), bytes(2))
        return link

    async def agent(self, name: str = "agent", user: str = "agent") -> Connection:
        self.users.connect_as(user)
        agent = await connect(name, self.socket)
        self.addAsyncCleanup(agent.close)
        return agent

    async def opened(
        self, agent: Connection, call: str = "c7", given: bool = False
    ) -> CallAudio:
        got = await asyncio.wait_for(calls.audio(agent, call, given=given), WAIT)
        assert isinstance(got, CallAudio), got
        self.addAsyncCleanup(got.close)
        return got

    async def active(self, agent: Connection, phone: Phone, call: str = "c7") -> None:
        phone.call(call, "ringing", NUMBER)
        await calls.subscribe(agent)
        self.assertEqual(await self.event(agent), calls.Ringing(call, NUMBER))
        answering = asyncio.create_task(calls.answer(agent, call))
        request = await self.asked(phone, "answer", call)
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await answering, calls.Executed())
        phone.call(call, "active", NUMBER)
        self.assertEqual(await self.event(agent), calls.Active(call))

    async def event(self, agent: Connection) -> calls.Event:
        return await asyncio.wait_for(calls.event(agent), WAIT)

    async def talking(
        self, given: bool = False
    ) -> tuple[Connection, Phone, FakeLink, CallAudio]:
        phone = await self.up()
        phone.calls()
        link = await self.sounding()
        agent = await self.agent()
        await self.active(agent, phone)
        audio = await self.opened(agent, given=given)
        self.assertEqual(await link.exchange(b"\x01\x00"), bytes(2))
        self.assertEqual(await self.frames(audio, 2), [Start(RATE), Audio(b"\x01\x00")])
        return agent, phone, link, audio

    async def frames(self, audio: CallAudio, count: int) -> list[frames.Frame | None]:
        return [await asyncio.wait_for(audio.read(), WAIT) for _ in range(count)]

    async def gone(self, audio: CallAudio) -> None:
        while await asyncio.wait_for(audio.read(), WAIT) is not None:
            pass

    async def logged(self, text: str) -> None:
        async with asyncio.timeout(WAIT):
            while text not in self.stderr.getvalue():
                await asyncio.sleep(0.005)

    async def settle(self, phone: Phone, op: str, outcome: str = "executed") -> None:
        request = await self.asked(phone, op, "c7")
        phone.send(type="result", id=request["id"], outcome=outcome)

    async def ended_once(self, phone: Phone) -> None:
        await self.settle(phone, "end")
        await self.quiet(phone)

    def listed(self, phone: Phone, state: str, **said: bool) -> None:
        phone.calls(described("c7", state, NUMBER, **said))

    async def unread(self) -> tuple[Connection, Phone, FakeLink, CallAudio]:
        agent, phone, link, audio = await self.talking()
        line = self.owner.companions["phone"].line
        assert line is not None and line.live is not None
        talk = line.live.call.talk
        assert talk is not None and isinstance(talk.end, Wire)
        writer = talk.end.writer
        audio._reading.pause_reading()
        async with asyncio.timeout(WAIT):
            while not writer.transport.get_write_buffer_size():
                await link.exchange(bytes(CHUNK))
        await link.exchange(tone(CHUNK))
        return agent, phone, link, audio

    async def closing(self) -> None:
        line = self.owner.companions["phone"].line
        assert line is not None and line.live is not None
        async with asyncio.timeout(WAIT):
            while line.live.call.talk is not None:
                await asyncio.sleep(0.005)

    async def served(self) -> None:
        again = await self.agent()
        await calls.subscribe(again)
        await again.close()

    async def heard(self, audio: CallAudio) -> bytes:
        audio._reading.resume_reading()
        heard = b""
        with contextlib.suppress(frames.FrameError):
            while (frame := await asyncio.wait_for(audio.read(), WAIT)) is not None:
                if isinstance(frame, Audio):
                    heard += frame.samples
        return heard


class Carry(Linked):
    async def test_what_each_side_sent_arrives_whole_and_in_order(self):
        _, _, link, audio = await self.talking()
        said = tone(CHUNK * 20)
        await audio.play(said)
        await audio.mark("said")
        reached, sent, got = b"", b"", b""
        async with asyncio.timeout(WAIT):
            while len(reached.replace(b"\0", b"")) < len(said):
                sent += (chunk := tone(CHUNK, len(sent)))
                reached += await link.exchange(chunk)
            while (frame := await audio.read()) != Mark("said"):
                assert isinstance(frame, Audio)
                got += frame.samples
        self.assertEqual(got, sent)
        self.assertEqual(reached.replace(b"\0", b""), said)

    async def test_an_adapter_that_asks_is_told_which_of_its_samples_left(self):
        _, _, link, audio = await self.talking(given=True)
        said = tone(CHUNK * 20)
        await audio.play(said)
        await audio.mark("said")
        reached, sent, got, given = b"", b"", b"", b""
        async with asyncio.timeout(WAIT):
            while len(reached.replace(b"\0", b"")) < len(said):
                sent += (chunk := tone(CHUNK, len(sent)))
                reached += await link.exchange(chunk)
            while (frame := await audio.read()) != Mark("said"):
                match frame:
                    case Given(samples):
                        given += samples
                    case Audio(samples):
                        got += samples
                        given = given.ljust(len(got), b"\0")
        self.assertEqual(got, sent)
        self.assertEqual(reached.replace(b"\0", b""), said)
        self.assertEqual(given, reached)

    async def test_an_adapter_that_ends_its_side_reads_the_rest_and_then_the_count(
        self,
    ):
        agent, _, link, audio = await self.talking(given=True)
        await audio.play(tone(CHUNK))
        reached = b""
        for _ in range(3):
            reached += await link.exchange(tone(CHUNK))
        audio.finish()
        rest: list[frames.Frame] = []
        async with asyncio.timeout(WAIT):
            while (frame := await audio.read()) is not None:
                rest.append(frame)
        self.assertEqual(rest[-1], Carried(1 + 3 * CHUNK // 2))
        heard = b"".join(f.samples for f in rest if isinstance(f, Audio))
        self.assertEqual(heard, tone(CHUNK) * 3)
        given = b"".join(f.samples for f in rest if isinstance(f, Given))
        self.assertEqual(given, reached.replace(b"\0", b""))
        self.assertEqual(await link.exchange(tone(CHUNK)), bytes(CHUNK))
        await self.opened(agent)

    async def test_clear_ends_a_long_tone_and_each_mark_comes_back_once(self):
        _, _, link, audio = await self.talking()
        await audio.play(b"\x11" * RATE * 2 * 30)
        await audio.mark("tone")
        await audio.clear()
        await audio.mark("cleared")
        self.assertEqual(await self.frames(audio, 2), [Mark("tone"), Mark("cleared")])
        self.assertEqual(await link.exchange(tone(CHUNK)), bytes(CHUNK))
        self.assertEqual(await self.frames(audio, 1), [Audio(tone(CHUNK))])

    async def test_the_link_gets_silence_when_no_adapter_has_the_audio(self):
        _, _, link, audio = await self.talking()
        await audio.play(b"\x11" * RATE * 2 * 30)
        async with asyncio.timeout(WAIT):
            while await link.exchange(b"\x01\x00") == bytes(2):
                pass
            await audio.close()
            while await link.exchange(b"\x01\x00") != bytes(2):
                pass
        self.assertEqual(await link.exchange(tone(CHUNK)), bytes(CHUNK))

    async def test_an_adapter_that_closed_its_audio_opens_it_again(self):
        agent, phone, link, audio = await self.talking()
        await audio.close()
        again = await self.opened(agent)
        await link.exchange(b"\x02\x00")
        self.assertEqual(await self.frames(again, 2), [Start(RATE), Audio(b"\x02\x00")])
        await self.quiet(phone)

    async def test_audio_starts_when_the_call_is_active_and_not_before(self):
        phone = await self.up()
        link = await self.sounding()
        agent = await self.agent()
        phone.call("c7", "ringing", NUMBER)
        await calls.subscribe(agent)
        await self.event(agent)
        answering = asyncio.create_task(calls.answer(agent, "c7"))
        request = await self.asked(phone, "answer", "c7")
        audio = await self.opened(agent)
        await link.exchange(b"\x05\x05")
        phone.send(type="result", id=request["id"], outcome="executed")
        await answering
        phone.call("c7", "active", NUMBER)
        await self.event(agent)
        await link.exchange(b"\x06\x06")
        self.assertEqual(await self.frames(audio, 2), [Start(RATE), Audio(b"\x06\x06")])

    async def test_the_answer_comes_before_the_first_frame(self):
        phone = await self.up()
        link = await self.sounding()
        agent = await self.agent()
        await self.active(agent, phone)
        settled = self.recorded.audit.settled
        slow: asyncio.Future[None] = asyncio.get_running_loop().create_future()

        def held(id: int) -> Any:
            last = self.recorded.records()[-1]
            return slow if last.get("op") == "call.audio" else settled(id)

        with (
            mock.patch.object(self.recorded.audit, "settled", held),
            mock.patch.object(asyncio, "wrap_future", self.wrapped),
        ):
            opening = asyncio.create_task(self.opened(agent))
            async with asyncio.timeout(WAIT):
                while self.recorded.records()[-1].get("op") != "call.audio":
                    await asyncio.sleep(0.005)
            await link.exchange(b"\x01\x01")
            slow.set_result(None)
            audio = await opening
        await link.exchange(b"\x02\x02")
        self.assertEqual(await self.frames(audio, 2), [Start(RATE), Audio(b"\x02\x02")])

    @staticmethod
    def wrapped(future: Any) -> Any:
        return future if isinstance(future, asyncio.Future) else WRAP(future)

    async def test_the_call_ends_and_the_audio_connection_closes(self):
        agent, phone, link, audio = await self.talking()
        phone.call("c7", "ended", NUMBER, cause="remote", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "remote"))
        self.assertEqual(await self.frames(audio, 1), [None])
        self.assertEqual(await link.exchange(tone(CHUNK)), bytes(CHUNK))
        await self.quiet(phone)


WRAP = asyncio.wrap_future


class Refuse(Linked):
    async def test_a_call_that_the_owner_does_not_know(self):
        await self.up()
        await self.sounding()
        self.assertEqual(
            await calls.audio(await self.agent(), "c7"), Failed("unknown_call")
        )

    async def test_a_call_that_no_adapter_answered(self):
        phone = await self.up()
        await self.sounding()
        agent = await self.agent()
        await calls.subscribe(agent)
        phone.call("c7", "ringing", NUMBER)
        await self.event(agent)
        self.assertEqual(await calls.audio(agent, "c7"), Failed("not_holder"))
        phone.call("c7", "active", NUMBER)
        await self.event(agent)
        self.assertEqual(await calls.audio(agent, "c7"), Failed("not_holder"))

    async def test_an_adapter_without_the_claim_and_one_that_got_it_later(self):
        await self.talking()
        reader = await self.agent("reader", "messenger")
        with self.assertRaises(Refused) as refused:
            await calls.audio(reader, "c7")
        self.assertEqual(
            str(refused.exception), "adapter 'reader' holds no claim calls"
        )
        self.reclaim()
        self.assertEqual(await calls.audio(reader, "c7"), Failed("not_holder"))

    def reclaim(self) -> None:
        adapters = {
            name: spec | {"claims": ["calls"] if name == "reader" else []}
            for name, spec in ADAPTERS.items()
        }
        self.path.write_text(json.dumps(LINKED | {"adapters": adapters}))
        self.assertTrue(self.owner.load())

    async def test_an_adapter_that_lost_the_claim_hears_nothing_more(self):
        _, _, link, audio = await self.talking()
        self.reclaim()
        await link.exchange(tone(CHUNK))
        self.assertEqual(await self.frames(audio, 1), [None])

    async def test_an_adapter_that_lost_the_claim_says_nothing_more(self):
        _, _, link, audio = await self.talking()
        self.reclaim()
        await audio.play(b"\x11" * CHUNK)
        self.assertEqual(await self.frames(audio, 1), [None])
        self.assertEqual(await link.exchange(tone(CHUNK)), bytes(CHUNK))

    async def test_the_audio_of_an_adapter_that_lost_the_claim_is_dropped(self):
        _, _, link, audio = await self.talking()
        self.addCleanup(audio._writer.transport.abort)
        await audio.play(b"\x11" * RATE * 2 * 30)
        async with asyncio.timeout(WAIT):
            while await link.exchange(b"\x01\x00") != b"\x11\x11":
                pass
        await link.exchange(bytes(60000))
        self.reclaim()
        self.assertEqual(await link.exchange(tone(CHUNK)), bytes(CHUNK))

    async def test_an_adapter_that_moved_to_another_device_hears_nothing_more(self):
        _, _, link, audio = await self.talking()
        devices = LINKED["devices"] | {"tablet": {"calls": True}}
        adapters = {"agent": ADAPTERS["agent"] | {"device": "tablet"}}
        self.path.write_text(
            json.dumps(LINKED | {"devices": devices, "adapters": adapters})
        )
        self.assertTrue(self.owner.load())
        await link.exchange(tone(CHUNK))
        self.assertEqual(await self.frames(audio, 1), [None])

    async def test_a_user_that_is_no_longer_the_adapter_hears_nothing_more(self):
        _, _, link, audio = await self.talking()
        adapters = {"agent": ADAPTERS["agent"] | {"user": "radio"}}
        self.path.write_text(json.dumps(LINKED | {"adapters": adapters}))
        self.assertTrue(self.owner.load())
        await link.exchange(tone(CHUNK))
        self.assertEqual(await self.frames(audio, 1), [None])

    async def test_a_second_audio_connection_of_one_call(self):
        agent, _, link, audio = await self.talking()
        self.assertEqual(await calls.audio(agent, "c7"), Failed("busy"))
        await link.exchange(b"\x02\x00")
        self.assertEqual(await self.frames(audio, 1), [Audio(b"\x02\x00")])

    async def test_no_link(self):
        phone = await self.up()
        agent = await self.agent()
        await self.active(agent, phone)
        self.assertEqual(await calls.audio(agent, "c7"), Failed("no_audio_link"))

    async def test_a_connection_that_does_something_else(self):
        phone = await self.up()
        await self.sounding()
        agent = await self.agent()
        await self.active(agent, phone)
        with self.assertRaises(Refused):
            await agent.call("call.audio", call="c7")
        await self.opened(agent)


class Lose(Linked):
    async def test_an_adapter_that_sends_more_than_the_owner_holds(self):
        agent, phone, link, audio = await self.talking()
        with self.assertRaises(ConnectionError):
            await audio.play(bytes(RATE * 2 * 61))
            await self.gone(audio)
            raise ConnectionError
        await self.logged("adapter:agent lost its audio connection")
        self.assertEqual(await link.exchange(tone(CHUNK)), bytes(CHUNK))
        await self.opened(agent)
        await self.quiet(phone)

    async def test_an_adapter_that_does_not_read(self):
        agent, phone, link, _ = await self.talking()
        for _ in range(40):
            await link.exchange(bytes(60000))
        await self.logged("bytes of frames unread")
        await self.opened(agent)
        await self.quiet(phone)

    async def test_an_adapter_that_sends_no_frame(self):
        _, phone, link, audio = await self.talking()
        audio._writer.write(b'{"id": 9, "op": "call.end", "args": {}}\n')
        await self.gone(audio)
        await self.logged("adapter:agent lost its audio connection: unknown kind")
        self.assertEqual(await link.exchange(tone(CHUNK)), bytes(CHUNK))
        await self.quiet(phone)


class End(Linked):
    async def test_a_link_that_drops_ends_the_call_once(self):
        agent, phone, link, audio = await self.talking()
        link.drop()
        await self.ended_once(phone)
        self.assertEqual(await self.frames(audio, 1), [None])
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "audio_link"))
        self.assertEqual(self.calls()[-1]["why"], "audio_link")

    async def test_a_stop_ends_the_call_once(self):
        agent, phone, link, _ = await self.talking()
        link.stop()
        await self.ended_once(phone)
        self.assertEqual(await calls.audio(agent, "c7"), Failed("no_audio_link"))
        link.drop()
        await self.quiet(phone)

    async def test_a_link_that_drops_after_the_adapter_ended_sends_no_second_end(self):
        agent, phone, link, _ = await self.talking()
        ending = asyncio.create_task(calls.end(agent, "c7"))
        request = await self.asked(phone, "end", "c7")
        link.stop()
        await self.quiet(phone)
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await ending, calls.Executed())
        await self.quiet(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "adapter"))

    async def test_an_adapter_that_ends_a_call_the_owner_ends_sends_no_second_end(self):
        agent, phone, link, _ = await self.talking()
        link.stop()
        request = await self.asked(phone, "end", "c7")
        ending = asyncio.create_task(calls.end(agent, "c7"))
        await self.quiet(phone)
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await ending, calls.Executed())
        self.assertEqual(await calls.end(agent, "c7"), calls.Executed())
        await self.quiet(phone)

    async def test_a_call_that_ended_first_gets_no_end(self):
        agent, phone, link, _ = await self.talking()
        phone.call("c7", "ended", NUMBER, cause="remote", ms=900)
        await self.event(agent)
        link.stop()
        link.drop()
        await self.quiet(phone)

    async def ends_after_the_wait(self) -> None:
        self.enterContext(mock.patch.object(audio_module, "WAIT", 0.3))
        phone = await self.up()
        agent = await self.agent()
        await self.active(agent, phone)
        await self.quiet(phone)
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=300)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "audio_link"))

    async def test_a_call_without_a_link_ends_after_the_wait(self):
        await self.ends_after_the_wait()

    async def test_a_call_whose_link_does_not_start_ends_after_the_wait(self):
        self.link()
        await self.ends_after_the_wait()

    async def test_a_call_whose_link_carries_nothing_ends_after_the_wait(self):
        self.link().start(RATE)
        await self.ends_after_the_wait()

    async def test_an_end_that_the_companion_did_not_get_goes_over_the_next_link(self):
        _, phone, link, _ = await self.talking()
        link.stop()
        await self.asked(phone, "end", "c7")
        phone.close()
        phone = await self.up()
        self.listed(phone, "active", answered=True)
        await self.ended_once(phone)

    async def test_an_end_that_the_companion_refused_is_sent_again_when_asked(self):
        agent, phone, _, _ = await self.talking()
        for outcome in ("failed", "executed"):
            ending = asyncio.create_task(calls.end(agent, "c7"))
            await self.settle(phone, "end", outcome)
            await ending

    async def test_a_link_that_goes_silent_in_a_call_ends_it(self):
        self.enterContext(mock.patch.object(audio_module, "WAIT", 0.3))
        agent, phone, link, audio = await self.talking()
        for _ in range(4):
            await asyncio.sleep(0.1)
            await link.exchange(b"\x01\x00")
        await self.quiet(phone)
        await self.ended_once(phone)
        await self.gone(audio)
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "audio_link"))


class Second(Linked):
    async def picked_up(self, agent: Connection, phone: Phone) -> None:
        for state in ("ringing", "active"):
            phone.call("c8", state, NUMBER)
            await self.event(agent)

    async def hung_up(self, agent: Connection, phone: Phone) -> None:
        phone.call("c8", "ended", NUMBER, cause="remote", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c8", "remote"))

    async def test_the_holder_neither_hears_nor_speaks_in_a_second_call(self):
        agent, phone, link, audio = await self.talking()
        await audio.play(b"\x11\x11")
        await audio.mark("said")
        await audio.clear()
        self.assertEqual(await self.frames(audio, 1), [Mark("said")])
        await self.picked_up(agent, phone)
        await audio.play(b"\x22\x22")
        await audio.mark("waits")
        for _ in range(5):
            self.assertEqual(await link.exchange(b"\x55\x55"), bytes(2))
            await asyncio.sleep(0.01)
        await self.hung_up(agent, phone)
        self.assertEqual(await link.exchange(b"\x02\x00"), b"\x22\x22")
        self.assertEqual(
            await self.frames(audio, 2), [Audio(b"\x02\x00"), Mark("waits")]
        )
        phone.call("c7", "ended", NUMBER, cause="remote", ms=900)
        await self.event(agent)
        self.assertEqual(self.calls()[-1]["audio_in"], 4)

    async def test_a_ringing_second_call_changes_nothing(self):
        agent, phone, link, audio = await self.talking()
        phone.call("c8", "ringing", NUMBER)
        await self.event(agent)
        await link.exchange(b"\x02\x00")
        self.assertEqual(await self.frames(audio, 1), [Audio(b"\x02\x00")])

    async def test_a_second_call_is_active_before_the_answer_of_the_adapter_ran(self):
        phone = await self.up()
        link = await self.sounding()
        agent = await self.agent()
        await calls.subscribe(agent)
        phone.call("c7", "ringing", NUMBER)
        await self.event(agent)
        answering = asyncio.create_task(calls.answer(agent, "c7"))
        request = await self.asked(phone, "answer", "c7")
        await self.picked_up(agent, phone)
        phone.send(type="result", id=request["id"], outcome="executed")
        await answering
        phone.call("c7", "active", NUMBER)
        await self.event(agent)
        audio = await self.opened(agent)
        self.assertEqual(await link.exchange(b"\x55\x55"), bytes(2))
        await self.hung_up(agent, phone)
        await link.exchange(b"\x02\x00")
        self.assertEqual(await self.frames(audio, 2), [Start(RATE), Audio(b"\x02\x00")])

    async def test_the_link_has_its_time_again_after_a_second_call(self):
        self.enterContext(mock.patch.object(audio_module, "WAIT", 0.3))
        agent, phone, _, _ = await self.talking()
        await self.picked_up(agent, phone)
        await asyncio.sleep(0.5)
        await self.hung_up(agent, phone)
        await asyncio.sleep(0.1)
        await self.quiet(phone)
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "audio_link"))

    async def test_a_link_that_goes_in_a_second_call_ends_no_held_call(self):
        for goes in (FakeLink.stop, FakeLink.drop):
            with self.subTest(goes=goes.__name__):
                self.enterContext(mock.patch.object(audio_module, "WAIT", 0.3))
                agent, phone, link, _ = await self.talking()
                await self.picked_up(agent, phone)
                goes(link)
                await asyncio.sleep(0.4)
                await self.hung_up(agent, phone)
                await asyncio.sleep(0.1)
                await self.quiet(phone)
                await self.ended_once(phone)
                phone.call("c7", "ended", NUMBER, cause="host", ms=900)
                self.assertEqual(
                    await self.event(agent), calls.Ended("c7", "audio_link")
                )
                link.drop()
                await self.next_link(phone)

    async def next_link(self, phone: Phone) -> None:
        phone.close()
        await self.logged("companion link closed")

    async def test_a_link_that_comes_back_after_a_second_call_carries(self):
        agent, phone, link, audio = await self.talking()
        await self.picked_up(agent, phone)
        link.stop()
        await audio.play(b"\x22\x22")
        await audio.mark("waits")
        await self.hung_up(agent, phone)
        link.start(RATE)
        self.assertEqual(await link.exchange(b"\x02\x00"), b"\x22\x22")
        self.assertEqual(
            await self.frames(audio, 2), [Audio(b"\x02\x00"), Mark("waits")]
        )

    async def test_a_link_that_comes_back_at_another_rate_wants_a_new_connection(self):
        agent, phone, link, audio = await self.talking()
        await self.picked_up(agent, phone)
        link.stop()
        await self.hung_up(agent, phone)
        link.start(2 * RATE)
        self.assertEqual(await link.exchange(b"\x02\x00"), bytes(2))
        self.assertEqual(await self.frames(audio, 1), [None])
        again = await self.opened(agent)
        await link.exchange(b"\x03\x00")
        self.assertEqual(
            await self.frames(again, 2), [Start(2 * RATE), Audio(b"\x03\x00")]
        )
        await self.quiet(phone)

    async def silent_beside(self, state: str, **marks: bool) -> None:
        agent, phone, link, audio = await self.talking()
        phone.call("c8", state, NUMBER, **marks)
        phone.call("c9", "ringing", NUMBER)
        self.assertEqual(await self.event(agent), calls.Ringing("c9", NUMBER))
        await audio.play(b"\x22\x22")
        await asyncio.sleep(0.05)
        self.assertEqual(await link.exchange(b"\x55\x55"), bytes(2))
        link.stop()
        await self.quiet(phone)
        phone.call("c8", "ended", NUMBER, cause="other", ms=900, **marks)
        phone.call("c9", "ended", NUMBER, cause="remote", ms=None)
        self.assertEqual(await self.event(agent), calls.Ended("c9", "remote"))
        link.start(RATE)
        self.assertEqual(await link.exchange(b"\x02\x00"), b"\x22\x22")
        self.assertEqual(await self.frames(audio, 1), [Audio(b"\x02\x00")])

    async def test_the_holder_does_not_hear_an_outgoing_call_beside_its_own(self):
        await self.silent_beside("dialing", dialed=True)

    async def test_the_holder_does_not_hear_the_call_of_an_app(self):
        await self.silent_beside("active", app=True)

    async def test_the_call_of_an_app_that_rings_changes_nothing(self):
        agent, phone, link, audio = await self.talking()
        phone.call("c8", "ringing", app=True)
        phone.call("c9", "ringing", NUMBER)
        await self.event(agent)
        await link.exchange(b"\x02\x00")
        self.assertEqual(await self.frames(audio, 1), [Audio(b"\x02\x00")])


class Hold(Linked):
    def setUp(self):
        self.enterContext(mock.patch.object(audio_module, "WAIT", 0.4))

    def held(self, phone: Phone, explained: bool) -> None:
        phone.call("c7", "held", NUMBER, explained=explained)

    async def silent(self, link: FakeLink, seconds: float) -> None:
        for _ in range(round(seconds / 0.05)):
            await asyncio.sleep(0.05)
            self.assertEqual(await link.exchange(b"\x55\x55"), bytes(2))

    async def left_on_hold(self, agent: Connection, phone: Phone) -> None:
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "audio_link"))

    async def test_a_call_on_hold_ends_though_its_link_sounds(self):
        agent, phone, link, audio = await self.talking()
        loop = asyncio.get_running_loop()

        async def closed() -> float:
            self.assertEqual(await self.frames(audio, 1), [None])
            return loop.time()

        deadline = loop.time() + audio_module.WAIT
        self.held(phone, explained=False)
        closing = asyncio.create_task(closed())
        while not closing.done():
            await self.silent(link, 0.05)
        self.assertGreaterEqual(await closing, deadline)
        await self.left_on_hold(agent, phone)

    async def test_a_call_on_hold_ends_though_its_link_carries_nothing(self):
        agent, phone, _, _ = await self.talking()
        await asyncio.sleep(0.2)
        self.held(phone, explained=False)
        await asyncio.sleep(0.2)
        await self.quiet(phone)
        await self.left_on_hold(agent, phone)

    async def test_a_call_on_hold_ends_though_an_app_keeps_its_link_down(self):
        agent, phone, link, _ = await self.talking()
        phone.call("c8", "active", app=True)
        self.held(phone, explained=False)
        await asyncio.sleep(0.2)
        link.stop()
        await self.quiet(phone)
        await self.left_on_hold(agent, phone)

    async def test_no_clock_runs_while_another_call_explains_the_hold(self):
        agent, phone, link, _ = await self.talking()
        self.held(phone, explained=True)
        await asyncio.sleep(0.02)
        await self.silent(link, 0.6)
        await self.quiet(phone)
        self.held(phone, explained=False)
        await asyncio.sleep(0.2)
        await self.quiet(phone)
        await self.left_on_hold(agent, phone)

    async def test_a_call_that_comes_off_hold_goes_on_and_has_its_time_again(self):
        agent, phone, link, audio = await self.talking()
        await audio.play(b"\x22\x22")
        self.held(phone, explained=False)
        await asyncio.sleep(0.3)
        phone.call("c7", "active", NUMBER)
        await asyncio.sleep(0.2)
        await self.quiet(phone)
        self.assertEqual(await link.exchange(b"\x02\x00"), b"\x22\x22")
        self.assertEqual(await self.frames(audio, 1), [Audio(b"\x02\x00")])
        await asyncio.sleep(0.2)
        await self.quiet(phone)
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "audio_link"))

    async def test_the_list_of_a_new_link_says_whether_the_hold_is_explained(self):
        agent, phone, _, _ = await self.talking()
        phone.close()
        await self.logged("companion link closed")
        phone = await self.up()
        self.listed(phone, "held", answered=True, explained=True)
        await asyncio.sleep(0.5)
        await self.quiet(phone)
        phone.close()
        phone = await self.up()
        self.listed(phone, "held", answered=True, explained=False)
        await asyncio.sleep(0.2)
        await self.quiet(phone)
        await self.left_on_hold(agent, phone)


class Unseen(Linked):
    def setUp(self):
        self.enterContext(mock.patch.object(companion, "CALL_GRACE", 0.4))

    async def cut(self, phone: Phone) -> None:
        phone.close()
        await self.logged("companion link closed")

    async def silent(self, link: FakeLink) -> None:
        self.assertEqual(await link.exchange(b"\x55\x55"), bytes(2))

    async def test_no_audio_passes_until_a_new_link_said_which_call_is_active(self):
        agent, phone, link, audio = await self.talking()
        await self.cut(phone)
        await audio.play(b"\x22\x22")
        await audio.mark("waits")
        await asyncio.sleep(0.05)
        await self.silent(link)
        phone = await self.up()
        await self.silent(link)
        self.listed(phone, "active", answered=True)
        phone.call("c8", "ringing", NUMBER)
        await self.event(agent)
        self.assertEqual(await link.exchange(b"\x02\x00"), b"\x22\x22")
        self.assertEqual(
            await self.frames(audio, 2), [Audio(b"\x02\x00"), Mark("waits")]
        )
        await asyncio.sleep(0.5)
        await link.exchange(b"\x03\x00")
        self.assertEqual(await self.frames(audio, 1), [Audio(b"\x03\x00")])
        await self.quiet(phone)

    async def test_a_second_call_became_active_in_a_break(self):
        agent, phone, link, audio = await self.talking()
        await self.cut(phone)
        phone = await self.up()
        phone.calls(
            described("c7", "active", NUMBER, answered=True),
            described("c8", "active", NUMBER),
        )
        self.assertEqual(await self.event(agent), calls.Active("c8"))
        await self.silent(link)
        phone.call("c8", "ended", NUMBER, cause="remote", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c8", "remote"))
        await link.exchange(b"\x02\x00")
        self.assertEqual(await self.frames(audio, 1), [Audio(b"\x02\x00")])

    async def test_an_audio_link_that_goes_in_a_break_ends_no_call(self):
        _, phone, link, audio = await self.talking()
        await self.cut(phone)
        link.stop()
        phone = await self.up()
        self.listed(phone, "active", answered=True)
        await self.quiet(phone)
        link.start(RATE)
        await link.exchange(b"\x02\x00")
        self.assertEqual(await self.frames(audio, 1), [Audio(b"\x02\x00")])

    async def test_the_audio_link_has_its_time_again_after_a_break(self):
        self.enterContext(mock.patch.object(audio_module, "WAIT", 0.2))
        self.enterContext(mock.patch.object(companion, "CALL_GRACE", 9))
        _, phone, _, _ = await self.talking()
        await self.cut(phone)
        await asyncio.sleep(0.4)
        phone = await self.up()
        self.listed(phone, "active", answered=True)
        await self.quiet(phone)
        await self.ended_once(phone)

    async def away(self, agent: Connection, phone: Phone, audio: CallAudio) -> Phone:
        await self.cut(phone)
        await asyncio.sleep(0.2)
        self.assertEqual(await calls.audio(agent, "c7"), Failed("busy"))
        await self.gone(audio)
        self.assertEqual(await calls.audio(agent, "c7"), Failed("no_audio_link"))
        phone = await self.up()
        await self.quiet(phone)
        return phone

    async def test_a_link_that_stays_away_closes_the_audio_and_ends_the_call(self):
        agent, phone, _, audio = await self.talking()
        phone = await self.away(agent, phone, audio)
        self.listed(phone, "active", answered=True)
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "link"))

    async def test_breaks_without_a_list_count_from_the_first(self):
        _, phone, _, audio = await self.talking()
        closing = asyncio.create_task(self.gone(audio))
        while not closing.done():
            phone.close()
            await asyncio.sleep(0.05)
            phone = await self.up()
        await closing

    async def test_a_link_that_stays_away_keeps_the_first_cause_of_the_end(self):
        agent, phone, link, _ = await self.talking()
        link.drop()
        await self.asked(phone, "end", "c7")
        await self.cut(phone)
        await asyncio.sleep(0.5)
        phone = await self.up()
        self.listed(phone, "active", answered=True)
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "audio_link"))

    async def test_a_call_that_nobody_holds_ends_over_the_next_link(self):
        self.enterContext(mock.patch.object(companion, "UNATTENDED", 0.3))
        phone = await self.up()
        phone.call("c7", "ringing", NUMBER)
        phone.call("c7", "active", NUMBER)
        await self.quiet(phone)
        await self.cut(phone)
        await asyncio.sleep(0.5)
        phone = await self.up()
        self.listed(phone, "active", answered=False)
        await self.ended_once(phone)

    async def test_a_link_declared_in_a_short_break_carries_the_call(self):
        self.enterContext(mock.patch.object(companion, "CALL_GRACE", 9))
        self.path.write_text(json.dumps(CONFIG))
        self.owner.load()
        agent, phone = await self.agent(), await self.up()
        await self.active(agent, phone)
        await self.cut(phone)
        self.path.write_text(json.dumps(LINKED))
        self.owner.load()
        await self.sounding()
        await self.opened(agent)

    async def test_a_link_declared_after_a_long_break_carries_no_call(self):
        self.path.write_text(json.dumps(CONFIG))
        self.owner.load()
        agent, phone = await self.agent(), await self.up()
        await self.active(agent, phone)
        await self.cut(phone)
        await asyncio.sleep(0.5)
        self.path.write_text(json.dumps(LINKED))
        self.owner.load()
        await self.sounding()
        self.assertEqual(await calls.audio(agent, "c7"), Failed("no_audio_link"))
        phone = await self.up()
        self.listed(phone, "active", answered=True)
        await self.ended_once(phone)

    async def lost_answer(self) -> tuple[Connection, Phone]:
        phone = await self.up()
        await self.sounding()
        agent = await self.agent()
        await calls.subscribe(agent)
        phone.call("c7", "ringing", NUMBER)
        await self.event(agent)
        answering = asyncio.create_task(calls.answer(agent, "c7"))
        await self.asked(phone, "answer", "c7")
        phone = await self.away(agent, phone, await self.opened(agent))
        self.assertEqual(await answering, calls.Unknown())
        return agent, phone

    async def test_an_answer_that_a_lost_link_took_along_ends_with_its_audio(self):
        _, phone = await self.lost_answer()
        self.listed(phone, "active", answered=True)
        await self.ended_once(phone)


class Again(Linked):
    def setUp(self):
        self.enterContext(mock.patch.object(companion, "END_AGAIN", 0.2))

    async def test_an_end_is_asked_again_until_the_call_is_gone(self):
        agent, phone, link, _ = await self.talking()
        link.drop()
        for outcome in ("failed", "executed", "failed"):
            await self.settle(phone, "end", outcome)
            await self.quiet(phone)
        await self.settle(phone, "end")
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "audio_link"))
        await asyncio.sleep(0.3)
        await self.quiet(phone)

    async def test_an_end_without_an_answer_is_asked_again(self):
        self.enterContext(mock.patch.object(companion, "REPLY_TIMEOUT", 0.3))
        _, phone, link, _ = await self.talking()
        link.drop()
        await self.asked(phone, "end", "c7")
        await self.quiet(phone)
        await self.asked(phone, "end", "c7")

    async def test_the_owner_asks_after_an_end_of_the_adapter_that_failed(self):
        agent, phone, link, _ = await self.talking()
        ending = asyncio.create_task(calls.end(agent, "c7"))
        request = await self.asked(phone, "end", "c7")
        link.drop()
        await self.quiet(phone)
        phone.send(type="result", id=request["id"], outcome="failed", reason="no")
        self.assertEqual(await ending, Failed("rejected", "no"))
        await self.settle(phone, "end")
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "audio_link"))

    async def test_an_adapter_may_ask_again_when_an_end_had_no_effect(self):
        agent, phone, _, _ = await self.talking()
        for _ in range(2):
            ending = asyncio.create_task(calls.end(agent, "c7"))
            await self.settle(phone, "end")
            self.assertEqual(await ending, calls.Executed())
            self.assertEqual(await calls.end(agent, "c7"), calls.Executed())
            await asyncio.sleep(0.2)
        await self.quiet(phone)

    async def test_one_party_asks_over_a_link_that_came_back(self):
        _, phone, link, _ = await self.talking()
        link.drop()
        await self.asked(phone, "end", "c7")
        phone.close()
        phone = await self.up()
        self.listed(phone, "active", answered=True)
        for _ in range(3):
            await self.settle(phone, "end", "failed")
            await self.quiet(phone)


class Unattended(Linked):
    def setUp(self):
        self.enterContext(mock.patch.object(audio_module, "UNATTENDED", 0.3))
        self.enterContext(mock.patch.object(companion, "UNATTENDED", 0.3))

    async def held(self) -> tuple[Connection, Phone, FakeLink]:
        phone = await self.up()
        link = await self.sounding()
        agent = await self.agent()
        await self.active(agent, phone)
        await link.exchange(b"\x01\x00")
        return agent, phone, link

    async def ended_unattended(self, agent: Connection, phone: Phone) -> None:
        await self.quiet(phone)
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=300)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "unattended"))
        self.assertEqual(self.calls()[-1]["why"], "unattended")

    async def test_a_call_that_nobody_opened_the_audio_of_ends(self):
        agent, phone, _ = await self.held()
        await self.ended_unattended(agent, phone)

    async def test_a_call_whose_audio_connection_closed_ends(self):
        agent, phone, link, audio = await self.talking()
        await asyncio.sleep(0.4)
        await link.exchange(b"\x01\x00")
        await self.quiet(phone)
        await audio.close()
        await self.ended_unattended(agent, phone)

    async def test_a_call_whose_audio_is_opened_again_goes_on(self):
        agent, phone, _, audio = await self.talking()
        await audio.close()
        await asyncio.sleep(0.1)
        await self.opened(agent)
        await asyncio.sleep(0.4)
        await self.quiet(phone)

    async def test_an_adapter_that_died_leaves_no_call(self):
        agent, phone, _, audio = await self.talking()
        audio._reading.abort()
        audio._writer.transport.abort()
        await agent.close()
        await self.quiet(phone)
        await self.ended_once(phone)

    async def test_an_active_call_that_no_adapter_answered_ends(self):
        phone = await self.up()
        agent = await self.agent()
        await calls.subscribe(agent)
        phone.call("c7", "ringing", NUMBER)
        phone.call("c7", "active", NUMBER)
        self.assertEqual(await self.event(agent), calls.Ringing("c7", NUMBER))
        self.assertEqual(await self.event(agent), calls.Active("c7"))
        self.assertEqual(await calls.audio(agent, "c7"), Failed("not_holder"))
        await self.ended_unattended(agent, phone)

    async def test_a_second_call_that_nobody_holds_ends_alone(self):
        agent, phone, link, audio = await self.talking()
        phone.call("c8", "ringing", NUMBER)
        phone.call("c8", "active", NUMBER)
        phone.call("c7", "held", NUMBER, explained=True)
        await asyncio.sleep(0.2)
        self.assertEqual(await link.exchange(b"\x55\x55"), bytes(2))
        await self.asked(phone, "end", "c8")
        phone.call("c8", "ended", NUMBER, cause="host", ms=300)
        phone.call("c7", "active", NUMBER)
        for ended in (calls.Ringing("c8", NUMBER), calls.Active("c8")):
            self.assertEqual(await self.event(agent), ended)
        self.assertEqual(await self.event(agent), calls.Ended("c8", "unattended"))
        await link.exchange(b"\x02\x00")
        self.assertEqual(await self.frames(audio, 1), [Audio(b"\x02\x00")])

    async def test_an_end_that_was_lost_keeps_its_cause_over_the_next_link(self):
        agent, phone, _ = await self.held()
        phone.close()
        await self.logged("ending call c7")
        phone = await self.up()
        self.listed(phone, "active", answered=True)
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=300)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "unattended"))


class Control(Linked):
    def setUp(self):
        self.enterContext(mock.patch.object(audio_module, "UNATTENDED", 0.3))
        self.enterContext(mock.patch.object(companion, "UNATTENDED", 0.3))

    async def speaking(self) -> tuple[Connection, Phone, FakeLink, CallAudio]:
        agent, phone, link, audio = await self.talking()
        await audio.play(b"\x11" * RATE * 2 * 30)
        async with asyncio.timeout(WAIT):
            while await link.exchange(b"\x01\x00") != b"\x11\x11":
                pass
        return agent, phone, link, audio

    async def test_the_audio_ends_with_the_connection_that_answered_the_call(self):
        agent, phone, link, audio = await self.speaking()
        await agent.close()
        await asyncio.sleep(0.05)
        self.assertEqual(await link.exchange(tone(CHUNK)), bytes(CHUNK))
        await self.gone(audio)
        await self.logged("the connection that took the call closed")
        again = await self.agent()
        self.assertEqual(await calls.audio(again, "c7"), Failed("not_holder"))
        await calls.subscribe(again)
        self.assertEqual(await self.event(again), calls.Active("c7"))
        await self.quiet(phone)
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=300)
        self.assertEqual(await self.event(again), calls.Ended("c7", "unattended"))
        self.assertEqual(self.calls()[-1]["peer"], "adapter:agent")

    async def test_what_the_owner_had_not_written_yet_is_dropped_with_that_connection(
        self,
    ):
        agent, _, link, audio = await self.talking()
        line = self.owner.companions["phone"].line
        assert line is not None and line.live is not None
        talk = line.live.call.talk
        assert talk is not None and isinstance(talk.end, Wire)
        writer = talk.end.writer
        audio._reading.pause_reading()
        async with asyncio.timeout(WAIT):
            while not writer.transport.get_write_buffer_size():
                await link.exchange(bytes(CHUNK))
        await link.exchange(tone(CHUNK))
        await agent.close()
        await self.logged("the connection that took the call closed")
        audio._reading.resume_reading()
        heard = b""
        with contextlib.suppress(frames.FrameError):
            while (frame := await asyncio.wait_for(audio.read(), WAIT)) is not None:
                if isinstance(frame, Audio):
                    heard += frame.samples
        self.assertNotIn(tone(CHUNK), heard)

    async def test_an_audio_connection_that_was_closing_is_dropped_with_that_connection(
        self,
    ):
        agent, _, _, audio = await self.unread()
        audio.finish()
        await self.closing()
        await agent.close()
        again = await self.agent()
        self.assertEqual(await calls.audio(again, "c7"), Failed("not_holder"))
        self.assertNotIn(tone(CHUNK), await self.heard(audio))

    async def test_the_audio_of_a_call_that_ended_is_dropped_with_that_connection(self):
        agent, phone, _, audio = await self.unread()
        phone.call("c7", "ended", NUMBER, cause="remote", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "remote"))
        await agent.close()
        await self.served()
        self.assertNotIn(tone(CHUNK), await self.heard(audio))

    async def test_an_audio_connection_of_the_rate_before_is_dropped_with_that_connection(
        self,
    ):
        agent, phone, link, audio = await self.unread()
        for state in ("ringing", "active"):
            phone.call("c8", state, NUMBER)
            await self.event(agent)
        link.stop()
        phone.call("c8", "ended", NUMBER, cause="remote", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c8", "remote"))
        link.start(2 * RATE)
        self.assertEqual(await link.exchange(b"\x02\x00"), bytes(2))
        again = await self.opened(agent)
        await link.exchange(b"\x03\x00")
        self.assertEqual(
            await self.frames(again, 2), [Start(2 * RATE), Audio(b"\x03\x00")]
        )
        await agent.close()
        await self.logged("the connection that took the call closed")
        self.assertNotIn(tone(CHUNK), await self.heard(audio))

    async def test_an_adapter_that_reads_on_gets_all_of_a_connection_that_closes(self):
        _, _, _, audio = await self.unread()
        audio.finish()
        await self.closing()
        self.assertIn(tone(CHUNK), await self.heard(audio))

    async def test_an_adapter_that_hears_on_the_connection_that_answered_gets_its_count(
        self,
    ):
        phone = await self.up()
        link = await self.sounding()
        agent = await self.agent()
        phone.call("c7", "ringing", NUMBER)
        answering = asyncio.create_task(calls.answer(agent, "c7"))
        request = await self.asked(phone, "answer", "c7")
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await answering, calls.Executed())
        phone.call("c7", "active", NUMBER)
        _, reader, writer = await agent.leave("call.audio", None, call="c7", given=True)
        audio = await CallAudio.over(reader, writer)
        async with asyncio.timeout(WAIT):
            while await link.exchange(b"\x01\x00") is None:
                pass
        audio.finish()
        heard = []
        while (frame := await asyncio.wait_for(audio.read(), WAIT)) is not None:
            heard.append(frame)
        self.assertEqual(heard[-1], Carried(len(heard) - 2))

    async def test_another_connection_of_the_adapter_that_closes_ends_no_audio(self):
        _, phone, link, _ = await self.speaking()
        other = await self.agent()
        await calls.subscribe(other)
        await other.close()
        await asyncio.sleep(0.05)
        self.assertEqual(await link.exchange(tone(CHUNK)), b"\x11" * CHUNK)
        await asyncio.sleep(0.4)
        await self.quiet(phone)

    async def test_an_answer_whose_connection_closed_brings_no_audio(self):
        phone = await self.up()
        await self.sounding()
        agent = await self.agent()
        await calls.subscribe(agent)
        phone.call("c7", "ringing", NUMBER)
        await self.event(agent)
        answering = asyncio.create_task(calls.answer(agent, "c7"))
        request = await self.asked(phone, "answer", "c7")
        await agent.close()
        await asyncio.gather(answering, return_exceptions=True)
        phone.send(type="result", id=request["id"], outcome="executed")
        phone.call("c7", "active", NUMBER)
        self.assertEqual(
            await calls.audio(await self.agent(), "c7"), Failed("not_holder")
        )
        await self.ended_once(phone)


class Answering(Linked):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.enterContext(mock.patch.object(audio_module, "WAIT", 0.2))
        self.enterContext(mock.patch.object(audio_module, "UNATTENDED", 0.2))
        self.enterContext(mock.patch.object(companion, "UNATTENDED", 0.2))

    async def answering(self) -> tuple[Connection, Phone, asyncio.Task[Any], str]:
        phone = await self.up()
        agent = await self.agent()
        await calls.subscribe(agent)
        phone.call("c7", "ringing", NUMBER)
        await self.event(agent)
        answering = asyncio.create_task(calls.answer(agent, "c7"))
        request = await self.asked(phone, "answer", "c7")
        return agent, phone, answering, request["id"]


class PickedUp(Answering):
    async def test_a_call_whose_answer_the_phone_refused_has_no_holder_and_ends(self):
        link = await self.sounding()
        agent, phone, answering, id = await self.answering()
        phone.call("c7", "active", NUMBER)
        await self.event(agent)
        early = await self.opened(agent)
        await link.exchange(b"\x05\x05")
        phone.send(type="result", id=id, outcome="failed", reason="not ringing")
        self.assertEqual(await answering, Failed("rejected", "not ringing"))
        self.assertEqual(
            await self.frames(early, 3), [Start(RATE), Audio(b"\x05\x05"), None]
        )
        self.assertEqual(await calls.audio(agent, "c7"), Failed("not_holder"))
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "unattended"))
        ended = self.calls()[-1]
        self.assertNotIn("peer", ended)
        self.assertNotIn("audio_in", ended)

    async def test_an_answer_that_came_after_the_call_turned_active_counts(self):
        link = await self.sounding()
        agent, phone, answering, id = await self.answering()
        phone.call("c7", "active", NUMBER)
        await self.event(agent)
        phone.send(type="result", id=id, outcome="executed")
        self.assertEqual(await answering, calls.Executed())
        audio = await self.opened(agent)
        await link.exchange(b"\x05\x05")
        self.assertEqual(await self.frames(audio, 2), [Start(RATE), Audio(b"\x05\x05")])

    async def test_a_second_answer_that_is_refused_keeps_the_holder(self):
        link = await self.sounding()
        agent, phone, answering, id = await self.answering()
        self.assertEqual(await calls.answer(agent, "c7"), Failed("busy"))
        phone.send(type="result", id=id, outcome="executed")
        await answering
        phone.call("c7", "active", NUMBER)
        await self.event(agent)
        audio = await self.opened(agent)
        await link.exchange(b"\x05\x05")
        self.assertEqual(await self.frames(audio, 2), [Start(RATE), Audio(b"\x05\x05")])

    async def test_an_answer_goes_on_when_its_adapter_is_gone(self):
        await self.sounding()
        agent, phone, answering, id = await self.answering()
        await agent.close()
        await asyncio.gather(answering, return_exceptions=True)
        await self.quiet(phone)
        phone.send(type="result", id=id, outcome="executed")
        phone.call("c7", "active", NUMBER)
        await self.ended_once(phone)

    async def test_a_repeated_answer_starts_no_second_watch(self):
        link = await self.sounding()
        agent, phone, answering, id = await self.answering()
        phone.send(type="result", id=id, outcome="executed")
        await answering
        self.assertEqual(await calls.answer(agent, "c7"), Failed("busy"))
        phone.call("c7", "active", NUMBER)
        await self.opened(agent)
        for _ in range(6):
            await link.exchange(b"\x05\x05")
            await asyncio.sleep(0.05)
        await self.quiet(phone)

    async def test_a_call_that_ended_before_the_answer_is_not_carried(self):
        link = await self.sounding()
        _, phone, answering, id = await self.answering()
        phone.call("c7", "active", NUMBER)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=1)
        phone.send(type="result", id=id, outcome="executed")
        await answering
        link.drop()
        await asyncio.sleep(0.3)
        await self.quiet(phone)


class Listed(Answering):
    async def lost_answer(self) -> tuple[Connection, FakeLink, Phone, CallAudio]:
        link = await self.sounding()
        agent, phone, answering, _ = await self.answering()
        early = await self.opened(agent)
        phone.call("c7", "active", NUMBER)
        await self.event(agent)
        phone.close()
        self.assertEqual(await answering, calls.Unknown())
        await link.exchange(b"\x05\x05")
        return agent, link, await self.up(), early

    async def test_a_lost_answer_that_the_phone_took_counts(self):
        agent, link, phone, early = await self.lost_answer()
        self.listed(phone, "active", answered=True)
        phone.call("c8", "ringing", NUMBER)
        await self.event(agent)
        await link.exchange(b"\x06\x06")
        self.assertEqual(await self.frames(early, 2), [Start(RATE), Audio(b"\x06\x06")])

    async def test_an_active_call_stays_with_the_adapter_whose_answer_was_lost(self):
        agent, link, phone, early = await self.lost_answer()
        self.listed(phone, "active", answered=False)
        phone.call("c8", "ringing", NUMBER)
        await self.event(agent)
        await link.exchange(b"\x06\x06")
        self.assertEqual(await self.frames(early, 2), [Start(RATE), Audio(b"\x06\x06")])

    async def test_an_end_of_a_held_call_declines_none_that_still_rings(self):
        agent, phone, answering, _ = await self.answering()
        phone.close()
        self.assertEqual(await answering, calls.Unknown())
        phone = await self.up()
        async with asyncio.timeout(WAIT):
            self.assertEqual(
                await calls.end(agent, "c7", held=True), Failed("not_connected")
            )
        self.listed(phone, "ringing", answered=False)
        async with asyncio.timeout(WAIT):
            while (ended := await calls.end(agent, "c7", held=True)) == Failed(
                "not_connected"
            ):
                await asyncio.sleep(0.005)
        self.assertEqual(ended, Failed("not_holder"))
        await self.quiet(phone)
        declining = asyncio.create_task(calls.end(agent, "c7"))
        await self.settle(phone, "end")
        self.assertEqual(await declining, calls.Executed())

    async def test_an_end_of_a_held_call_takes_the_one_of_the_last_owner(self):
        phone = await self.up()
        agent = await self.agent()
        self.listed(phone, "active", answered=True)
        await calls.subscribe(agent)
        await self.event(agent)
        ending = asyncio.create_task(calls.end(agent, "c7", held=True))
        await self.settle(phone, "end")
        self.assertEqual(await ending, calls.Executed())

    async def test_an_end_goes_out_before_the_new_link_lists_the_call(self):
        agent, _, phone, _ = await self.lost_answer()
        for held in (False, True):
            ending = asyncio.create_task(calls.end(agent, "c7", held=held))
            await self.settle(phone, "end", "failed")
            await ending

    async def test_a_list_from_before_an_answer_leaves_the_answer_its_holder(self):
        link = await self.sounding()
        phone = await self.up()
        agent = await self.agent()
        await calls.subscribe(agent)
        phone.call("c7", "ringing", NUMBER)
        await self.event(agent)
        answering = asyncio.create_task(calls.answer(agent, "c7"))
        request = await self.asked(phone, "answer", "c7")
        self.listed(phone, "ringing", answered=False)
        phone.send(type="result", id=request["id"], outcome="executed")
        self.assertEqual(await answering, calls.Executed())
        phone.call("c7", "active", NUMBER)
        await self.event(agent)
        audio = await self.opened(agent)
        await link.exchange(b"\x05\x05")
        self.assertEqual(await self.frames(audio, 2), [Start(RATE), Audio(b"\x05\x05")])

    async def test_an_owner_that_starts_during_a_call_ends_it(self):
        self.enterContext(mock.patch.object(audio_module, "WAIT", 9))
        phone = await self.up()
        await self.sounding()
        agent = await self.agent()
        self.listed(phone, "active", answered=True)
        await calls.subscribe(agent)
        self.assertEqual(await self.event(agent), calls.Active("c7"))
        self.assertEqual(await calls.audio(agent, "c7"), Failed("not_holder"))
        await self.quiet(phone)
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=900)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "unattended"))

    async def test_a_ringing_call_whose_answer_the_phone_took_keeps_its_holder(self):
        await self.sounding()
        agent, phone, answering, _ = await self.answering()
        phone.close()
        self.assertEqual(await answering, calls.Unknown())
        phone = await self.up()
        self.listed(phone, "ringing", answered=True)
        phone.call("c7", "active", NUMBER)
        self.assertEqual(await self.event(agent), calls.Active("c7"))
        await self.opened(agent)

    async def test_a_line_that_says_it_in_another_way_closes_the_link(self):
        phone = await self.up()
        phone.calls(described("c7", "active", NUMBER, answered="yes"))
        self.assertTrue(await phone.closed())


PHONE: dict[str, Any] = LINKED["devices"]["phone"]
IDLE: dict[str, Any] = {"device": "tablet", "user": "agent"}


class TakenAway(Linked):
    async def takes_away(self, devices: dict[str, Any], agent: Any) -> None:
        _, _, link, audio = await self.talking()
        adapters = {} if agent is None else {"agent": agent}
        config = {"version": 1, "devices": devices, "adapters": adapters}
        self.path.write_text(json.dumps(config))
        self.assertTrue(self.owner.load())
        self.assertEqual(await self.frames(audio, 1), [None])
        self.assertEqual(self.owner.adapters.keys(), adapters.keys())
        self.assertEqual(
            self.owner.companions.keys(),
            {name for name, device in devices.items() if "calls" in device},
        )
        self.assertEqual(link.closed, "phone" not in devices)

    async def test_an_adapter_that_moved_to_a_device_without_calls(self):
        devices = {"phone": PHONE, "tablet": {"dnd": "none"}}
        await self.takes_away(devices, IDLE)

    async def test_an_adapter_that_still_wants_calls_on_a_device_without_them(self):
        devices = {"phone": PHONE, "tablet": {"dnd": "none"}}
        await self.takes_away(devices, ADAPTERS["agent"] | {"device": "tablet"})

    async def test_an_adapter_whose_device_is_gone(self):
        moved = ADAPTERS["agent"] | {"device": "tablet"}
        await self.takes_away({"tablet": {"calls": True}}, moved)

    async def test_an_adapter_left_without_any_device_with_calls(self):
        await self.takes_away({"tablet": {"dnd": "none"}}, IDLE)

    async def test_an_adapter_that_is_gone(self):
        await self.takes_away({"phone": PHONE}, None)

    async def test_an_adapter_that_is_gone_with_its_device(self):
        await self.takes_away({"tablet": {"dnd": "none"}}, None)

    async def takes_from_closing(self, devices: dict[str, Any]) -> None:
        _, _, _, audio = await self.unread()
        audio.finish()
        await self.closing()
        config = {"version": 1, "devices": devices, "adapters": {}}
        self.path.write_text(json.dumps(config))
        self.assertTrue(self.owner.load())
        self.assertNotIn(tone(CHUNK), await self.heard(audio))

    async def test_an_adapter_that_is_gone_gets_no_more_of_a_closing_connection(self):
        await self.takes_from_closing({"phone": PHONE})

    async def test_an_adapter_that_is_gone_with_its_device_gets_no_more_of_it(self):
        await self.takes_from_closing({"tablet": {"dnd": "none"}})


class Reload(Linked):
    async def reload(self, device: dict[str, Any]) -> None:
        self.path.write_text(json.dumps(LINKED | {"devices": {"phone": device}}))
        self.assertTrue(self.owner.load())

    async def test_a_config_that_keeps_the_link_keeps_the_audio(self):
        _, _, link, audio = await self.talking()
        await self.reload({"calls": True, "audioLink": "audio", "dnd": "none"})
        await link.exchange(b"\x02\x00")
        self.assertEqual(await self.frames(audio, 1), [Audio(b"\x02\x00")])

    async def test_a_config_that_adds_the_link_carries_a_call_once_it_is_active(self):
        await self.reload({"calls": True})
        phone = await self.up()
        agent = await self.agent()
        await calls.subscribe(agent)
        phone.call("c7", "ringing", NUMBER)
        await self.event(agent)
        answering = asyncio.create_task(calls.answer(agent, "c7"))
        request = await self.asked(phone, "answer", "c7")
        await self.reload({"calls": True, "audioLink": "audio"})
        link = await self.sounding()
        audio = await self.opened(agent)
        await link.exchange(b"\x05\x05")
        phone.send(type="result", id=request["id"], outcome="executed")
        await answering
        phone.call("c7", "active", NUMBER)
        await self.event(agent)
        await link.exchange(b"\x06\x06")
        self.assertEqual(await self.frames(audio, 2), [Start(RATE), Audio(b"\x06\x06")])

    async def test_a_config_that_adds_the_link_carries_the_held_call_alone(self):
        await self.reload({"calls": True})
        phone = await self.up()
        agent = await self.agent()
        await self.active(agent, phone)
        for state in ("ringing", "active"):
            phone.call("c8", state, NUMBER)
            await self.event(agent)
        await self.reload({"calls": True, "audioLink": "audio"})
        link = await self.sounding()
        audio = await self.opened(agent)
        await link.exchange(b"\x55\x55")
        phone.call("c8", "ended", NUMBER, cause="remote", ms=900)
        await self.event(agent)
        await link.exchange(b"\x02\x00")
        self.assertEqual(await self.frames(audio, 2), [Start(RATE), Audio(b"\x02\x00")])

    async def test_a_config_without_the_link_ends_the_call(self):
        for device in ({"calls": True}, {"sms": True}):
            with self.subTest(device=device):
                await self.reload({"calls": True, "audioLink": "audio"})
                _, phone, link, audio = await self.talking()
                await self.reload(device)
                self.assertTrue(link.closed)
                self.assertEqual(await self.frames(audio, 1), [None])
                await self.ended_once(phone)
                phone.call("c7", "ended", NUMBER, cause="host", ms=9)
                await self.quiet(phone)
                phone.close()


class Record(Linked):
    async def test_the_end_of_a_call_has_the_bytes_of_each_direction(self):
        agent, phone, link, _ = await self.talking()
        await link.exchange(tone(CHUNK))
        phone.call("c7", "ended", NUMBER, cause="remote", ms=40)
        await self.event(agent)
        ended = self.calls()[-1]
        self.assertEqual(
            (ended["event"], ended["audio_in"], ended["audio_out"]),
            ("ended", CHUNK + 2, CHUNK + 2),
        )
        self.assertNotIn("audio_in", self.calls()[-2])

    async def test_a_call_that_no_adapter_held_has_none(self):
        phone = await self.up()
        await self.sounding()
        agent = await self.agent()
        await calls.subscribe(agent)
        phone.call("c7", "ringing", NUMBER)
        phone.call("c7", "ended", NUMBER, cause="remote", ms=None)
        await self.event(agent)
        await self.event(agent)
        self.assertNotIn("audio_in", self.calls()[-1])

    async def test_the_op_is_recorded_with_its_outcome(self):
        agent, _, _, _ = await self.talking()
        await calls.audio(agent, "c7")
        ops = [
            (r["peer"], r["args"], r["result"], r["claim"])
            for r in self.recorded.records("op")
            if r["op"] == "call.audio"
        ]
        call = {"call": "c7"}
        self.assertEqual(
            ops,
            [
                ("adapter:agent", call, "executed", "calls"),
                ("adapter:agent", call, "failed: busy", "calls"),
            ],
        )

    async def test_the_audio_is_in_no_record_and_no_log_line(self):
        agent, phone, link, audio = await self.talking()
        said, heard = b"the agent speaks", b"the caller spoke"
        await audio.play(said * 40)
        await audio.mark("left")
        reached = b""
        while said not in reached:
            reached += await link.exchange(heard)
        audio._writer.write(b"\x09\x00" + bytes([len(said)]) + said)
        await self.logged("lost its audio connection")
        link.drop()
        await self.ended_once(phone)
        phone.call("c7", "ended", NUMBER, cause="host", ms=40)
        await self.event(agent)
        written = self.written() + self.stderr.getvalue().encode()
        self.assertIn(b"audio_in", written)
        for secret in (said, heard):
            for form in (secret, secret.hex().encode(), repr(secret).encode()):
                self.assertNotIn(form, written)


class Undeclared(Linked):
    config = CONFIG

    async def test_a_device_without_the_option_has_no_audio_link(self):
        phone = await self.up()
        agent = await self.agent()
        self.assertEqual(await calls.audio(agent, "c7"), Failed("no_audio_link"))
        await self.active(agent, phone)
        self.assertEqual(await calls.audio(agent, "c7"), Failed("no_audio_link"))
        self.assertIsNone(self.owner.companions["phone"].line)

    async def test_a_call_goes_on_and_ends_as_before(self):
        self.enterContext(mock.patch.object(audio_module, "WAIT", 0.05))
        self.enterContext(mock.patch.object(audio_module, "UNATTENDED", 0.05))
        phone = await self.up()
        agent = await self.agent()
        await self.active(agent, phone)
        await self.quiet(phone)
        ending = asyncio.create_task(calls.end(agent, "c7"))
        await self.settle(phone, "end")
        self.assertEqual(await ending, calls.Executed())
        phone.call("c7", "ended", NUMBER, cause="host", ms=60)
        self.assertEqual(await self.event(agent), calls.Ended("c7", "adapter"))
        ended = self.calls()[-1]
        self.assertEqual(ended["why"], "adapter")
        self.assertNotIn("audio_in", ended)


del OwnerSocket

if __name__ == "__main__":
    unittest.main()
