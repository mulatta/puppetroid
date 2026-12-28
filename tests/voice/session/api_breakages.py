import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tests/adapter/call_service"))

import breakages as runner

Breakage = runner.Breakage

API = [
    Breakage(
        "an agent of another version is let in",
        "agent.py",
        'if _count(given, "version") != VERSION:',
        'if _count(given, "version") < VERSION:',
        "test_api.Refuses.test_another_version_is_refused_with_what_to_do",
    ),
    Breakage(
        "a missing brief for incoming calls counts as none",
        "agent.py",
        'if "incoming" not in given:',
        "if False:",
        "test_api.Refuses.test_a_missing_value_is_refused_by_its_name",
    ),
    Breakage(
        "a sentence that the brief leaves out counts as none",
        "brief.py",
        "if key in holder and holder[key] is None:",
        "if holder.get(key) is None:",
        "test_api.Refuses.test_a_missing_value_is_refused_by_its_name",
    ),
    Breakage(
        "the place of the query wins over the one of the header",
        "agent.py",
        "        if after is None:\n            after = request.query",
        '        if after is None or "after" in request.query:\n'
        "            after = request.query",
        "test_api.Places.test_the_place_in_the_header_wins",
    ),
    Breakage(
        "a place of another run is taken",
        "agent.py",
        "if run != feed.run or not feed.knows(int(after)):",
        "if not feed.knows(int(after)):",
        "test_api.Places.test_a_place_that_the_program_does_not_know_is_refused",
    ),
    Breakage(
        "a place that is too old skips events without a word",
        "feed.py",
        "return self.last - len(self._events) <= seq <= self.last",
        "return seq <= self.last",
        "test_api.Feeds.test_a_place_that_is_too_old_or_yet_to_come_is_not_known",
    ),
    Breakage(
        "a failure of the program is told with its value",
        "agent.py",
        'aside(partial(log.error, "a request failed: %s", place(failure)))',
        'aside(partial(log.error, "a request failed: %s", failure))',
        "test_api.Refuses.test_a_failure_of_the_program_tells_no_value",
    ),
    Breakage(
        "a second agent takes the place of the first",
        "desk.py",
        '        if self._present:\n            raise Declined("taken"',
        '        if False:\n            raise Declined("taken"',
        "test_api.Refuses.test_a_second_agent_is_refused_and_the_first_goes_on",
    ),
    Breakage(
        "calls are answered while no agent listens",
        "desk.py",
        "or not self._present\n",
        "or False\n",
        "test_api_calls.Alone.test_no_call_is_answered_without_a_brief_or_without_an_agent",
    ),
    Breakage(
        "a call goes on without its agent",
        "desk.py",
        'call.finish("agent_gone")',
        "pass",
        "test_api_calls.Alone.test_an_agent_that_is_gone_ends_the_call_with_the_goodbye",
    ),
    Breakage(
        "an agent that came back loses its call",
        "desk.py",
        "            self._leaving.cancel()",
        "            pass",
        "test_api_calls.Alone.test_an_agent_that_comes_back_goes_on_from_its_place",
    ),
    Breakage(
        "a new agent does not learn of the call that is on",
        "desk.py",
        "return current.began_at - 1",
        "return self.feed.last",
        "test_api_calls.Alone.test_a_new_agent_reads_the_call_that_is_on_from_its_ring",
    ),
    Breakage(
        "a dial that is sent again is another call",
        "desk.py",
        "if (dialed := self._dials.get(client_key)) is not None:",
        "if (dialed := self._dials.get(number)) is not None:",
        "test_api_calls.Dials.test_a_dial_that_is_sent_again_rings_once",
    ),
    Breakage(
        "the key of a dial stays with the program",
        "desk.py",
        "self._line.dial(number, client_key)",
        "self._line.dial(number)",
        "test_api_live.Live.test_a_dial_that_is_sent_again_to_another_run_rings_once",
    ),
    Breakage(
        "a call that still rings cannot be given up",
        "conversation.py",
        "            self.give_up()\n",
        "            pass\n",
        "test_api_calls.Dials.test_an_end_gives_up_a_call_that_still_rings",
    ),
    Breakage(
        "a cut that is learned late ends the next turn",
        "conversation.py",
        "if speech.cut and not self._script.sounds",
        "if not self._script.sounds",
        "test_conversation.Turns.test_a_cut_that_is_learned_late_leaves_the_next_turn_alone",
    ),
    Breakage(
        "a piece that comes after the cut goes on with the answer",
        "conversation.py",
        "        if speech.open:\n            new",
        "        if True:\n            new",
        "test_api_calls.Interrupted.test_pieces_that_come_after_the_cut_are_dropped",
    ),
    Breakage(
        "the last words of the person are lost",
        "conversation.py",
        '        self._records("person", self._guess)\n',
        "",
        "test_api_calls.Ends.test_the_words_before_a_hang_up_are_in_the_record",
    ),
    Breakage(
        "a later reason hides the first",
        "conversation.py",
        "        if self.leaving:\n            return\n        self._why = why, detail",
        "        self._why = why, detail",
        "test_conversation.Turns.test_the_first_reason_to_end_a_call_is_the_one_that_is_told",
    ),
    Breakage(
        "a call runs past the time of its brief",
        "conversation.py",
        "min(end.seconds, ",
        "min(end.seconds * 9, ",
        "test_api_calls.Ends.test_a_call_ends_after_the_time_of_its_brief",
    ),
    Breakage(
        "the service ends a call before the goodbye",
        "conversation.py",
        "left - min(LAST_S, left / 2)",
        "left",
        "test_api_calls.Limited.test_the_goodbye_comes_before_the_limit_of_the_service",
    ),
    Breakage(
        "the agent is not told that the time is nearly over",
        "conversation.py",
        "talks_s - notice_s, self._closes",
        "talks_s, self._closes",
        "test_conversation.Turns.test_the_agent_is_told_before_the_time_of_the_brief_is_over",
    ),
    Breakage(
        "the goodbye waits for a long answer",
        "conversation.py",
        "        self.orders.put_nowait(Cut())\n",
        "",
        "test_api_calls.Ends.test_the_time_of_the_brief_cuts_the_answer_and_says_the_goodbye",
    ),
    Breakage(
        "a sentence waits for the end of the answer",
        "brain.py",
        "        if order.text:\n",
        '        if order.text and order.then == "end":\n',
        "test_api_calls.Answers.test_a_sentence_is_read_before_the_answer_is_over",
    ),
    Breakage(
        "a pause waits for what follows",
        "brain.py",
        'if order.then == "pause":',
        "if False:",
        "test_api_calls.Answers.test_an_answer_that_pauses_is_read_at_once_and_goes_on",
    ),
    Breakage(
        "the announcement is cut by the first word of the person",
        "brain.py",
        "words.interruptible = False",
        "words.interruptible = True",
        "test_api_calls.Talks.test_the_announcement_is_said_first_and_nobody_cuts_it",
    ),
    Breakage(
        "a second noise in a row leaves the person in silence",
        "brain.py",
        "max_consecutive_recoveries=sys.maxsize",
        "max_consecutive_recoveries=1",
        "test_api_calls.Interrupted.test_every_noise_that_cuts_an_answer_asks_the_agent_to_go_on",
    ),
    Breakage(
        "a mute voice is taken for a silent agent",
        "conversation.py",
        "reads = self._contexts.open is not None",
        "reads = False",
        "test_api_calls.Ends.test_a_voice_that_is_mute_while_the_agent_works_is_the_one_blamed",
    ),
    Breakage(
        "a cut sentence counts as heard",
        "answer.py",
        "at = self.start + sound.heard * (self.end - self.start) // sound.made",
        "return self.end",
        "test_api_calls.Interrupted.test_what_the_phone_played_is_what_the_agent_is_told",
    ),
    Breakage(
        "the program does not hear that it shall stop",
        "cli.py",
        "    loop.add_signal_handler(signal.SIGTERM, task.cancel)\n",
        "",
        "test_api_live.Live.test_a_program_that_is_told_to_stop_hangs_up_and_says_so",
    ),
    Breakage(
        "a step that asyncio tells before a call shows the task that ran",
        "cli.py",
        '    logging.getLogger("asyncio").addFilter(keeps_no_word)\n',
        "",
        "test_api_calls.Talks.test_a_step_that_asyncio_tells_has_no_word_once_the_program_serves",
    ),
]


if __name__ == "__main__":
    runner.SERVICE = Path("src/puppetroid_voice")
    here = Path(__file__).parent
    runner.PATHS = [here, here.parent / "bench"]
    runner.MEMORY = 16 << 30
    runner.BREAKAGES = API
    raise SystemExit(runner.main())
