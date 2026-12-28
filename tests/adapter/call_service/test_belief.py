import unittest
from dataclasses import replace
from typing import Any

from belief import (
    Ask,
    Belief,
    Book,
    Breach,
    Change,
    Hold,
    Ledger,
    Look,
    Named,
    Sight,
    verdict,
    view,
)

from contract import CONTRACT

NUMBER = "+15550100123"
RINGS = Look("c7", 3, NUMBER, "ringing", True)
HOLD = Hold(1, Named("first", "a key"), "answer")
HELD = replace(RINGS, hold=HOLD, waits=True)
TALKS = replace(HELD, state="active", waits=False)
ENDED = replace(TALKS, state="ended", whys=frozenset({"client", "unattended"}))
SHOWN = view(RINGS, "first", 1, None, None)


def event(look: Look, rev: int, client: str = "first", **other: Any) -> Sight:
    call = view(look, client, rev, "a value", min(look.whys, default=None)) | other
    return Sight("an event", client, look.id, "event", look.run, rev, call)


class Views(unittest.TestCase):
    def test_a_view_has_every_field_of_the_contract(self):
        self.assertEqual(SHOWN.keys(), CONTRACT["shapes"]["call"].keys())

    def test_the_holder_alone_sees_the_hold_and_its_key(self):
        mine = view(TALKS, "first", 4, "a value", None)
        other = view(TALKS, "second", 4, "a value", None)
        names = ("held_by", "hold", "hold_key")
        self.assertEqual([mine[name] for name in names], ["you", "a value", "a key"])
        self.assertEqual([other[name] for name in names], ["another", None, None])

    def test_a_call_that_is_over_names_its_last_holder_and_shows_no_hold(self):
        mine = view(ENDED, "first", 5, "a value", "client")
        self.assertEqual((mine["held_by"], mine["hold"]), ("you", None))
        self.assertEqual(mine["hold_key"], "a key")

    def test_a_denied_call_shows_its_number_to_the_holder_alone(self):
        denied = replace(TALKS, allowed=False)
        self.assertEqual(view(denied, "first", 4, None, None)["number"], NUMBER)
        self.assertIsNone(view(denied, "second", 4, None, None)["number"])

    def test_a_denied_call_that_nobody_holds_is_withdrawn(self):
        gone = view(replace(RINGS, allowed=False), "first", 2, None, None)
        named = {name for name, value in gone.items() if value is not None}
        self.assertEqual(named, {"id", "run", "rev", "state"})
        self.assertEqual(gone["state"], "withdrawn")


class Verdicts(unittest.TestCase):
    def told(self, look: Look | None, ask: Ask, ending: bool = False) -> str:
        used = {HOLD.by, Named("first", "used")}
        return verdict(ask, 3, look, used, ending, {"second"})

    def test_the_first_row_that_fits_gives_the_answer(self):
        for told, look, ask in [
            ("another_run", None, Ask("answer", "first", 2, key="new")),
            ("not_found", None, Ask("end", "first", 3, key="new")),
            ("over", ENDED, Ask("end", "second", 3)),
            ("over", ENDED, Ask("decline", "second", 3)),
            ("ended", ENDED, Ask("answer", "first", 3, key="a key")),
            ("same", HELD, Ask("answer", "first", 3, key="a key")),
            ("not_held", RINGS, Ask("answer", "first", 3, key="used")),
            ("not_held", HELD, Ask("end", "second", 3, key="a key")),
            ("not_ringing", TALKS, Ask("decline", "second", 3)),
            ("held_by_another", HELD, Ask("answer", "first", 3, key="new")),
            ("not_held", HELD, Ask("open", "second", 3, hold=HOLD)),
            ("not_held", RINGS, Ask("take", "second", 3, key="new")),
            ("held_by_another", HELD, Ask("take", "third", 3, key="new")),
            ("not_active", HELD, Ask("take", "second", 3, key="new")),
            ("acts", TALKS, Ask("take", "first", 3, key="new")),
            ("acts", TALKS, Ask("end", "first", 3, hold=HOLD)),
            ("acts", RINGS, Ask("answer", "first", 3, key="new")),
        ]:
            with self.subTest(ask=ask, look=look):
                self.assertEqual(self.told(look, ask), told)

    def test_a_call_that_is_being_ended_goes_to_nobody(self):
        for look, ask in [
            (RINGS, Ask("answer", "first", 3, key="new")),
            (TALKS, Ask("take", "second", 3, key="new")),
            (HELD, Ask("take", "third", 3, key="new")),
        ]:
            with self.subTest(ask=ask):
                self.assertEqual(self.told(look, ask, ending=True), "ending")


