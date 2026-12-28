import unittest
from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from contract import CONTRACT
from puppetroid.adapter.call_service.call import (
    Answer,
    Call,
    Client,
    Decline,
    End,
    GiveUp,
    Go,
    Hold,
    Moment,
    Name,
    Open,
    Request,
    Take,
    judged,
    view,
)

NUMBER = "+15550100123"
MINE = Hold("value-of-mine", Name("first", "key-of-mine"), "answer")
OTHERS = Hold("value-of-others", Name("second", "key-of-others"), "answer")
FIRST, TAKER = Client("first"), Client("first", take=True)
RINGS = Call("c7", 2, 5, NUMBER, "ringing", served=True, listed=True)
TALKS = replace(RINGS, state="active")
ENDED = replace(RINGS, state="ended", why="remote")
HIDDEN = replace(RINGS, served=False)
USED = Name("first", "used-key")

ANSWER, TAKE = Answer(2, "new-key"), Take(2, "new-key")
AGAIN, RETAKE = Answer(2, MINE.name.key), Take(2, MINE.name.key)
GIVE_UP, END, OPEN = (
    GiveUp(2, MINE.name.key),
    End(2, MINE.value),
    Open(2, MINE.value),
)
DECLINE = Decline(2)
EVERY = (ANSWER, TAKE, GIVE_UP, END, OPEN, DECLINE)


def now(call: Call | None, **more: Any) -> Moment:
    return Moment(2, call, {USED, MINE.name, OTHERS.name}, **more)


ROWS: dict[int, list[tuple[Moment, Client, Request, object]]] = {
    6: [
        (now(call), FIRST, replace(asked, run=run), "another_run")
        for asked in EVERY
        for run in (1, 3)
        for call in (None, HIDDEN, ENDED, RINGS)
    ],
    7: [
        (now(call), TAKER, asked, "not_found")
        for asked in EVERY
        for call in (None, HIDDEN, replace(HIDDEN, state="ended"))
    ],
    8: [(now(ENDED), FIRST, asked, Go.OVER) for asked in (GIVE_UP, END, DECLINE)],
    9: [
        (now(replace(ENDED, hold=hold)), TAKER, asked, "ended")
        for asked in (ANSWER, AGAIN, TAKE, RETAKE, OPEN)
        for hold in (None, MINE, OTHERS)
    ],
    10: [
        (now(replace(call, hold=MINE), answering=waits), FIRST, AGAIN, Go.SAME)
        for call in (RINGS, TALKS)
        for waits in (True, False)
    ],
    11: [
        (now(replace(call, hold=MINE), answering=waits), FIRST, RETAKE, Go.SAME)
        for call in (RINGS, TALKS)
        for waits in (True, False)
    ],
    12: [
        (now(replace(call, hold=hold)), TAKER, kind(2, USED.key), "not_held")
        for kind in (Answer, Take)
        for call in (RINGS, TALKS)
        for hold in (None, MINE, OTHERS)
    ],
    13: [
        (now(replace(call, hold=hold), ending=True), client, asked, "ending")
        for asked in (ANSWER, TAKE)
        for client in (FIRST, TAKER)
        for call in (RINGS, TALKS)
        for hold in (None, MINE, OTHERS)
    ],
    14: [
        (now(replace(call, hold=hold)), FIRST, GiveUp(2, key), "not_held")
        for key in ("new-key", USED.key, OTHERS.name.key)
        for call in (RINGS, TALKS)
        for hold in (None, MINE, OTHERS)
    ],
    15: [
        (now(replace(RINGS, state=state, hold=hold)), FIRST, asked, "not_ringing")
        for asked in (ANSWER, DECLINE)
        for state in ("dialing", "active")
        for hold in (None, MINE, OTHERS)
    ],
    16: [
        (now(replace(RINGS, hold=hold)), FIRST, asked, "held_by_another")
        for asked in (ANSWER, DECLINE)
        for hold in (MINE, OTHERS)
    ],
    17: [
        (now(replace(call, hold=hold)), TAKER, kind(2, value), "not_held")
        for kind in (End, Open)
        for call in (RINGS, TALKS)
        for hold, value in (
            (None, MINE.value),
            (MINE, "another-value"),
            (MINE, "é"),
            (OTHERS, OTHERS.value),
        )
    ],
    18: [(now(call), TAKER, TAKE, "not_held") for call in (RINGS, TALKS)],
    19: [
        (now(replace(call, hold=OTHERS)), FIRST, TAKE, "held_by_another")
        for call in (RINGS, TALKS)
    ],
    20: [
        (now(replace(RINGS, hold=hold)), TAKER, TAKE, "not_active")
        for hold in (MINE, OTHERS)
    ]
    + [
        (now(replace(RINGS, state="dialing", hold=OTHERS)), TAKER, TAKE, "not_active"),
        (now(replace(TALKS, hold=OTHERS), answering=True), TAKER, TAKE, "not_active"),
    ],
}
ACTS: list[tuple[Moment, Client, Request]] = [
    (now(RINGS), FIRST, ANSWER),
    (now(RINGS), FIRST, DECLINE),
    (now(RINGS, ending=True), FIRST, DECLINE),
    (now(replace(TALKS, hold=MINE)), FIRST, TAKE),
    (now(replace(TALKS, hold=OTHERS)), TAKER, TAKE),
    *(
        (now(replace(call, hold=MINE), answering=waits, ending=ends), FIRST, asked)
        for call in (RINGS, TALKS, replace(RINGS, state="dialing"))
        for asked in (GIVE_UP, END, OPEN)
        for waits in (True, False)
        for ends in (True, False)
    ),
]


