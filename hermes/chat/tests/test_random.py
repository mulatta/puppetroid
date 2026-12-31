import json
import os
import random
import signal
import time
import unittest
from unittest.mock import patch

from support import ALLOWED, DENIED, JPEG
from test_groups import KIM, SECOND_KIM, STRANGER, Room, words

from puppetroid.adapter.chat.store import Store

# Such as PUPPETROID_FAULTS=kill for a longer run by hand.
SEED = int(os.environ.get("PUPPETROID_SEED", "1"))
STEPS = int(os.environ.get("PUPPETROID_STEPS", "14"))
FAULTS = os.environ.get("PUPPETROID_FAULTS", "").split()
GROUPS = {"A": ALLOWED, "B": DENIED}
OFTEN = {"say": 8, "call": 5, "picture": 1, "stranger": 1, "burst": 3, "arrive": 1}
OFTEN |= {"rest": 3, "reset": 1, "stop": 1, "fail": 1, "late": 1, "hold": 2}


class Schedule(Room):
    """After any schedule of two groups the last request of a session holds each message once."""

    limit = 500
    admins = (KIM, SECOND_KIM)

    def setUp(self):
        self.random = random.Random(f"{SEED} {type(self).__name__}")
        super().setUp()
        self.allow(DENIED)
        self.tokens = {group: [] for group in GROUPS}
        self.steps = []
        self.failing = 0
        self.is_dead = False
        self.model.answer = self.answer
        find = Store.find

        def find_or_fail(store, scope, query):
            if query.chat is not None:
                time.sleep(self.random.choice([0, 0, 0, 0.05, 0.4]))
                if self.is_dead:
                    raise OSError
            return find(store, scope, query)

        self.enterContext(patch.object(Store, "find", find_or_fail))

    def answer(self, model, asked):
        time.sleep(self.random.choice([0, 0, 0.3, 1.5]))
        if self.failing:
            self.failing -= 1
            time.sleep(0.6)
            return None
        return f"answer {len(self.turns())}"

    def put(self, group, sender_key, is_call, **fields):
        token = f"tok-{group}-{sum(map(len, self.tokens.values())):05}"
        self.tokens[group].append(token)
        text = f"@bot {token}" if is_call else token
        self.say(text, sender_key, chat_id=GROUPS[group], **fields)
        return token

    def step(self, name):
        group = self.random.choice("AAB")
        known = self.random.choice([KIM, SECOND_KIM])
        self.steps.append((name, group, sum(map(len, self.tokens.values()))))
        match name:
            case "say":
                self.put(group, self.random.choice([known, STRANGER]), False)
            case "call":
                self.put(group, known, True)
            case "picture":
                self.put(group, known, True, file=self.kept(JPEG))
            case "stranger":
                self.put(group, STRANGER, True)
            case "burst":
                for _ in range(self.random.randint(2, 5)):
                    sender_key = self.random.choice([KIM, SECOND_KIM])
                    self.put(group, sender_key, self.random.random() < 0.6)
                    time.sleep(self.random.choice([0, 0.05, 0.4]))
            case "late":
                is_call = self.random.random() < 0.5
                self.put(group, known, is_call, age_ms=3_600_000)
            case "reset" | "stop":
                self.say(f"/{name}", chat_id=GROUPS[group])
            case "fail":
                self.failing += 1
            case "hold":
                self.settle()
                time.sleep(2)
                self.failing = 1
                for _ in range(2):
                    self.put(group, known, True)
                    time.sleep(self.random.choice([0.1, 0.4]))
                self.settle()
                time.sleep(6)
                self.put(group, known, True)
            case "arrive":
                self.arrive()
            case "rest":
                self.settle()
                time.sleep(1)
            case "dead":
                self.is_dead = not self.is_dead
            case "kill" | "restart":
                if self.random.random() < 0.7:
                    self.put(group, known, True)
                    time.sleep(self.random.uniform(0, 1.2))
                how = signal.SIGKILL if name == "kill" else signal.SIGTERM
                self.gateway.process.send_signal(how)
                self.gateway.process.wait(120)
                if self.random.random() < 0.5:
                    self.put(group, known, self.random.random() < 0.5)
                self.gateway.start()
                if self.random.random() < 0.7:
                    self.settle()
                    self.resume()

    def resume(self):
        # Hermes 1.0 pauses a session whose turn was killed until a person says so.
        for group, sender_key in self.sessions():
            self.say("/discard", sender_key, chat_id=GROUPS[group])

    def sessions(self):
        people = (KIM,) if self.shared else (KIM, SECOND_KIM)
        return [(group, sender_key) for group in GROUPS for sender_key in people]

    def ask(self, group, sender_key):
        token = self.put(group, sender_key, True)
        self.until(lambda: any(token in words(turn[-1]) for turn in self.turns()))
        self.settle()
        return next(turn for turn in reversed(self.turns()) if token in words(turn[-1]))

    def count(self, group, sender_key):
        self.ask(group, sender_key)
        turn = self.ask(group, sender_key)
        read = "\n".join(words(message) for message in turn)
        other = "B" if group == "A" else "A"
        return (
            {
                token: count
                for token in self.tokens[group]
                if (count := read.count(token)) != 1
            },
            [token for token in self.tokens[other] if token in read],
        )

    def test_each_message_reaches_each_session_once(self):
        self.addCleanup(self.show)
        self.wrong = None
        self.call("warm")
        often = OFTEN | dict.fromkeys(FAULTS, 3)
        for name in self.random.choices([*often], [*often.values()], k=STEPS):
            self.step(name)
            time.sleep(self.random.choice([0, 0, 0.1, 0.5]))
        self.failing, self.is_dead = 0, False
        self.rest()
        if "kill" in FAULTS:
            self.resume()
            self.rest()
        self.wrong = {}
        for group, sender_key in self.sessions():
            counts, crossed = self.count(group, sender_key)
            if "kill" in FAULTS:
                lost = {token for token, count in counts.items() if not count}
                self.report(group, sender_key, counts, lost)
                counts = lost
            if counts or crossed:
                self.wrong[group, sender_key] = counts, crossed
        self.assertEqual(self.wrong, {})

    def report(self, group, sender_key, counts, lost):
        doubled = len(counts) - len(lost)
        print(f"{SEED} {type(self).__name__} {group} {sender_key}", end=" ")
        print(
            f"lost {len(lost)} doubled {doubled} of {len(self.tokens[group])}", end=" "
        )
        print("kills", sum(step[0] == "kill" for step in self.steps))

    def show(self):
        if self.wrong == {}:
            return
        print("SEED", SEED, type(self).__name__, "WRONG", self.wrong)
        print("STEPS", self.steps)
        for number, turn in enumerate(self.turns()):
            print("ASKED", number, len(turn), json.dumps(words(turn[-1])))
        for turn in self.turns()[-4:]:
            for message in turn[1:]:
                print("ROW", message["role"], json.dumps(words(message)))
        print(self.gateway.log()[-20000:])


class Interrupt(Schedule):
    pass


class Queue(Schedule):
    busy = "queue"


class Steer(Schedule):
    busy = "steer"


class PerPerson(Schedule):
    shared = False
    busy = "queue"


def load_tests(loader, tests, pattern):
    modes = (Interrupt, Queue, Steer, PerPerson)
    return unittest.TestSuite(map(loader.loadTestsFromTestCase, modes))


if __name__ == "__main__":
    unittest.main()
