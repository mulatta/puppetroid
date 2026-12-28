import os
import resource
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SERVICE = Path("src/puppetroid/adapter/call_service")
TIME_S = 60
MEMORY: int = 2 << 30
PATHS: list[Path] = []


@dataclass(frozen=True)
class Breakage:
    what: str
    file: str
    old: str
    new: str
    test: str


BREAKAGES = [
    Breakage(
        "a request of an earlier run acts",
        "call.py",
        "if request.run != now.run:",
        "if request.run > now.run:",
        "test_requests.Restarted.test_a_request_from_before_a_restart_does_nothing",
    ),
    Breakage(
        "any hold of the client stands for the one of the call",
        "call.py",
        "and compare_digest(hold.value.encode(), value.encode())",
        "and value != ''",
        "test_take.Take.test_another_program_of_the_holder_takes_the_call_without_the_right",
    ),
    Breakage(
        "another client uses a hold that it learned",
        "call.py",
        "and hold.name.client == by.name\n                and",
        "and",
        "test_calls.Answers.test_the_client_that_answers_holds_the_call_and_no_other_has_it",
    ),
    Breakage(
        "a used key makes a second hold",
        "call.py",
        "if name in now.used:",
        "if name in ():",
        "test_requests.GivenUp.test_a_key_that_was_given_up_first_answers_nothing",
    ),
    Breakage(
        "a repeated request is refused in place of joining the first",
        "call.py",
        "if hold is not None and hold.name == name:",
        "if hold is None and hold == name:",
        "test_calls.Answers.test_a_repeated_answer_reaches_the_phone_once",
    ),
    Breakage(
        "an end that worked is refused when it is sent again",
        "call.py",
        'return "ended" if isinstance(request, Answer | Take | Open) else Go.OVER',
        'return "ended"',
        "test_calls.Ends.test_a_client_declines_a_ringing_call",
    ),
    Breakage(
        "a client without the right takes a call",
        "call.py",
        "if hold.name.client != by.name and not by.take:",
        "if by.name == '':",
        "test_calls.Answers.test_the_client_that_answers_holds_the_call_and_no_other_has_it",
    ),
    Breakage(
        "a program needs the right to take a call of its own token",
        "call.py",
        "if hold.name.client != by.name and not by.take:",
        "if not by.take:",
        "test_take.Take.test_another_program_of_the_holder_takes_the_call_without_the_right",
    ),
    Breakage(
        "a take comes before the word of the phone on the answer",
        "call.py",
        'if now.call.state != "active" or now.answering:',
        'if now.call.state != "active":',
        "test_take.Refusals.test_a_call_that_still_rings_until_an_event_says_it_does_not",
    ),
    Breakage(
        "a call that rings is taken",
        "call.py",
        'if now.call.state != "active" or now.answering:',
        "if now.answering:",
        "test_take.Refusals.test_a_ringing_call_whose_answer_the_phone_took",
    ),
    Breakage(
        "a take comes beside an end",
        "call.py",
        "if now.ending:",
        "if now.ending and isinstance(request, Answer):",
        "test_requests.Meeting.test_an_end_that_came_first_keeps_every_take_out",
    ),
    Breakage(
        "an answer comes beside a decline",
        "call.py",
        "if now.ending:",
        "if now.ending and isinstance(request, Take):",
        "test_requests.Ending.test_a_call_whose_decline_the_phone_took_is_nobodys_to_answer",
    ),
    Breakage(
        "a decline is passed on for a call that does not ring",
        "call.py",
        'if call.state != "ringing":',
        "if call.over:",
        "test_calls.Ends.test_a_decline_that_comes_too_late_says_that_the_call_does_not_ring",
    ),
    Breakage(
        "a call that is over still shows its hold",
        "call.py",
        "hold=mine.value if mine and not call.over else None",
        "hold=mine.value if mine else None",
        "test_call.Views.test_a_call_that_is_over_shows_its_last_holder_and_no_hold",
    ),
    Breakage(
        "another client sees the key of a hold",
        "call.py",
        "hold_key=mine.name.key if mine else None",
        "hold_key=hold.name.key if hold else None",
        "test_take.Take.test_two_clients_take_the_call_from_each_other",
    ),
    Breakage(
        "another client sees the number of a call that it may not be served",
        "call.py",
        "number=call.number if call.served or mine else None",
        "number=call.number",
        "test_calls.Rings.test_a_held_call_goes_on_when_its_number_is_denied",
    ),
    Breakage(
        "another client sees the key of a dial",
        "call.py",
        "dial_key=dial.key if dial is not None and dial.client == client else None",
        "dial_key=dial.key if dial is not None else None",
        "test_requests.Dials.test_the_dial_shows_its_hold_only_while_the_call_has_it",
    ),
    Breakage(
        "a withdrawn call still says its number",
        "call.py",
        'rev=call.rev, state="withdrawn")',
        'rev=call.rev, state="withdrawn", number=call.number)',
        "test_calls.Rings.test_a_number_that_was_denied_goes_out_no_more",
    ),
    Breakage(
        "a denied number is still shown as listed",
        "call.py",
        'caller="listed" if call.listed else "stranger"',
        'caller="listed"',
        "test_calls.Serving.test_the_caller_is_the_one_that_the_number_is_now",
    ),
    Breakage(
        "a held call vanishes when its number is denied",
        "call.py",
        "return self.served or self.hold is not None",
        "return self.served",
        "test_calls.Rings.test_a_held_call_goes_on_when_its_number_is_denied",
    ),
    Breakage(
        "the value of a hold is printed",
        "call.py",
        "class Hold:\n    value: str = field(repr=False)",
        "class Hold:\n    value: str = field(repr=True)",
        "test_call.Secrets.test_no_value_and_no_key_and_no_number_is_in_what_a_log_would_print",
    ),
    Breakage(
        "a change keeps the number of the last one",
        "desk.py",
        "        self._rev += 1\n",
        '        self._rev += new.get("state") != "active"\n',
        "test_revisions.Counted.test_each_change_takes_the_next_number_of_one_counter",
    ),
    Breakage(
        "no event says that a call became active",
        "desk.py",
        "        self._publish(live.call)\n",
        '        if new.get("state") != "active":\n            self._publish(live.call)\n',
        "test_revisions.Counted.test_each_change_takes_the_next_number_of_one_counter",
    ),
    Breakage(
        "no event says that the phone took the answer",
        "desk.py",
        "            self._leave_vacant(live)\n            self._change(live)\n",
        "            self._leave_vacant(live)\n",
        "test_take.Refusals.test_a_call_that_still_rings_until_an_event_says_it_does_not",
    ),
    Breakage(
        "a stream hears of a call that it was never shown",
        "desk.py",
        "                watcher.shown.discard(call.id)\n            else:\n                continue\n",
        "                watcher.shown.discard(call.id)\n",
        "test_revisions.Noticed.test_a_stream_hears_of_no_call_that_it_was_never_shown",
    ),
    Breakage(
        "a withdrawn call is not told",
        "desk.py",
        "            elif call.id in watcher.shown:\n",
        "            elif call.id not in watcher.shown:\n",
        "test_calls.Rings.test_a_number_that_was_denied_goes_out_no_more",
    ),
    Breakage(
        "a stream that nobody reads grows without end",
        "desk.py",
        "if watcher.news.qsize() >= MAX_NEWS:",
        "if watcher.news.qsize() < 0:",
        "test_calls.Rings.test_a_stream_that_nobody_reads_ends",
    ),
    Breakage(
        "a list does not notice what the operator changed",
        "desk.py",
        "        self._notice_all()\n",
        "",
        "test_revisions.Noticed.test_a_list_notices_each_call_with_a_number_of_its_own",
    ),
    Breakage(
        "a request does not notice what the operator changed",
        "desk.py",
        "        if live is not None:\n            self._notice(live)\n        held =",
        "        held =",
        "test_requests.GivenUp.test_a_call_that_is_hidden_uses_up_no_key",
    ),
    Breakage(
        "a list lacks a call that is on",
        "desk.py",
        "return Listing(self._run, self._rev, views)",
        "return Listing(self._run, self._rev, views[:1])",
        "test_revisions.Counted.test_a_list_an_error_and_a_call_show_the_pair_of_their_moment",
    ),
    Breakage(
        "a call that ended is forgotten one too early",
        "desk.py",
        "ended[:-KEPT]",
        "ended[: 1 - KEPT]",
        "test_revisions.Forgotten.test_the_oldest_is_forgotten_as_one_more_call_ends",
    ),
    Breakage(
        "the used keys go with the call",
        "desk.py",
        "            del self._calls[forgotten]\n",
        "            del self._calls[forgotten]\n            self._used.pop(forgotten, None)\n",
        "test_requests.Again.test_a_used_key_stays_used_after_the_service_forgot_its_call",
    ),
    Breakage(
        "a key that is given up is not used up",
        "desk.py",
        "            self._used.setdefault(id, set()).add(Name(client, request.key))\n",
        "            pass\n",
        "test_requests.GivenUp.test_a_take_that_comes_late_is_kept_out_by_its_given_up_key",
    ),
    Breakage(
        "the time of a call begins with the word on the answer",
        "desk.py",
        "        if live.since is None:\n",
        "        if live.since is None or live.held.answering:\n",
        "test_calls.Late.test_the_time_of_a_call_that_became_active_first_runs_from_there",
    ),
    Breakage(
        "a call lasts longer than its limit",
        "desk.py",
        "live.since + longest_s, self._hang_up",
        "live.since + 20 * longest_s, self._hang_up",
        "test_calls.Longest.test_a_call_ends_at_its_longest_time",
    ),
    Breakage(
        "a taken call keeps the shorter limit",
        "desk.py",
        "self._limit(live, self._longest_taken_s)",
        "self._limit(live, self._longest_s)",
        "test_take.Longest.test_a_call_that_was_taken_ends_at_its_own_longest_time",
    ),
    Breakage(
        "the time to open the WebSocket begins before the word of the phone",
        "desk.py",
        "            if not live.held.answering:\n                self._leave_vacant(live)\n",
        "            self._leave_vacant(live)\n",
        "test_calls.Late.test_the_time_to_open_the_websocket_runs_from_the_word_of_the_phone",
    ),
    Breakage(
        "a take begins the time to open the WebSocket anew",
        "desk.py",
        '        self._part(live, "taken", "taken")\n',
        '        self._part(live, "taken", "taken")\n        self._stop_vacant(live)\n        self._leave_vacant(live)\n',
        "test_take.Wait.test_takes_without_audio_do_not_stop_the_time_to_open_it",
    ),
    Breakage(
        "a WebSocket whose audio is not open stops the time",
        "desk.py",
        "if live.vacant is None and (live.seat is None or not live.seat.open):",
        "if live.vacant is None and live.seat is None:",
        "test_dials.Talking.test_an_audio_that_fails_to_open_after_the_pickup_adds_no_time",
    ),
    Breakage(
        "a call without a WebSocket goes on",
        "desk.py",
        'REOPEN_S, self._hang_up, live, "unattended"',
        '1000 * REOPEN_S, self._hang_up, live, "unattended"',
        "test_calls.Ends.test_a_call_that_got_no_websocket_ends",
    ),
    Breakage(
        "an end without an answer leaves the call free",
        "desk.py",
        '        if _error(outcome) in (None, "unknown"):\n            ending.phone',
        "        if _error(outcome) is None:\n            ending.phone",
        "test_take.Ending.test_an_end_without_an_answer_is_asked_again_until_the_call_is_over",
    ),
    Breakage(
        "a decline without an answer leaves the call free",
        "desk.py",
        '        if _error(outcome) in (None, "unknown"):\n            ending.phone',
        "        if _error(outcome) is None:\n            ending.phone",
        "test_requests.Ending.test_a_call_whose_decline_got_no_word_is_nobodys_to_answer",
    ),
    Breakage(
        "an end that the phone took leaves the call free",
        "desk.py",
        '        if _error(outcome) in (None, "unknown"):\n            ending.phone',
        '        if _error(outcome) == "unknown":\n            ending.phone',
        "test_take.Ending.test_an_end_without_effect_is_asked_again_until_the_call_is_over",
    ),
    Breakage(
        "an end that the phone may have is asked only once",
        "desk.py",
        'return self.wanted or self.phone == "may have it"',
        "return self.wanted",
        "test_requests.Ending.test_a_call_whose_decline_the_phone_took_is_nobodys_to_answer",
    ),
    Breakage(
        "an end goes with its hold",
        "desk.py",
        'endings[:] = [ending for ending in endings if ending.phone != "unasked"]',
        "endings.clear()",
        "test_requests.Ending.test_an_end_outlives_the_hold_that_the_phone_never_took",
    ),
    Breakage(
        "an end that the service wanted outlives the hold that the phone never took",
        "desk.py",
        "            ending.wanted = False\n",
        "            pass\n",
        "test_calls.Ends.test_an_answer_that_never_reached_the_phone_declines_no_call",
    ),
    Breakage(
        "a decline goes with the connection to the owner",
        "desk.py",
        "        self._end_until_over(id)\n        if self._meant_for",
        "        self._endings.pop(id, None)\n        if self._meant_for",
        "test_requests.Ending.test_a_decline_outlives_the_connection_to_the_owner",
    ),
    Breakage(
        "nobody asks for the end of a call that rings again",
        "desk.py",
        "        self._end_until_over(id)\n        if self._meant_for",
        "        if self._meant_for",
        "test_requests.Ending.test_a_decline_outlives_the_connection_to_the_owner",
    ),
    Breakage(
        "a refused decline frees the call from one that the phone took",
        "desk.py",
        "                endings.remove(ending)\n                if ending.wanted:",
        "                endings.clear()\n                if ending.wanted:",
        "test_requests.Ending.test_a_second_decline_that_the_phone_refused_frees_no_call",
    ),
    Breakage(
        "a call whose end was given up is not ended later",
        "desk.py",
        "        if self._until_over.get(id) is over:\n",
        "        if over is None:\n",
        "test_calls.Ends.test_a_hold_that_the_phone_took_after_one_that_it_did_not_is_ended",
    ),
    Breakage(
        "an end that the phone refused keeps the call from a take",
        "desk.py",
        '        elif ending.phone == "asked":\n',
        '        elif ending.phone == "asked" and ending.wanted:\n',
        "test_take.Ending.test_an_end_that_the_phone_refused_leaves_the_call_to_a_take",
    ),
    Breakage(
        "an end that the phone refused stays the cause",
        "desk.py",
        '        elif ending.phone == "asked":\n',
        '        elif ending.phone == "asked" and ending.wanted:\n',
        "test_calls.Causes.test_a_decline_that_the_phone_refused_ended_no_call",
    ),
    Breakage(
        "the end that came last is the cause",
        "desk.py",
        "for one in self._endings[id] if one.phone",
        "for one in self._endings[id][::-1] if one.phone",
        "test_calls.Causes.test_the_end_that_came_first_is_the_cause",
    ),
    Breakage(
        "an end that the phone refused stays before one that it took",
        "desk.py",
        "                    endings.append(ending)\n        return outcome",
        "                    endings.insert(0, ending)\n                    ending.phone = 'asked'\n        return outcome",
        "test_calls.Causes.test_an_end_of_a_client_after_one_that_the_phone_refused",
    ),
    Breakage(
        "an end overtakes the answer that made its hold",
        "desk.py",
        "if held.word is not None and held.answering:",
        "if held is None:",
        "test_calls.Ends.test_an_end_of_a_refused_answer_finds_no_hold",
    ),
    Breakage(
        "a take slips in between the word on an answer and its end",
        "desk.py",
        '        ending = Ending("client", _by(client))\n        self._endings[id].append(ending)\n        try:\n',
        '        ending = Ending("client", _by(client))\n        try:\n            await asyncio.wait({held.word}) if held.word else None\n            await asyncio.sleep(0.1)\n            self._endings[id].append(ending)\n',
        "test_requests.Meeting.test_no_take_comes_between_the_word_on_an_answer_and_its_end",
    ),
    Breakage(
        "the service asks for an end once and gives up",
        "desk.py",
        "            pause_s = RETRY_S\n",
        "            return\n",
        "test_calls.Ends.test_an_end_that_failed_is_sent_again",
    ),
    Breakage(
        "a connected call that nobody holds goes on",
        "desk.py",
        "        if live is None or live.held is None:\n            self._end_unheld(id)\n",
        "",
        "test_calls.Unheld.test_a_call_that_was_held_before_a_restart_is_ended",
    ),
    Breakage(
        "a call goes on whose answer the phone refused too late",
        "desk.py",
        '        if live.call.state == "active":\n            self._end_unheld(live.call.id)\n',
        "",
        "test_calls.Answers.test_an_answer_that_the_phone_refused_leaves_an_active_call_to_nobody",
    ),
    Breakage(
        "the service ends a call that rings",
        "desk.py",
        "                    self._rings(id, shown(given, self._home))\n                return\n",
        "                    self._rings(id, shown(given, self._home))\n",
        "test_calls.Unheld.test_a_call_that_rings_is_left_to_ring",
    ),
    Breakage(
        "a call that the phone did not take stays held",
        "desk.py",
        'if answered and _reason(outcome) == "not_holder":',
        "if held.gone == 'never':",
        "test_calls.Ends.test_an_answer_that_never_reached_the_phone_declines_no_call",
    ),
    Breakage(
        "an active call that the phone did not take stays held",
        "desk.py",
        'if answered and _reason(outcome) == "not_holder":',
        'if live.call.state == "ringing" and _reason(outcome) == "not_holder":',
        "test_calls.Ends.test_an_active_call_that_the_owner_gave_nobody_is_let_go",
    ),
    Breakage(
        "a refused answer keeps the call",
        "desk.py",
        '        else:\n            self._release(live, "refused")\n',
        "        else:\n            self._change(live)\n",
        "test_calls.Answers.test_an_answer_that_the_phone_refused_leaves_the_call_to_others",
    ),
    Breakage(
        "an answer that is refused after the end takes the last holder away",
        "desk.py",
        '        if live.call.over:\n            error = "ended"\n        elif',
        "        if",
        "test_requests.Ended.test_a_late_refusal_changes_nothing_of_a_call_that_is_over",
    ),
    Breakage(
        "a repeated answer hides that no word came",
        "desk.py",
        "            raise self._declined(word.error, live, client)\n        return view(live.call, client)\n",
        "            return view(live.call, client)\n        return view(live.call, client)\n",
        "test_requests.Joined.test_an_answer_that_got_no_word_repeats_its_error_with_the_call_now",
    ),
    Breakage(
        "a declined call does not say that a client ended it",
        "desk.py",
        '            ending = Ending("client", _by(client))\n',
        "            ending = Ending(None, _by(client))\n",
        "test_calls.Ends.test_a_client_declines_a_ringing_call",
    ),
    Breakage(
        "a lost owner leaves its calls on",
        "desk.py",
        '                self._over(live, "owner")\n',
        "                pass\n",
        "test_calls.Owner.test_a_ringing_call_comes_back_with_the_connection",
    ),
    Breakage(
        "a known dial is refused once the right is gone",
        "desk.py",
        "        if known is None:\n            sending = self._place_dial",
        "        if self._rights(client).dial == 'none':\n            raise self._declined('dial_not_allowed')\n        if known is None:\n            sending = self._place_dial",
        "test_requests.Dials.test_a_known_key_brings_its_dial_before_any_other_check",
    ),
    Breakage(
        "a repeated dial is read with the country of today",
        "desk.py",
        "shown(number, known.home or self._home)",
        "shown(number, self._home)",
        "test_requests.Dials.test_a_number_is_read_with_the_country_that_the_dial_had",
    ),
    Breakage(
        "a repeated dial is read with the national prefix of today",
        "dials.py",
        "return Home(self.country, self.prefix)",
        "return Home.of(self.country)",
        "test_requests.Dials.test_a_number_is_read_with_the_prefix_that_the_dial_had",
    ),
    Breakage(
        "a dial from before its country was kept is read with none",
        "desk.py",
        "shown(number, known.home or self._home)",
        "shown(number, known.home)",
        "test_requests.Dials.test_a_dial_from_before_its_country_was_kept_is_read_with_the_one_now",
    ),
    Breakage(
        "a command reads a number without the country of the service",
        "numbers.py",
        "written(number, None if country is None else Home(country, prefix))",
        "written(number)",
        "test_dials.Other.test_the_prefix_gives_way_to_the_country_code",
    ),
    Breakage(
        "the service does not keep its country for the commands",
        "cli.py",
        "            numbers.keep_home(home)\n",
        "",
        "test_cli.Process.test_the_national_prefix_that_the_host_names_is_taken_off",
    ),
    Breakage(
        "a dial is refused with the number that it showed",
        "desk.py",
        "known.number not in (number, shown(",
        "known.number not in (None, shown(",
        "test_dials.Other.test_a_dial_from_before_the_country_was_kept_is_the_same_by_its_number",
    ),
    Breakage(
        "a second request for a dial does not wait for the first",
        "desk.py",
        "        elif sending is None:\n",
        "        else:\n",
        "test_dials.Placing.test_a_second_request_waits_for_the_first_and_dials_once",
    ),
    Breakage(
        "a client dials beside a call that is on",
        "desk.py",
        "if self._sending or any(not live.call.over for live in self._calls.values()):",
        "if self._sending:",
        "test_dials.Refusals.test_no_dial_beside_a_call_that_the_service_shows",
    ),
    Breakage(
        "a client dials a blocked number",
        "desk.py",
        "            or standing is Standing.BLOCKED\n",
        "",
        "test_dials.Refusals.test_no_client_dials_a_blocked_number",
    ),
    Breakage(
        "a client dials a number that the host never dials",
        "desk.py",
        "            or plain.startswith(self._never_dial)\n",
        "",
        "test_dials.Never.test_no_client_dials_a_number_that_starts_as_the_host_names",
    ),
    Breakage(
        "a dial shows the hold of a take as its own",
        "desk.py",
        'made = held is not None and held.hold.began == "dial"',
        "made = held is not None",
        "test_requests.Dials.test_the_dial_shows_its_hold_only_while_the_call_has_it",
    ),
    Breakage(
        "a dial that is turned off says that the phone is busy",
        "desk.py",
        '"not_declared": "not_enabled"',
        '"not_declared": "busy"',
        "test_dials.Outcomes.test_a_phone_whose_dialing_is_off_is_a_failed_dial",
    ),
    Breakage(
        "a dialed call that nobody picked up ends without its reason",
        "desk.py",
        'return "time_limit" if why == "limit" else why',
        'return "other" if why == "limit" else why',
        "test_dials.Ringing.test_the_owner_ends_a_call_that_nobody_picks_up",
    ),
    Breakage(
        "a WebSocket opens for a hold that was lost while it opened",
        "desk.py",
        "            try:\n                self._judged(client, id, request)\n",
        "            try:\n",
        "test_take.Take.test_a_client_that_lost_the_call_while_it_opened_hears_nothing",
    ),
    Breakage(
        "a WebSocket that waited opens for a hold that was lost",
        "desk.py",
        "            await live.seat.left.wait()\n            self._judged(client, id, request)\n",
        "            await live.seat.left.wait()\n",
        "test_audio.Leave.test_a_websocket_that_waited_for_a_call_that_nobody_holds_is_refused",
    ),
    Breakage(
        "a second WebSocket leaves the first one open",
        "desk.py",
        "        while live.seat is not None:\n            live.seat.shut.set()\n",
        "        while live.seat is not None:\n",
        "test_audio.Leave.test_a_newer_websocket_of_the_client_takes_the_place",
    ),
    Breakage(
        "an end over the WebSocket of an earlier hold ends the call",
        "desk.py",
        "        if live.held is held:\n            self._hang_up",
        "        if held:\n            self._hang_up",
        "test_take.Ending.test_the_client_that_lost_the_call_cannot_end_it",
    ),
    Breakage(
        "the client is told more time than it has",
        "desk.py",
        "return max(0, int(left))",
        "return max(0, int(left) + 30)",
        "test_audio.SecondsLeft.test_start_says_how_long_the_call_may_still_last",
    ),
    Breakage(
        "the time to open the WebSocket is shorter than the contract says",
        "desk.py",
        "REOPEN_S = 5.0",
        "REOPEN_S = 0.5",
        "test_contract_calls_api.File.test_the_limits_are_the_ones_of_the_code",
    ),
    Breakage(
        "an earlier hold still hears the call",
        "talk.py",
        "                if not self._hears():\n                    return None\n                if idle",
        "                if idle",
        "test_talk.Gone.test_no_audio_and_no_mark_reaches_the_client_after_its_hold",
    ),
    Breakage(
        "an earlier hold still speaks",
        "talk.py",
        "            if self.seat.held.gone is not None:\n                continue\n            try:",
        "            try:",
        "test_talk.Gone.test_no_message_of_the_client_reaches_the_phone_after_its_hold",
    ),
    Breakage(
        "the audio of a call goes on after the owner is lost",
        "desk.py",
        "        for seat in self._seats:\n            seat.lose()\n",
        "",
        "test_recorded_calls.Lost.test_what_the_other_party_says_after_the_owner_is_lost_reaches_nobody",
    ),
    Breakage(
        "a call that left the list of ended calls keeps its audio without the owner",
        "desk.py",
        "        for seat in self._seats:\n",
        "        for seat in [one.seat for one in self._calls.values() if one.seat]:\n",
        "test_recorded_calls.Forsaken.test_a_call_that_left_the_list_of_ended_calls_ends_with_the_owner_too",
    ),
    Breakage(
        "a reader that outlived its WebSocket keeps its audio without the owner",
        "desk.py",
        "            if seat.hearing is None or seat.hearing.done():\n                self._seats.discard(seat)\n            else:\n                seat.hearing.add_done_callback(lambda _: self._seats.discard(seat))\n",
        "            self._seats.discard(seat)\n",
        "test_recorded_calls.Forsaken.test_a_reader_that_outlived_its_websocket_ends_with_the_owner_too",
    ),
    Breakage(
        "a WebSocket reads on for the end of its call after the owner is lost",
        "desk.py",
        "        self.lost = True\n        self.shut.set()\n",
        "        self.lost = True\n",
        "test_audio.Over.test_what_waited_when_the_call_ended_is_dropped_with_the_owner_too",
    ),
    Breakage(
        "what waited for the client is told after the owner was lost",
        "talk.py",
        "return not self.seat.lost and self.seat.held.gone in HEARS",
        "return self.seat.held.gone in HEARS",
        "test_talk.Gone.test_what_waited_for_the_client_is_dropped_once_the_owner_is_lost",
    ),
    Breakage(
        "a count that was read before the owner was lost closes the recording",
        "talk.py",
        "self.told = told if final and not self.seat.lost else None",
        "self.told = told if final else None",
        "test_talk.Reading.test_a_count_that_was_read_before_the_owner_was_lost_is_no_count",
    ),
    Breakage(
        "no line says how much audio arrived after the end of a call",
        "desk.py",
        'f" {sound.late} samples arrived after the end with {live.call.why}"',
        'f" 0 samples arrived after the end with {live.call.why}"',
        "test_dials.Logged.test_a_line_says_how_much_audio_arrived_after_the_end",
    ),
    Breakage(
        "what came before the end of a call is not told",
        "talk.py",
        "if not self._hears():",
        "if self.seat.held.gone is not None:",
        "test_talk.Gone.test_what_came_before_the_end_of_the_call_still_reaches_the_client",
    ),
    Breakage(
        "a start that waited for the client is not told after the end of the call",
        "talk.py",
        "                    case Start(rate=rate):\n                        if not self._records():\n",
        "                    case Start() if self.seat.held.gone is not None:\n                        return None\n                    case Start(rate=rate):\n                        if not self._records():\n",
        "test_talk.Gone.test_a_start_that_comes_after_the_end_of_the_call_reaches_the_client",
    ),
    Breakage(
        "a long message goes on after its hold",
        "talk.py",
        "            if held.gone is not None:\n                return\n",
        "",
        "test_talk.Gone.test_a_long_message_stops_where_the_hold_ended",
    ),
    Breakage(
        "a WebSocket whose hold is over says that it was replaced",
        "talk.py",
        "            if self.seat.held.gone is not None:\n                close = GONE[self.seat.held.gone]\n            else:\n                close = done[0] if done else REPLACED\n",
        "            close = done[0] if done else REPLACED\n",
        "test_take.Take.test_a_client_with_the_right_goes_on_with_the_call",
    ),
    Breakage(
        "no message says which hold a WebSocket has",
        "talk.py",
        '            await self._tell(type="held", call=asdict(held))\n',
        "            pass\n",
        "test_take.Take.test_the_same_take_sent_again_opens_the_websocket_of_its_hold",
    ),
    Breakage(
        "the end of a call is told twice",
        "talk.py",
        '                    await self._tell(type="ended", why=self.live.call.why)\n',
        '                    await self._tell(type="ended", why=self.live.call.why)\n                    await self._tell(type="ended", why=self.live.call.why)\n',
        "test_audio.Carry.test_the_other_party_hangs_up",
    ),
    Breakage(
        "lost audio closes the WebSocket as if the client were slow",
        "talk.py",
        "            return AUDIO_LOST\n",
        "            return TOO_SLOW\n",
        "test_audio.Unseen.test_a_client_learns_that_the_phones_link_stays_away",
    ),
    Breakage(
        "a client may be slower than the contract says",
        "talk.py",
        "SLOW_S = 3",
        "SLOW_S = 90",
        "test_contract_calls_api.File.test_the_limits_are_the_ones_of_the_code",
    ),
    Breakage(
        "a busy phone answers with another status",
        "api.py",
        '    "busy": HTTPStatus.CONFLICT,\n',
        '    "busy": HTTPStatus.BAD_GATEWAY,\n',
        "test_contract_calls_api.File.test_the_errors_are_the_ones_that_the_service_has",
    ),
    Breakage(
        "an answer has a status that the contract does not name",
        "api.py",
        "return web.json_response(asdict(shown))",
        "return web.json_response(asdict(shown), status=202)",
        "test_calls.Rings.test_an_allowed_call_reaches_every_client",
    ),
    Breakage(
        "a call that is over is shown as it was once more",
        "desk.py",
        '        self._change(live, state="ended", why=why)\n',
        '        before = live.call\n        self._change(live, state="ended", why=why)\n        self._publish(before)\n        self._publish(live.call)\n',
        "test_revisions.Noticed.test_a_call_that_is_over_is_noticed_too",
    ),
    Breakage(
        "a lost owner first shows its calls without their holder",
        "desk.py",
        '        self._change(live, state="ended", why=why)\n',
        '        if why == "owner":\n            self._publish(replace(live.call, hold=None))\n        self._change(live, state="ended", why=why)\n',
        "test_take.Meanwhile.test_the_owner_is_lost_during_a_take",
    ),
    Breakage(
        "a second take is not told",
        "desk.py",
        '        self._make_hold(live, name, "take")\n',
        '        watchers = self._watchers\n        if len(self._used[live.call.id]) > 1:\n            self._watchers = set()\n        self._make_hold(live, name, "take")\n        self._watchers = watchers\n',
        "test_take.Take.test_every_stream_hears_of_every_take",
    ),
    Breakage(
        "an answer for a call that is dialing lacks its caller",
        "api.py",
        "        return _answered(await self.desk.answer(request[CLIENT], id, asked))\n",
        '        shown = asdict(await self.desk.answer(request[CLIENT], id, asked))\n        if shown["state"] == "dialing":\n            del shown["caller"]\n        return web.json_response(shown)\n',
        "test_requests.Dials.test_the_key_of_the_dial_is_a_used_key_of_its_call",
    ),
    Breakage(
        "an end of a call that is dialing lacks its number",
        "api.py",
        "        return _answered(await self.desk.end(request[CLIENT], id, asked))\n",
        '        shown = asdict(await self.desk.end(request[CLIENT], id, asked))\n        if shown["state"] == "dialing":\n            del shown["number"]\n        return web.json_response(shown)\n',
        "test_requests.GivenUp.test_the_key_of_a_dial_ends_its_call",
    ),
    Breakage(
        "the event of a call that is over has another name",
        "api.py",
        'return None if seen is None else _event("call", seen)',
        'return None if seen is None else _event("ended" if seen.state == "ended" else "call", seen)',
        "test_revisions.Counted.test_each_change_takes_the_next_number_of_one_counter",
    ),
    Breakage(
        "the query is read before the handshake",
        "api.py",
        "        ws = handshake(request)\n        given = Fields.of_query(",
        "        given = Fields.of_query(request, 'run')\n        given.run\n        ws = handshake(request)\n        given = Fields.of_query(",
        "test_requests.Read.test_the_checks_before_the_call_come_in_their_order",
    ),
    Breakage(
        "a field that is given twice is taken",
        "api.py",
        "if any(len(request.query.getall(name, [])) > 1 for name in names):",
        "if not names:",
        "test_requests.Read.test_a_query_that_the_audio_does_not_take_is_refused",
    ),
    Breakage(
        "a run that is no integer is taken",
        "api.py",
        "if type(run) is not int or run < 1:",
        "if run is None or run < 1:",
        "test_requests.Read.test_a_body_that_the_route_does_not_take_is_refused",
    ),
    Breakage(
        "a stranger learns the run of the service",
        "api.py",
        'Refusal("unauthorized")',
        'self.desk.refusal("unauthorized")',
        "test_calls.Access.test_a_request_without_a_known_token_is_refused",
    ),
    Breakage(
        "a request whose body does not come keeps its connection",
        "api.py",
        "asyncio.timeout(IDLE_S)",
        "asyncio.timeout(None)",
        "test_calls.Strangers.test_a_request_whose_body_does_not_come_is_closed",
    ),
    Breakage(
        "a start shows the run of the last one",
        "store.py",
        "SET run = max(run + 1, ?)",
        "SET run = max(run, ?)",
        "test_requests.Restarted.test_a_request_from_before_a_restart_does_nothing",
    ),
    Breakage(
        "a dial that was sent before a restart stays open",
        "store.py",
        "SET state = 'unknown' WHERE state = 'sent'",
        "SET state = 'sent' WHERE state = 'sent'",
        "test_store.Runs.test_a_dial_that_was_sent_in_the_run_before_has_no_result",
    ),
    Breakage(
        "a new store counts its runs from one",
        "store.py",
        "(int(clock()),)",
        "(0,)",
        "test_store.Runs.test_a_start_takes_the_time_as_its_run",
    ),
    Breakage(
        "a service writes into the file of another program",
        "store.py",
        "if (version or tables) and not _is_ours(version, tables):",
        "if (version and tables) and not _is_ours(version, tables):",
        "test_store.Opening.test_the_file_of_another_program_is_refused_and_left_as_it_was",
    ),
    Breakage(
        "a file of another program that has a run is taken for a store",
        "store.py",
        "return needed <= tables.keys()",
        'return "service" in tables',
        "test_store.Opening.test_the_file_of_another_program_is_refused_and_left_as_it_was",
    ),
    Breakage(
        "a store that lacks its recordings is opened",
        "store.py",
        'needed.add("recordings")',
        "pass",
        "test_store.Opening.test_a_store_that_lacks_the_table_of_its_version_is_refused",
    ),
    Breakage(
        "a store that a later service changed meanwhile gets a lower version",
        "store.py",
        "            if version > VERSION:\n                raise UnknownVersion(path, version)\n            if version == VERSION:\n",
        "            if version == VERSION:\n",
        "test_store.Opening.test_a_store_that_a_later_service_changes_meanwhile_is_left_to_it",
    ),
    Breakage(
        "a store that another makes meanwhile is taken for a foreign file",
        "store.py",
        'with _transaction(self.db, "DEFERRED"):',
        "if self.db:",
        "test_store.Opening.test_a_store_that_another_makes_or_changes_meanwhile_is_ours",
    ),
    Breakage(
        "a store that another opens at the same time is not opened",
        "store.py",
        "_patiently(lambda: self._open(path))",
        "self._open(path)",
        "test_store.Opening.test_a_store_that_another_writes_at_the_moment_is_opened_after_it",
    ),
    Breakage(
        "nothing says that a store is new",
        "store.py",
        "        if is_new:\n            log.warning(",
        "        if is_new is None:\n            log.warning(",
        "test_store.Opening.test_a_store_that_is_made_says_what_it_lacks_and_one_that_is_there_does_not",
    ),
    Breakage(
        "a second service uses the store of the first",
        "cli.py",
        "        if not only:\n",
        "        if only is None:\n",
        "test_cli.Process.test_a_second_service_on_the_same_store_stops_and_writes_nothing",
    ),
    Breakage(
        "a child of the service keeps the lock of the store",
        "../state.py",
        '    with (state_dir / "state.lock").open("w") as file:\n',
        '    with (state_dir / "state.lock").open("w") as file:\n'
        "        __import__('os').set_inheritable(file.fileno(), True)\n",
        "test_cli.Lock.test_a_child_that_outlives_the_service_does_not_keep_the_lock",
    ),
    Breakage(
        "a service opens its store before it has its port",
        "cli.py",
        "    async with bound(args.listen) as listener:\n"
        "        with contextlib.closing(Store(path)) as kept:\n",
        "    with contextlib.closing(Store(path)) as kept:\n"
        "        async with bound(args.listen) as listener:\n",
        "test_cli.Process.test_a_service_whose_port_is_taken_writes_nothing",
    ),
    Breakage(
        "a dial that failed counts for the limit of a day",
        "dials.py",
        "WHERE at > ? AND state != 'failed'",
        "WHERE at > ?",
        "test_dials.Limit.test_a_dial_that_failed_does_not_count",
    ),
    Breakage(
        "a call that is over rings again",
        "desk.py",
        "if live is None and id not in self._gone:",
        "if live is None:",
        "test_calls.Owner.test_a_ring_that_comes_after_the_end_rings_for_nobody",
    ),
    Breakage(
        "a call that no client saw rings again once it is over",
        "desk.py",
        "                self._gone.add(id)\n",
        "                self._gone.update([id] if live is not None else [])\n",
        "test_calls.Owner.test_a_ring_after_the_end_of_a_call_that_no_client_saw_rings_for_nobody",
    ),
    Breakage(
        "a hold that was taken leaves no row",
        "desk.py",
        "        self._keep(live, held, why)\n",
        "",
        "test_holds.Kept.test_each_hold_of_a_call_has_a_row_with_its_times_and_its_samples",
    ),
    Breakage(
        "a result that the disk refused is not written any more",
        "store.py",
        "timeout=RETRY_S if self._late else None",
        "timeout=None",
        "test_dials.Disk.test_a_dial_that_the_disk_does_not_take_is_placed_for_each_request",
    ),
    Breakage(
        "a request reads the disk and not the result that it refused",
        "dials.py",
        "return self._settled.get(dial.id, dial)",
        "return dial",
        "test_dials.Disk.test_a_dial_that_failed_counts_for_nothing_on_a_full_disk",
    ),
    Breakage(
        "a dial that failed on a full disk counts for the limit of a day",
        "dials.py",
        "(at, json.dumps(failed)),",
        "(at, json.dumps([])),",
        "test_dials.Disk.test_a_dial_that_failed_counts_for_nothing_on_a_full_disk",
    ),
    Breakage(
        "a row that the disk refused is dropped",
        "store.py",
        '                        log.error("the disk did not take %s yet: %s", late.what, e)\n'
        "                return e\n",
        '                        log.error("the disk did not take %s yet: %s", late.what, e)\n'
        "                self._late.popleft()\n"
        "                return e\n",
        "test_holds.Kept.test_a_row_that_the_disk_refuses_stops_no_call_and_is_written_later",
    ),
    Breakage(
        "a write goes ahead of one that the disk refused",
        "store.py",
        "                            raise refusal\n",
        "                            pass\n",
        "test_store.Writing.test_a_write_waits_for_the_ones_before_it",
    ),
    Breakage(
        "the writes that the disk refused change their order",
        "store.py",
        "self._late.append(given)",
        "self._late.appendleft(given)",
        "test_store.Writing.test_the_writes_that_the_disk_refused_keep_their_order",
    ),
    Breakage(
        "a write beside a store that closes waits for ever",
        "store.py",
        "            self._closed = True\n",
        "",
        "test_store.Writing.test_a_write_beside_a_store_that_closes_is_refused",
    ),
    Breakage(
        "the event loop waits for a hold to be written",
        "holds.py",
        '        self._store.keep(\n            f"who held call {past.call}",\n',
        "        self._store.do(\n",
        "test_locked.Locked.test_a_store_that_another_locks_stops_no_audio",
    ),
    Breakage(
        "the event loop waits for a dial to be written",
        "desk.py",
        "            await asyncio.to_thread(self._dials.add, dial, at)\n",
        "            self._dials.add(dial, at)\n",
        "test_locked.Locked.test_a_dial_waits_for_a_locked_store_and_nothing_else_does",
    ),
    Breakage(
        "a dial is sent before the disk took it",
        "desk.py",
        "            await asyncio.to_thread(self._dials.add, dial, at)\n",
        "            self._spawn(asyncio.to_thread(self._dials.add, dial, at))\n",
        "test_locked.Locked.test_a_dial_waits_for_a_locked_store_and_nothing_else_does",
    ),
    Breakage(
        "a request that comes again before the dial is written dials again",
        "desk.py",
        "        sending = self._sending_with(client, key)\n        known = sending.dial if sending else self._dials.keyed(client, key)\n        if known",
        "        sending = None\n        known = self._dials.keyed(client, key)\n        if known",
        "test_locked.Locked.test_a_dial_waits_for_a_locked_store_and_nothing_else_does",
    ),
    Breakage(
        "a client gets the dial that another client sends with the same key",
        "desk.py",
        "(sending.dial.client, sending.dial.key) == (client, key)",
        "sending.dial.key == key",
        "test_requests.Dials.test_the_key_of_a_dial_on_its_way_is_no_key_of_another_client",
    ),
    Breakage(
        "a dial that waits for the disk is not found by its key",
        "desk.py",
        "        known = sending.dial if sending else self._dials.keyed(client, key)\n        return",
        "        known = self._dials.keyed(client, key)\n        return",
        "test_locked.Locked.test_a_dial_waits_for_a_locked_store_and_nothing_else_does",
    ),
    Breakage(
        "a dial that waits for the disk is not found by its id",
        "desk.py",
        "(sending.dial.client, sending.dial.id) == (client, id)",
        "sending is None",
        "test_locked.Locked.test_a_dial_waits_for_a_locked_store_and_nothing_else_does",
    ),
    Breakage(
        "a late word of the owner settles a dial a second time",
        "desk.py",
        "if sending.done.done():",
        "if sending.done.cancelled():",
        "test_dials.Placing.test_a_late_word_on_a_dial_that_is_settled_leaves_the_next_one_alone",
    ),
    Breakage(
        "a dial without an answer waits for its call a little longer",
        "desk.py",
        "case Unknown():\n                log.info",
        "case Unknown():\n                await asyncio.sleep(2)\n                log.info",
        "test_dials.Outcomes.test_the_call_of_an_unknown_dial_that_shows_late_is_ended",
    ),
    Breakage(
        "a request for a dial that goes takes the dial from the others",
        "desk.py",
        "await asyncio.shield(sending.done)",
        "await sending.done",
        "test_dials.Placing.test_a_waiter_that_goes_takes_no_dial_from_the_other",
    ),
    Breakage(
        "an answer that nobody waits for any more is lost for the others",
        "desk.py",
        "word = await asyncio.shield(held.word)",
        "word = await held.word",
        "test_requests.Joined.test_a_waiter_that_goes_takes_no_answer_from_the_other",
    ),
    Breakage(
        "a stream forgets the wrong call",
        "desk.py",
        "watcher.shown.discard(forgotten)",
        "watcher.shown.discard(id)",
        "test_revisions.Forgotten.test_a_stream_hears_that_a_call_is_hidden_after_another_was_forgotten",
    ),
    Breakage(
        "a migration drops the dials without a result",
        "store.py",
        "state, call, reason, at FROM former_dials;",
        "state, call, reason, at FROM former_dials WHERE state != 'unknown';",
        "test_store.Migration.test_a_store_of_the_service_before_keeps_its_numbers_and_dials",
    ),
    Breakage(
        "a store from before the recordings gets no table for them",
        "store.py",
        "UPGRADES = {0: TO_1, 1: RECORDINGS, ",
        'UPGRADES = {0: TO_1, 1: "", ',
        "test_store.Migration.test_a_migrated_store_is_as_a_new_one",
    ),
    Breakage(
        "the owner is not asked which samples left",
        "desk.py",
        "ref=_by(client), given=given)",
        "ref=_by(client), given=False)",
        "test_recorded_calls.Sent.test_what_the_client_sent_is_a_file_whose_hashes_the_audit_holds",
    ),
    Breakage(
        "what the phone got just before a take is not recorded",
        "talk.py",
        "            while (frame := await self.audio.read()) is not None:\n",
        "            while (frame := await self.audio.read()) and not self.seat.held.gone:\n",
        "test_recorded_calls.Tail.test_what_the_phone_got_just_before_a_take_is_in_the_file",
    ),
    Breakage(
        "a recording starts after its hold",
        "talk.py",
        "return not self.seat.lost and self.seat.held.gone in HEARS",
        "return not self.seat.lost",
        "test_talk.Reading.test_a_start_that_comes_after_another_end_of_the_hold_is_not_recorded",
    ),
    Breakage(
        "the first sound of a call is not recorded when it meets the end",
        "talk.py",
        "return not self.leaving and self._hears()",
        "return not self.leaving and self.seat.held.gone is None",
        "test_recorded_calls.Short.test_a_call_that_ends_as_its_first_sound_comes_is_recorded_and_heard",
    ),
    Breakage(
        "a recording begins before its client is told the start",
        "talk.py",
        "                            self.frames.put_nowait((frame, arrived))\n"
        "                            await self._told_start()\n",
        "                            self.tape = self.desk.record(\n"
        "                                self.live, self.seat.held, rate\n"
        "                            )\n"
        "                            self.frames.put_nowait((frame, arrived))\n"
        "                            await self._told_start()\n",
        "test_recorded_calls.Untold.test_a_start_that_was_not_told_before_the_owner_was_lost_is_no_recording",
    ),
    Breakage(
        "a recording begins behind the start that its client was told",
        "talk.py",
        "                        self.tape = self.desk.record(self.live, self.seat.held, rate)\n"
        "                        self.starts += 1\n"
        "                        self.taken.set()\n"
        '                        await self._tell(type="start", rate=rate, seconds_left=left)\n',
        '                        await self._tell(type="start", rate=rate, seconds_left=left)\n'
        "                        self.tape = self.desk.record(self.live, self.seat.held, rate)\n"
        "                        self.starts += 1\n"
        "                        self.taken.set()\n",
        "test_recorded_calls.Told.test_a_start_that_was_told_has_its_recording_when_the_owner_is_lost_then",
    ),
    Breakage(
        "the audio waits until the disk took the count",
        "recordings.py",
        "            self._store.keep(\n"
        '                f"what is known of recording {tape.id}", partial(_tell, tape=tape)\n'
        "            )\n",
        "            self._store.do(partial(_tell, tape=tape))\n",
        "test_recordings.Restart.test_audio_is_written_when_the_count_is_refused_right_behind_the_row",
    ),
    Breakage(
        "a recording whose row the disk refuses is given up",
        "recordings.py",
        "                time.sleep(AGAIN_S)\n",
        "                self._fail(self._refused)\n",
        "test_recordings.Restart.test_audio_waits_for_a_row_that_the_database_refuses",
    ),
    Breakage(
        "a commit that fails keeps the lock of its file",
        "recordings.py",
        "            for file in held:\n                os.close(file)\n",
        "",
        "test_recordings.Restart.test_a_commit_that_fails_once_does_not_stop_the_next_recording",
    ),
    Breakage(
        "every write waits for an encoder from before",
        "recordings.py",
        "fcntl.flock(held[0], fcntl.LOCK_EX | fcntl.LOCK_NB)",
        "fcntl.flock(held[0], fcntl.LOCK_EX)",
        "test_recordings.Restart.test_a_file_that_an_encoder_from_before_still_writes_is_left_to_it",
    ),
    Breakage(
        "an encoder that outlives the service holds no lock",
        "recordings.py",
        "pass_fds=(held,)",
        "pass_fds=()",
        "test_recordings.Restart.test_a_start_leaves_the_file_of_an_encoder_that_still_writes",
    ),
    Breakage(
        "a recovery settles a recording that still ends",
        "recordings.py",
        "if tape is not None and not tape.ended:",
        "if tape is not None and tape.end is None:",
        "test_recordings.Restart.test_a_recovery_leaves_the_row_of_a_recording_that_still_ends",
    ),
    Breakage(
        "the retention deletes hashes that the owner did not take",
        "recordings.py",
        "DELETE FROM recordings WHERE id = ? AND (sha IS NULL OR noted IS NOT NULL)",
        "DELETE FROM recordings WHERE id = ?",
        "test_recorded_calls.Kept.test_the_sweep_keeps_the_hashes_that_the_owner_did_not_take_yet",
    ),
    Breakage(
        "a service that stops leaves its recording open",
        "cli.py",
        "                        await desk.rest()\n",
        "                        pass\n",
        "test_cli.Process.test_a_service_that_is_stopped_closes_its_recording_first",
    ),
    Breakage(
        "a dial from before its prefix was kept is read with none",
        "store.py",
        "UPDATE dials SET prefix = '0' WHERE country IS NOT NULL;\n",
        "",
        "test_store.Migration.test_a_store_from_before_the_recordings_keeps_what_it_has",
    ),
]


