import asyncio
import gc
import logging
import re
import time
import traceback
import unittest
import warnings
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from functools import partial
from typing import Any, cast
from unittest import mock

from aiohttp import ClientSession
from audio_helper.clock import Clock
from fakewire import BRIEF, Phone
from pipecat.processors.frame_processor import FrameProcessor
from pipecat.workers.runner import WorkerRunner
from test_aside import SECRET, Keeps

from puppetroid.call_client.audio import Audio
from puppetroid.call_client.line import Call, Ended, Over
from puppetroid_voice.aside import aside
from puppetroid_voice.brief import Brief
from puppetroid_voice.phone import END_S, Attendant, Talk, Why
from puppetroid_voice.pipeline import conversing
from puppetroid_voice.session import Closing, Reason, Session
from puppetroid_voice.transport import LineTransport
from puppetroid_voice.work import Work


class Held:
    def __init__(self) -> None:
        self.id = "c7"
        self.over: Over | None = None
        self.phone = Phone()
        self.audio = self._audio()

    async def _audio(self) -> AsyncGenerator[Audio]:
        yield self.phone.audio

    async def end(self) -> Over:
        self.over = Ended("client")
        return self.over

    @asynccontextmanager
    async def having(self) -> AsyncGenerator[Call]:
        yield cast(Call, self)


class Fails(Held):
    async def end(self) -> Over:
        raise ValueError(SECRET)


async def waits_and_fails() -> None:
    try:
        await asyncio.Event().wait()
    except asyncio.CancelledError:
        raise ValueError(SECRET) from None


RUNS = WorkerRunner.run


async def fails_as_it_ends(runner: WorkerRunner) -> None:
    try:
        await RUNS(runner)
    finally:
        raise ValueError(SECRET)


def plain(_: Brief, line: LineTransport) -> list[FrameProcessor]:
    return [line.input(), line.output()]


def defers(loop: asyncio.AbstractEventLoop, told: dict[str, Any]) -> None:
    loop.default_exception_handler(told)


class Unshown:
    def __repr__(self) -> str:
        raise ValueError(SECRET)


class Shown:
    def __init__(self) -> None:
        self.made: list[asyncio.Handle] = []

    def __repr__(self) -> str:
        return SECRET

    def __call__(self) -> None:
        self.made.pop().cancel()


HERE = re.escape(__file__)


class Attends(unittest.IsolatedAsyncioTestCase):
    loop_factory = Clock

    def setUp(self) -> None:
        self.states: list[Session[Talk]] = []
        keeps, root = Keeps(), logging.getLogger()
        self.records = keeps.records
        root.addHandler(keeps)
        self.addCleanup(root.removeHandler, keeps)
        logging.getLogger("asyncio").filters.clear()

    async def attends(self, does: Callable[[Talk], Awaitable[None]]) -> None:
        async def converse(_: Brief, talk: Talk) -> None:
            await does(talk)

        attendant = Attendant(BRIEF, converse, self.states.append)
        await attendant.talk(Held().having())

    def reasons(self) -> list[Reason]:
        return [state.reason for state in self.states if isinstance(state, Closing)]