ON = {"phase": "Active", "asked": "nothing", "ending": "no"}
ENDS = ON | {"phase": "Ended"}


class Causes(unittest.TestCase):
    def ended_for(self, *steps: tuple[str, dict[str, str]]) -> set[str]:
        belief, before = Belief("c7", NUMBER, Ledger(3)), ON
        for did, after in steps:
            belief.follow(before, after, did, None)
            before = after
        return set(belief.ended_for)

    def test_a_request_that_the_phone_refused_ended_no_call(self):
        asked = ON | {"asked": "a decline"}
        self.assertEqual(
            self.ended_for(
                ("DeclineByRequest", asked),
                ("RequestHasNoEffect", ON),
                ("EndWorks", ENDS),
            ),
            {"other"},
        )

    def test_an_end_that_the_phone_has_is_the_cause_after_its_hold(self):
        asks = ON | {"ending": "asking"}
        self.assertEqual(
            self.ended_for(
                ("NobodyCame", asks),
                ("EndStands", asks),
                ("PhoneTookNothing", asks | {"phase": "Ringing"}),
                ("EndWorks", ENDS),
            ),
            {"unattended"},
        )

    def test_a_dialed_call_that_shows_under_another_id_ended_for_no_known_reason(self):
        self.assertEqual(self.ended_for(("AnotherIdComesFirst", ENDS)), {"other"})


class Endings(unittest.TestCase):
    def is_ending(self, look: Look, *standing: str, **world: str) -> bool:
        belief = Belief("c7", NUMBER, Ledger(3), standing=set(standing))
        return belief.is_ending(ON | world, look)

    def test_an_end_belongs_to_the_call(self):
        self.assertFalse(self.is_ending(RINGS))
        self.assertTrue(self.is_ending(RINGS, asked="a decline"))
        self.assertTrue(self.is_ending(TALKS, asked="an end"))
        self.assertTrue(self.is_ending(TALKS, ending="asking"))
        self.assertTrue(self.is_ending(RINGS, "client"))

    def test_a_connected_call_that_nobody_holds_is_being_ended(self):
        self.assertFalse(self.is_ending(TALKS))
        self.assertTrue(self.is_ending(replace(TALKS, hold=None)))


