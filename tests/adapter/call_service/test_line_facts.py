import itertools
import random
import unittest
from dataclasses import replace
from functools import reduce

from puppetroid.call_client.facts import (
    Fact,
    Known,
    Listed,
    Missing,
    Seen,
    Started,
    Unreadable,
    learned,
    listed,
    seen,
)


def shows(id: str, rev: int, state: str = "ringing", run: int = 1, **more) -> Seen:
    return Seen(id=id, run=run, rev=rev, state=state, **more)


def knows(*facts: Fact) -> Known:
    return reduce(learned, facts, Known())


def told(known: Known) -> dict[str, tuple[int, str]]:
    return {id: (call.rev, call.state) for id, call in known.calls.items() if call.on}


class Order(unittest.TestCase):
    def test_a_fact_with_a_smaller_pair_changes_nothing(self):
        known = knows(shows("c7", 5, "active"))
        self.assertIs(learned(known, shows("c7", 4, "ringing")), known)
        self.assertIs(learned(known, shows("c7", 5, "active")), known)
        self.assertIs(learned(known, shows("c7", 9, run=0)), known)

    def test_a_larger_run_replaces_everything(self):
        before = knows(shows("c7", 5), Listed(1, 6, (shows("c7", 5),)))
        self.assertEqual(learned(before, Started(2)), Known(2))
        after = learned(before, shows("c8", 1, run=2))
        self.assertEqual(told(after), {"c8": (1, "ringing")})
        self.assertIs(learned(after, Listed(1, 90, (shows("c7", 5),))), after)

    def test_a_list_ends_each_call_that_it_lacks_also_one_never_seen(self):
        known = knows(shows("c7", 5, "active"), Listed(1, 8, ()))
        self.assertEqual(told(known), {})
        self.assertEqual(told(learned(known, shows("c7", 7, "active"))), {})
        self.assertEqual(told(learned(known, shows("c8", 8))), {})
        self.assertEqual(told(learned(known, shows("c8", 9))), {"c8": (9, "ringing")})

    def test_a_list_leaves_what_is_newer_than_the_list(self):
        known = knows(shows("c7", 9), Listed(1, 8, (shows("c6", 3, "active"),)))
        self.assertEqual(told(known), {"c7": (9, "ringing"), "c6": (3, "active")})

    def test_an_older_list_says_nothing(self):
        known = knows(Listed(1, 8, ()))
        self.assertIs(learned(known, Listed(1, 7, (shows("c7", 5),))), known)

    def test_a_call_that_was_not_found_is_gone_and_no_other(self):
        known = knows(shows("c7", 5), shows("c8", 6), Missing(1, 7, "c7"))
        self.assertEqual(told(known), {"c8": (6, "ringing")})
        self.assertEqual(told(learned(known, shows("c7", 7))), {"c8": (6, "ringing")})
        again = learned(known, shows("c7", 8))
        self.assertEqual((again.on("c7"), again.missing), (shows("c7", 8, since=8), {}))

    def test_a_late_end_brings_no_call_back_that_was_not_found(self):
        known = knows(Missing(1, 7, "c7"), shows("c7", 5, "ended"), shows("c7", 6))
        self.assertEqual(told(known), {})

    def test_a_late_not_found_is_older_than_the_call(self):
        known = knows(shows("c7", 5), Missing(1, 4, "c7"))
        self.assertEqual(told(known), {"c7": (5, "ringing")})

    def test_an_older_list_brings_no_call_back_that_was_not_found(self):
        known = knows(Missing(1, 7, "c7"), Listed(1, 6, (shows("c7", 5),)))
        self.assertEqual(told(known), {})

    def test_an_end_stays_known_under_a_later_list(self):
        end, later = shows("c7", 5, "ended", why="remote"), Listed(1, 8, ())
        for known in (knows(end, later), knows(later, end)):
            self.assertEqual(known.calls["c7"].why, "remote")

    def test_a_list_leaves_only_the_newest_ends(self):
        ends = [shows(f"c{rev}", rev, "ended", why="remote") for rev in range(1, 151)]
        known = knows(*ends, Listed(1, 160, ()))
        self.assertEqual({call.rev for call in known.calls.values()}, {*range(51, 151)})

    def test_a_call_that_rings_again_is_another_ring(self):
        first = knows(shows("c7", 5), shows("c7", 6, held_by="another"))
        again = knows(shows("c7", 5), shows("c7", 7, "ended"), shows("c7", 9))
        self.assertEqual(first.calls["c7"].since, 5)
        self.assertEqual(again.calls["c7"].since, 9)

    def test_the_order_of_the_facts_does_not_matter(self):
        for seed in range(300):
            draw = random.Random(seed)
            facts, now = self.history(draw)
            for _ in range(5):
                told_twice = facts + draw.sample(facts, len(facts) // 2)
                draw.shuffle(told_twice)
                with self.subTest(seed):
                    self.assertEqual(told(knows(*told_twice)), now)

    def history(
        self, draw: random.Random
    ) -> tuple[list[Fact], dict[str, tuple[int, str]]]:
        rev, on, facts = 0, dict[str, Seen](), list[Fact]()
        for run, _ in itertools.product((1, 2), range(12)):
            if facts and run == 2 and rev and not any(f.run == 2 for f in facts):
                rev, on = 0, {}
            rev += 1
            id = draw.choice(("c1", "c2", "c3"))
            states = ("ringing", "active", "ended", "withdrawn")
            call = shows(id, rev, draw.choice(states), run)
            on[id] = call
            if draw.random() < 0.7:
                facts.append(call)
            if draw.random() < 0.3:
                facts.append(Missing(run, rev, "c4"))
            if draw.random() < 0.3:
                calls = tuple(call for call in on.values() if call.on)
                facts.append(Listed(run, rev, calls))
        calls = tuple(call for call in on.values() if call.on)
        facts.append(Listed(2, rev, calls))
        return facts, {call.id: (call.rev, call.state) for call in calls}


CALL = {
    "id": "c7",
    "run": 1,
    "rev": 5,
    "number": "+821000000001",
    "caller": "listed",
    "state": "ringing",
    "held_by": None,
    "hold": None,
    "hold_key": None,
    "dial_key": None,
    "why": None,
}


class Read(unittest.TestCase):
    def test_a_value_that_is_new_is_taken_for_the_one_that_the_contract_names(self):
        new = {"held_by": "robot", "why": "storm", "caller": "friend", "colour": "red"}
        call = seen(CALL | new)
        self.assertEqual(
            (call.held_by, call.why, call.caller), ("another", "other", "stranger")
        )

    def test_a_state_that_is_new_is_on_and_does_not_ring(self):
        call = seen(CALL | {"state": "parked"})
        self.assertEqual((call.on, call.free), (True, False))

    def test_what_is_no_call_is_not_read(self):
        for bad in ("busy", None, [], CALL | {"rev": "5"}, {"id": "c7"}):
            with self.subTest(bad), self.assertRaises(Unreadable):
                seen(bad)
        with self.assertRaises(Unreadable):
            listed({"run": 1, "rev": 2, "calls": ["c7"]})

    def test_what_names_a_hold_or_a_person_stays_out_of_the_text_of_a_call(self):
        secret = {"hold": "h1", "hold_key": "k1", "dial_key": "k2"}
        text = repr(replace(seen(CALL | secret), held_by="you"))
        for word in ("h1", "k1", "k2", "+821000000001"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