class Checks(unittest.TestCase):
    def test_each_row_for_a_call_gives_its_answer(self):
        for row, cases in ROWS.items():
            for moment, client, request, verdict in cases:
                with self.subTest(row=row, moment=moment, request=request):
                    self.assertEqual(judged(moment, client, request), verdict)

    def test_the_rows_are_the_ones_of_the_contract(self):
        rows = CONTRACT["checks"]["order"]
        of_calls = [
            at
            for at, row in enumerate(rows, 1)
            if at > 5 and "dials" not in row["requests"] and at != len(rows)
        ]
        self.assertEqual(list(ROWS), of_calls)

    def test_a_request_that_no_row_refuses_acts(self):
        for moment, client, request in ACTS:
            with self.subTest(moment=moment, request=request):
                self.assertIs(judged(moment, client, request), Go.ACT)


class Views(unittest.TestCase):
    def shown(self, call: Call, client: str = "first") -> dict[str, Any]:
        seen = view(call, client)
        return {name: getattr(seen, name) for name in seen.__slots__}

    def test_the_holder_alone_gets_the_hold_and_its_key(self):
        held = replace(TALKS, hold=MINE)
        mine, others = self.shown(held), self.shown(held, "second")
        self.assertEqual(
            (mine["held_by"], mine["hold"], mine["hold_key"]),
            ("you", MINE.value, MINE.name.key),
        )
        self.assertEqual(
            (others["held_by"], others["hold"], others["hold_key"]),
            ("another", None, None),
        )

    def test_a_call_that_is_over_shows_its_last_holder_and_no_hold(self):
        over = replace(ENDED, hold=MINE)
        mine, others = self.shown(over), self.shown(over, "second")
        self.assertEqual(
            (mine["held_by"], mine["hold"], mine["hold_key"], mine["why"]),
            ("you", None, MINE.name.key, "remote"),
        )
        self.assertEqual((others["held_by"], others["hold_key"]), ("another", None))

    def test_a_number_that_is_not_served_goes_to_the_holder_alone(self):
        for state in ("active", "ended"):
            hidden = replace(HIDDEN, state=state, hold=MINE, listed=False)
            self.assertEqual(self.shown(hidden)["number"], NUMBER)
            self.assertEqual(self.shown(hidden, "second")["number"], None)
            self.assertEqual(self.shown(hidden, "second")["caller"], "stranger")

    def test_the_key_of_a_dial_goes_to_the_client_that_sent_it(self):
        dialed = replace(TALKS, dial=Name("second", "dial-key"), hold=MINE)
        self.assertEqual(self.shown(dialed)["dial_key"], None)
        self.assertEqual(self.shown(dialed, "second")["dial_key"], "dial-key")
        over = replace(dialed, state="ended", why="remote")
        self.assertEqual(self.shown(over, "second")["dial_key"], "dial-key")

    def test_a_withdrawn_call_says_nothing_but_its_name_and_its_pair(self):
        for call in (HIDDEN, replace(HIDDEN, state="ended", why="remote")):
            hidden = replace(call, dial=Name("first", "dial-key"))
            told = {name: value for name, value in self.shown(hidden).items() if value}
            self.assertEqual(
                told, {"id": "c7", "run": 2, "rev": 5, "state": "withdrawn"}
            )


class Secrets(unittest.TestCase):
    def said(self) -> Iterator[object]:
        held = replace(TALKS, hold=MINE, dial=Name("first", "dial-key"))
        yield from (held, view(held, "first"), now(held), *EVERY, AGAIN, RETAKE)

    def test_no_value_and_no_key_and_no_number_is_in_what_a_log_would_print(self):
        for one in self.said():
            for secret in (MINE.value, MINE.name.key, "new-key", "dial-key", NUMBER):
                self.assertNotIn(secret, repr(one))


if __name__ == "__main__":
    unittest.main()