class Judging(unittest.TestCase):
    def setUp(self) -> None:
        self.ledger = Ledger(3)
        self.ledger.judge([Change(RINGS)], [event(RINGS, 1)], idle=False)

    def judge(self, changes: list[Look], *sights: Sight, idle: bool = True) -> None:
        self.ledger.judge([Change(look) for look in changes], sights, idle)

    def test_every_change_has_its_own_revision(self):
        self.judge([HELD, TALKS], event(HELD, 2), event(TALKS, 3))
        self.assertEqual((self.ledger.rev, self.ledger.look), (3, TALKS))

    def test_a_change_that_no_revision_has_is_missed(self):
        with self.assertRaisesRegex(Breach, "no revision has the change"):
            self.judge([HELD])

    def test_a_wrong_state_that_is_set_right_at_once_is_seen(self):
        freed = replace(TALKS, state="ended", hold=None, whys=ENDED.whys)
        self.judge([TALKS], event(TALKS, 2))
        with self.assertRaisesRegex(Breach, "held_by is None, not 'you'"):
            self.judge([ENDED], event(freed, 3), event(ENDED, 4))

    def test_a_revision_that_comes_back_with_other_words_is_seen(self):
        with self.assertRaisesRegex(Breach, "state is 'active', not 'ringing'"):
            self.judge([], event(RINGS, 1, state="active"))

    def test_an_old_revision_that_nothing_had_is_seen(self):
        self.judge([HELD], event(HELD, 4))
        with self.assertRaisesRegex(Breach, "nothing was at 3"):
            self.judge([], event(HELD, 3))

    def test_a_revision_may_change_nothing_that_a_client_sees(self):
        self.judge([], event(RINGS, 2))
        with self.assertRaisesRegex(Breach, "nothing changed the call"):
            self.judge([], event(RINGS, 3), idle=False)

    def test_a_field_that_the_replay_does_not_know_is_no_breach(self):
        self.judge([HELD], event(HELD, 2, version=1))

    def test_two_clients_are_told_one_reason(self):
        self.judge([TALKS], event(TALKS, 2))
        with self.assertRaisesRegex(Breach, "why is 'unattended', not 'client'"):
            self.judge(
                [ENDED],
                event(ENDED, 3, why="client"),
                event(ENDED, 3, "second", why="unattended"),
            )

    def test_a_later_hold_has_a_value_of_its_own(self):
        later = replace(TALKS, hold=Hold(2, Named("first", "a later key"), "take"))
        self.judge([TALKS], event(TALKS, 2))
        with self.assertRaisesRegex(Breach, "hold is 'a value', not 'a new hold'"):
            self.judge([later], event(later, 3))

    def test_a_list_lacks_a_call_only_when_it_is_not_on(self):
        with self.assertRaisesRegex(Breach, "it lacks a call that is on"):
            self.judge([], Sight("a list", "first", "c7", "unlisted", 3, 1))


class TwoCalls(unittest.TestCase):
    def setUp(self) -> None:
        self.book = Book(3, {"c7": Ledger(3), "c8": Ledger(3)})
        self.beside = replace(RINGS, id="c8")
        self.judge(
            {"c7": [RINGS], "c8": [self.beside]},
            event(RINGS, 1),
            event(self.beside, 2),
        )

    def judge(self, changes: dict[str, list[Look]], *sights: Sight) -> list[int]:
        changed = {id: [Change(one) for one in on] for id, on in changes.items()}
        return self.book.judge(changed, sights, idle=True)

    def lacks(self, id: str, rev: int) -> Sight:
        return Sight("a list", "first", id, "unlisted", 3, rev)

    def test_the_calls_count_their_changes_together(self):
        fresh = self.judge({"c7": [HELD]}, event(HELD, 3))
        self.assertEqual((fresh, self.book.rev), ([3], 3))

    def test_a_revision_that_two_calls_have_is_seen(self):
        with self.assertRaisesRegex(Breach, "two calls have one revision"):
            self.judge(
                {"c7": [HELD], "c8": [replace(self.beside, state="active")]},
                event(HELD, 3),
                event(replace(self.beside, state="active"), 3),
            )

    def test_a_list_that_lacks_one_of_two_calls_is_seen(self):
        with self.assertRaisesRegex(Breach, "it lacks a call that is on"):
            self.judge({}, self.lacks("c7", 2))

    def test_a_list_may_lack_a_call_that_was_hidden_before_another_changed(self):
        hidden = replace(RINGS, allowed=False)
        active = replace(self.beside, state="active")
        self.judge(
            {"c7": [hidden], "c8": [active]},
            event(hidden, 3),
            event(active, 4),
            self.lacks("c7", 4),
        )

    def test_a_sight_of_another_run_is_seen(self):
        with self.assertRaisesRegex(Breach, "of run 2"):
            self.judge({}, event(replace(RINGS, run=2), 1))

    def test_a_call_that_nobody_knows_is_seen(self):
        with self.assertRaisesRegex(Breach, "unknown call c9"):
            self.judge({}, event(replace(RINGS, id="c9"), 3))


if __name__ == "__main__":
    unittest.main()