def limited() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))


def runs(source: Path, *tests: str) -> subprocess.CompletedProcess[str]:
    here = Path(__file__).parent
    path = os.pathsep.join(map(str, (source, ROOT / "tests", here, *PATHS)))
    return subprocess.run(
        [sys.executable, "-m", "unittest", *tests],
        check=False,
        cwd=here,
        env=os.environ | {"PYTHONPATH": path, "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=TIME_S * len(tests),
        preexec_fn=limited,
    )


def survives(breakage: Breakage) -> str | None:
    text = (ROOT / SERVICE / breakage.file).read_text()
    if (found := text.count(breakage.old)) != 1:
        return f"{breakage.file} has its text {found} times"
    with tempfile.TemporaryDirectory() as made:
        shutil.copytree(ROOT / "src", made, dirs_exist_ok=True)
        broken = Path(made) / SERVICE.relative_to("src") / breakage.file
        broken.chmod(0o644)
        broken.write_text(text.replace(breakage.old, breakage.new))
        try:
            told = runs(Path(made), breakage.test)
        except subprocess.TimeoutExpired:
            return f"{breakage.test} ran out of time, and says nothing"
    if told.returncode == 0:
        return f"{breakage.test} passes"
    if "Ran 1 test" not in told.stderr or "_FailedTest" in told.stderr:
        return f"{breakage.test} did not run:\n{told.stderr[-2000:]}"
    return None


def main() -> int:
    tests = sorted({breakage.test for breakage in BREAKAGES})
    whole = runs(ROOT / "src", *tests)
    if whole.returncode:
        print(whole.stderr)
        print("a named test fails for the service as it is")
        return 1
    workers = int(os.environ.get("NIX_BUILD_CORES") or 0) or os.cpu_count() or 1
    with ThreadPoolExecutor(min(workers, 8)) as pool:
        results = list(pool.map(survives, BREAKAGES))
    for breakage, why in zip(BREAKAGES, results, strict=True):
        if why is not None:
            print(f"not noticed: {breakage.what}: {why}")
    left = sum(why is not None for why in results)
    print(f"{len(BREAKAGES) - left} of {len(BREAKAGES)} breakages fail their test")
    return 1 if left else 0


if __name__ == "__main__":
    raise SystemExit(main())