class Secrets(Attends):
    async def says_no_word(self) -> None:
        await asyncio.sleep(0)
        gc.collect()
        await asyncio.sleep(0)
        self.assertTrue(aside.settle(5))
        for record in self.records:
            self.assertNotIn("nine", repr(vars(record)))
            self.assertFalse(record.exc_info)

    async def tells_no_word(self) -> None:
        await self.says_no_word()
        told = [record.getMessage() for record in self.records]
        self.assertTrue(any("ValueError" in one for one in told), told)

    def told(self, of: str) -> str:
        told = [one for one in self.steps() if one.startswith(of)]
        self.assertEqual(len(told), 1, self.steps())
        return told[0]

    async def tells_it_once(self) -> None:
        await self.tells_no_word()
        told = [
            record.getMessage()
            for record in self.records
            if record.levelno >= logging.ERROR
        ]
        self.assertEqual(len([one for one in told if "ValueError" in one]), 1, told)

    def steps(self) -> list[str]:
        return [one.getMessage() for one in self.records if one.name == "asyncio"]

    async def test_a_conversation_that_fails_when_it_is_cut_off(self):
        async def does(talk: Talk) -> None:
            talk.leave(Why.FAILED)
            await waits_and_fails()

        await self.attends(does)
        await self.tells_no_word()

    async def test_a_step_that_asyncio_tells_shows_no_word_of_what_failed(self):
        asyncio.get_running_loop().slow_callback_duration = 0

        async def does(talk: Talk) -> None:
            talk.leave(Why.FAILED)
            await waits_and_fails()

        await self.attends(does)
        await self.tells_no_word()

    async def test_a_step_that_asyncio_tells_shows_no_word_of_an_end_that_failed(self):
        asyncio.get_running_loop().slow_callback_duration = 0

        async def does(talk: Talk) -> None:
            talk.leave(Why.FAILED)

        with self.assertRaises(ValueError):
            await Attendant(BRIEF, lambda _, talk: does(talk)).talk(Fails().having())
        self.assertTrue(aside.settle(5))
        self.assertTrue(self.records)
        for record in self.records:
            self.assertNotIn("nine", repr(vars(record)))

    async def test_a_step_that_asyncio_tells_shows_no_word_of_a_runner_that_failed(
        self,
    ):
        asyncio.get_running_loop().slow_callback_duration = 0

        async def converse(brief: Brief, talk: Talk) -> None:
            asyncio.get_running_loop().call_later(1, talk.leave, Why.SAID)
            await conversing(plain)(brief, talk)

        with mock.patch.object(WorkerRunner, "run", fails_as_it_ends):
            await Attendant(BRIEF, converse).talk(Held().having())
        await self.tells_it_once()

    async def test_a_conversation_that_fails_after_its_call_is_over(self):
        asyncio.get_running_loop().slow_callback_duration = 0
        late = asyncio.get_running_loop().time() + 2 * END_S

        async def outlasts(talk: Talk) -> None:
            talk.leave(Why.SAID)
            while asyncio.get_running_loop().time() < late:
                with suppress(asyncio.CancelledError):
                    await asyncio.sleep(1)
            raise ValueError(SECRET)

        async def ends(talk: Talk) -> None:
            talk.leave(Why.SAID)

        does = iter([outlasts, ends])

        async def converse(_: Brief, talk: Talk) -> None:
            await next(does)(talk)

        attendant = Attendant(BRIEF, converse)
        await attendant.talk(Held().having())
        await asyncio.sleep(2 * END_S)
        await attendant.talk(Held().having())
        await self.tells_it_once()

    async def test_a_runner_that_fails_while_its_conversation_is_cut_off(self):
        asyncio.get_running_loop().slow_callback_duration = 0
        cut: list[bool] = []

        async def converse(brief: Brief, talk: Talk) -> None:
            conversation = asyncio.create_task(conversing(plain)(brief, talk))
            asyncio.get_running_loop().call_later(1, conversation.cancel)
            await asyncio.wait({conversation})
            cut.append(conversation.cancelled())
            talk.leave(Why.SAID)

        with mock.patch.object(WorkerRunner, "run", fails_as_it_ends):
            await Attendant(BRIEF, converse).talk(Held().having())
        self.assertEqual(cut, [True])
        await self.tells_it_once()

    async def test_a_runner_that_fails_gives_its_caller_what_it_raised(self):
        failure, raised = ValueError(SECRET), []

        async def fails(_: WorkerRunner) -> None:
            raise failure

        async def converse(brief: Brief, talk: Talk) -> None:
            try:
                await conversing(plain)(brief, talk)
            except ValueError as got:
                raised.append(got)
                raise

        with mock.patch.object(WorkerRunner, "run", fails):
            await Attendant(BRIEF, converse).talk(Held().having())
        self.assertEqual(raised, [failure])
        await self.tells_it_once()

    async def test_a_step_that_asyncio_tells_names_a_task_of_a_vendor_in_no_word(self):
        asyncio.get_running_loop().slow_callback_duration = 0

        async def fails() -> None:
            raise ValueError(SECRET)

        async def answers() -> str:
            return SECRET

        async def does(talk: Talk) -> None:
            asyncio.create_task(fails())
            answered = asyncio.create_task(answers())
            await asyncio.sleep(1)
            self.assertEqual(answered.result(), SECRET)
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.tells_it_once()
        for ran in (fails, answers):
            took = f"Executing {ran.__qualname__} took 0.000 seconds"
            self.assertEqual(self.steps().count(took), 1, self.steps())

    async def test_a_step_that_asyncio_tells_names_a_callback_and_not_what_it_took(
        self,
    ):
        loop = asyncio.get_running_loop()
        loop.slow_callback_duration = 0

        def takes(_: str) -> None:
            pass

        async def does(talk: Talk) -> None:
            loop.call_soon(takes, SECRET)
            loop.call_soon(partial(takes, SECRET))
            loop.call_soon(int, SECRET)
            await asyncio.sleep(1)
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.tells_it_once()
        took = f"Executing {takes.__qualname__} took 0.000 seconds"
        self.assertEqual(self.steps().count(took), 2, self.steps())
        self.assertEqual(self.steps().count("Executing int took 0.000 seconds"), 1)

    async def test_a_handler_of_another_that_asks_asyncio_tells_no_word(self):
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(defers)

        async def fails() -> None:
            raise ValueError(SECRET)

        async def does(talk: Talk) -> None:
            asyncio.create_task(fails())
            loop.call_soon(int, SECRET)
            await asyncio.sleep(1)
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.tells_no_word()
        told = [one for one in self.steps() if "ValueError at " in one]
        self.assertEqual(len(told), 2, self.steps())
        self.assertEqual(len([one for one in told if "fails:" in one]), 1, told)

    async def test_a_record_of_asyncio_tells_the_kind_of_what_it_carries(self):
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(defers)

        async def does(talk: Talk) -> None:
            loop.call_exception_handler({"message": "it broke", "what": Unshown()})
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.tells_no_word()
        told = [one for one in self.steps() if "ValueError at Unshown" in one]
        self.assertEqual(len(told), 1, self.steps())

    async def test_a_record_of_asyncio_tells_the_kind_of_what_it_was_given(self):
        async def does(talk: Talk) -> None:
            what = "%r communicate: stdin got %r"
            logging.getLogger("asyncio").warning(what, "a process", ValueError(SECRET))
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.tells_no_word()
        self.assertEqual(
            self.steps(), ["'a process' communicate: stdin got 'ValueError'"]
        )

    async def test_asyncio_tells_of_work_that_was_dropped_while_it_waited(self):
        asyncio.get_running_loop().set_exception_handler(defers)

        async def waits(_: str) -> None:
            await asyncio.Event().wait()

        async def does(talk: Talk) -> None:
            asyncio.create_task(waits(SECRET))
            await asyncio.sleep(0)
            gc.collect()
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.says_no_word()
        self.assertRegex(
            self.told("Task was destroyed"),
            "^Task was destroyed but it is pending!, "
            f"task {re.escape(waits.__qualname__)}( > Event.wait)?, "
            rf"made at does:\d+ in {HERE}$",
        )

    async def test_asyncio_tells_of_what_a_vendor_left_open(self):
        asyncio.get_running_loop().set_exception_handler(defers)

        async def does(talk: Talk) -> None:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", ResourceWarning)
                ClientSession()
                gc.collect()
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.says_no_word()
        self.assertRegex(
            self.told("Unclosed"),
            "^Unclosed client session, client_session ClientSession, "
            rf"made at does:\d+ in {HERE}$",
        )

    async def test_asyncio_tells_where_what_was_never_raised_was_made(self):
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(defers)

        async def does(talk: Talk) -> None:
            loop.create_future().set_exception(ValueError(SECRET))
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.tells_no_word()
        self.assertRegex(
            self.told("Future"),
            "^Future exception was never retrieved, future Future, "
            rf"made at does:\d+ in {HERE}: ValueError$",
        )

    async def test_asyncio_tells_of_each_failure_in_a_group(self):
        asyncio.get_running_loop().set_exception_handler(defers)

        async def first() -> None:
            raise ValueError(SECRET)

        async def second() -> None:
            raise KeyError(SECRET)

        async def inner() -> None:
            async with asyncio.TaskGroup() as group:
                group.create_task(second())

        async def both() -> None:
            async with asyncio.TaskGroup() as group:
                group.create_task(first())
                group.create_task(inner())

        async def does(talk: Talk) -> None:
            asyncio.create_task(both())
            await asyncio.sleep(1)
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.tells_no_word()
        group = r"ExceptionGroup at TaskGroup\._aexit:\d+ in \S+taskgroups\.py"
        self.assertRegex(
            self.told("Task exception"),
            "^Task exception was never retrieved, "
            f"future {re.escape(both.__qualname__)}, "
            rf"made at does:\d+ in {HERE}: {group} "
            rf"\[ValueError at {re.escape(first.__qualname__)}:\d+ in {HERE}, {group} "
            rf"\[KeyError at {re.escape(second.__qualname__)}:\d+ in {HERE}\]\]$",
        )

    async def test_asyncio_tells_of_a_callback_that_failed_and_not_what_it_took(self):
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(defers)

        def takes(_: str) -> None:
            raise ValueError(SECRET)

        async def does(talk: Talk) -> None:
            loop.call_soon(takes, SECRET)
            await asyncio.sleep(1)
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.tells_no_word()
        took = re.escape(takes.__qualname__)
        self.assertRegex(
            self.told("Exception in callback"),
            f"^Exception in callback, handle {took}, "
            rf"made at does:\d+ in {HERE}: ValueError at {took}:\d+ in {HERE}$",
        )

    async def test_asyncio_tells_of_a_task_in_a_group_and_not_what_it_raised(self):
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(defers)

        async def fails() -> None:
            raise ValueError(SECRET)

        async def does(talk: Talk) -> None:
            task = asyncio.create_task(fails())
            await asyncio.wait({task})
            what = f"Task {task!r} has errored out but its parent task {task} is"
            loop.call_exception_handler(
                {
                    "message": f"{what} already completed",
                    "exception": task.exception(),
                    "task": task,
                }
            )
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.tells_no_word()
        failed = re.escape(fails.__qualname__)
        self.assertRegex(
            self.told("Task"),
            "^Task has errored out but its parent task is already completed, "
            rf"task {failed}: ValueError at {failed}:\d+ in {HERE}$",
        )

    async def test_asyncio_tells_of_what_it_was_given_with_no_text_of_its_own(self):
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(defers)
        inside = [(asyncio.tasks.__file__, 7, "create_task", None)]

        async def does(talk: Talk) -> None:
            loop.call_exception_handler(
                {
                    "exception": ValueError(SECRET),
                    "source_traceback": traceback.StackSummary.from_list(inside),
                }
            )
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.tells_no_word()
        self.assertEqual(
            self.told("Unhandled"),
            "Unhandled exception in event loop, "
            f"made at create_task:7 in {asyncio.tasks.__file__}: ValueError",
        )

    async def test_a_step_that_asyncio_tells_names_a_callback_that_was_cancelled(self):
        loop, made = asyncio.get_running_loop(), []
        loop.slow_callback_duration = 0

        def stops(_: str) -> None:
            made.pop().cancel()

        async def does(talk: Talk) -> None:
            made.append(loop.call_soon(stops, SECRET))
            await asyncio.sleep(0)
            made.append(loop.call_later(1, stops, SECRET))
            await asyncio.sleep(2)
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.says_no_word()
        took = f"Executing cancelled {stops.__qualname__} took 0.000 seconds"
        self.assertEqual(self.steps().count(took), 2, self.steps())

    async def test_a_step_that_asyncio_tells_names_no_callback_by_what_it_shows(self):
        loop, shown = asyncio.get_running_loop(), Shown()
        loop.slow_callback_duration = 0

        async def does(talk: Talk) -> None:
            shown.made.append(loop.call_soon(shown))
            await asyncio.sleep(0)
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.says_no_word()
        took = "Executing a cancelled callback took 0.000 seconds"
        self.assertEqual(self.steps().count(took), 1, self.steps())

    async def test_a_loop_that_makes_its_own_tasks_makes_those_of_a_call(self):
        loop, made = asyncio.get_running_loop(), []

        def makes(
            loop: asyncio.AbstractEventLoop, doing: Any, **how: Any
        ) -> asyncio.Task[Any]:
            made.append(getattr(doing, "__qualname__", ""))
            return asyncio.Task(doing, loop=loop, **how)

        loop.set_task_factory(makes)

        async def converse(brief: Brief, talk: Talk) -> None:
            loop.call_later(1, talk.leave, Why.SAID)
            await conversing(plain)(brief, talk)

        await Attendant(BRIEF, converse).talk(Held().having())
        for one in (converse.__qualname__, "WorkerRunner.run", "Attendant._hang_up"):
            self.assertEqual(made.count(one), 1, made)

    async def test_work_of_a_vendor_that_fails_when_it_is_cut_off(self):
        async def does(talk: Talk) -> None:
            asyncio.create_task(waits_and_fails())
            await asyncio.sleep(1)
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.tells_no_word()

    async def test_work_of_a_vendor_that_fails_during_the_call(self):
        async def fails() -> None:
            raise ValueError(SECRET)

        async def does(talk: Talk) -> None:
            asyncio.create_task(fails())
            asyncio.get_running_loop().call_soon(int, SECRET)
            await asyncio.sleep(1)
            talk.leave(Why.SAID)

        await self.attends(does)
        await self.tells_no_word()

    async def test_a_record_of_a_failed_callback_does_not_stop_the_loop(self):
        class Slow(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                time.sleep(0.3)

        slow, root = Slow(), logging.getLogger()
        root.addHandler(slow)
        self.addCleanup(root.removeHandler, slow)
        took = []

        async def does(talk: Talk) -> None:
            begun = time.monotonic()
            asyncio.get_running_loop().call_soon(int, SECRET)
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            took.append(time.monotonic() - begun)
            talk.leave(Why.SAID)

        await self.attends(does)
        self.assertLess(took[0], 0.2)
        await self.tells_no_word()


class Stopped(Attends):
    async def test_a_program_that_is_stopped_after_the_caller_hung_up(self):
        held, ends = Held(), asyncio.Event()
        left: list[asyncio.Task[Any]] = []

        async def converse(_: Brief, talk: Talk) -> None:
            left.append(asyncio.create_task(asyncio.Event().wait()))
            talk.leave(Why.GONE)
            ends.set()
            await asyncio.Event().wait()

        attendant = Attendant(BRIEF, converse, self.states.append)
        attending = asyncio.create_task(attendant.talk(held.having()))
        await ends.wait()
        held.over = Ended("remote")
        await asyncio.sleep(0.01)
        attending.cancel()
        await asyncio.wait({attending}, timeout=2)
        self.assertTrue(attending.cancelled())
        self.assertEqual(self.reasons(), [Reason.ENDED])
        self.assertTrue(left[0].cancelled())
        others = asyncio.all_tasks() - {asyncio.current_task()}
        self.assertEqual(others, set())

    async def test_what_does_not_end_counts_when_the_program_is_stopped_as_well(self):
        held, ends, told = Held(), asyncio.Event(), asyncio.Event()
        self.addCleanup(ends.set)

        async def converse(_: Brief, talk: Talk) -> None:
            talk.leave(Why.GONE)
            while not ends.is_set():
                try:
                    await ends.wait()
                except asyncio.CancelledError:
                    told.set()

        attendant = Attendant(BRIEF, converse, self.states.append)
        attending = asyncio.create_task(attendant.talk(held.having()))
        held.over = Ended("remote")
        await told.wait()
        attending.cancel()
        await asyncio.wait({attending}, timeout=5)
        self.assertTrue(attending.cancelled())
        self.assertEqual(self.reasons(), [Reason.ENDED])
        self.assertTrue(aside.settle(5))
        told_of = [record.getMessage() for record in self.records]
        self.assertTrue(any("call c7 left work" in one for one in told_of), told_of)

    async def test_work_that_is_stopped_before_it_begins_warns_of_nothing(self):
        async def converse() -> None:
            await asyncio.sleep(0)

        with warnings.catch_warnings(record=True) as warned:
            warnings.simplefilter("always")
            work = Work(converse(), "c7")
            work.main.cancel()
            await asyncio.wait({work.main})
            del work
            gc.collect()
        self.assertEqual([str(one.message) for one in warned], [])


class Shares(Attends):
    async def test_attendants_of_several_calls_count_what_is_stuck_together(self):
        opened, stuck = asyncio.Event(), []

        async def holds() -> None:
            while not opened.is_set():
                try:
                    await opened.wait()
                except asyncio.CancelledError:
                    continue

        async def converse(_: Brief, talk: Talk) -> None:
            asyncio.create_task(holds())
            talk.leave(Why.SAID)

        for calls in (1, 2):
            attendant = Attendant(BRIEF, converse, stuck=stuck)
            await attendant.talk(Held().having())
            self.assertEqual(len(stuck), calls)
        opened.set()
        await Attendant(BRIEF, self.leaves, stuck=stuck).talk(Held().having())
        self.assertEqual(stuck, [])

    async def leaves(self, _: Brief, talk: Talk) -> None:
        talk.leave(Why.SAID)


if __name__ == "__main__":
    unittest.main()
