from collections.abc import Awaitable, Callable, Coroutine
from itertools import pairwise
from typing import Any, ClassVar
from urllib.parse import urlencode

from belief import (
    NOBODY,
    Ask,
    Breach,
    Change,
    Fact,
    Ledger,
    Named,
    Sight,
)
from bench import NUMBER
from gates import Passage
from itf import Step
from stage import (
    BESIDE,
    CALL,
    CLOSING_S,
    DIAL,
    EDGE_S,
    LONGEST_S,
    LONGEST_TAKEN_S,
    LOST,
    NAMES,
    OVER,
    PATIENCE_S,
    PROBES,
    REOPEN_S,
    TICK_S,
    Post,
    Reply,
    Socket,
    Stage,
    Stream,
    World,
)
from test_call_audio import RATE

from contract import ERRORS
from puppetroid import audio as owner_audio
from puppetroid import companion
from puppetroid.adapter import calls

type Play = Callable[["Replay", World, World, str], Awaitable[Named | None]]


STILL = frozenset(
    {
        "Connect",
        "AnswerIsRefused",
        "ConnectIsRefused",
        "TakeIsRefused",
        "EndRequestIsRefused",
        "DeclineIsRefused",
        "DialIsRefused",
        "DialIsRepeated",
    }
)


class Gap(Exception):
    pass


class Replay(Stage):
    plays: ClassVar[dict[str, Play]] = {}

    def limit(self, world: World) -> float:
        longest = LONGEST_TAKEN_S if world["moved"] else LONGEST_S
        return self.answered_at + longest

    def lone(self, world: World) -> bool:
        alone = self.rang == "active" and world["audio"] == NOBODY
        return alone and not self.wanted("closing")

    def due(self, world: World) -> dict[str, float]:
        due = {}
        counting = world["seen"] == "on" and world["ending"] == "no"
        if counting and world["vacant"]:
            due["NobodyCame"] = self.vacant_at + REOPEN_S
        if counting and world["timed"]:
            due["TimeIsUp"] = self.limit(world)
        if self.lone(world):
            due["OwnerEnds"] = self.lone_at + owner_audio.UNATTENDED
        if self.gates.dialing and world["order"] == "Given":
            due["DialResultNeverComes"] = self.dialed_at + companion.DIAL_WAIT
        if world["request"] != "none" and world["seen"] == "on":
            due["ResultNeverComes"] = self.asked_at + companion.REPLY_TIMEOUT
        if self.asked_of_phone("end"):
            due["RequestGetsNoWord"] = self.end_asked_at + companion.REPLY_TIMEOUT
        return due

    async def passes(self, world: World, when: float, action: str = "") -> None:
        for name, at in self.due(world).items():
            if name != action and at <= when + EDGE_S:
                raise Gap(f"time order: {name} is due before {action or 'the step'}")
        await self.loop.turn(when)

    async def arrives(self, world: World, passage: Passage, action: str) -> None:
        waiting = self.wanted("end")
        if self.now() < self.end_stands_until:
            await self.passes(world, self.end_stands_until + EDGE_S, action)
        waiting = waiting[: waiting.index(passage)]
        for earlier in waiting:
            earlier.go.set()
        passage.go.set()
        self.end_asked_at = self.now()
        await self.loop.quiet()
        refused = calls.Failed("not_holder")
        if any(earlier.outcome == refused for earlier in waiting):
            raise Gap("race: the requests of one connection arrive in their order")

    def follow(self, before: World, after: World, did: str) -> None:
        if did == "BecomesActive" and before["request"] != "none":
            self.connected_at = self.now()
        if after["holder"] == NOBODY or after["seen"] != "on":
            self.connected_at = None
        counted = self.counted_at or self.now()
        if after["timed"] and not before["timed"]:
            self.answered_at = self.connected_at or counted
        if after["vacant"] and not before["vacant"]:
            self.vacant_at = self.left_at or counted
        if self.lone(after) and not self.was_lone:
            self.lone_at = self.now()
        self.was_lone = self.lone(after)
        self.left_at = self.counted_at = None

    async def follows(self, steps: list[Step]) -> str | None:
        if steps[0].did != "Began":
            self.fail("the trace has no beginning")
        await self.ring(steps[0].state)
        rings = steps[0].state["phase"] == "Ringing"
        started = [Change(self.belief.rings())] if rings else []
        await self.compare(steps[0].state, "Began", started)
        for at, (last, step) in enumerate(pairwise(steps), 1):
            before, after = last.state, step.state
            where = f"step {at} {step.did}"
            self.at(where)
            try:
                if step.did not in self.plays:
                    raise Breach(f"the driver does not know the action {step.did}")
                name = await self.plays[step.did](self, before, after, step.by)
                self.follow(before, after, step.did)
                self.belief.follow(before, after, step.did, name)
                changes = self.belief.changes(before, after, step.did, name)
                await self.passes(after, self.now() + TICK_S)
                await self.compare(after, step.did, changes)
            except Gap as gap:
                return f"{where}: {gap}"
            except Exception as error:
                error.add_note(f"at {where} by {step.by}")
                raise
        return None

    def at(self, where: str) -> None:
        pass

    @property
    def calls_known(self) -> list[str]:
        return [CALL] if self.beside is None else [CALL, BESIDE]

    def judge(self, did: str, changes: list[Change], sights: list[Sight]) -> list[int]:
        changed = {CALL: changes}
        if self.beside is not None:
            changed[BESIDE] = self.beside.changes_beside(did)
        fresh = self.book.judge(changed, sights, did not in STILL)
        if self.beside is not None:
            self.beside.look = self.beside.ledger.look
        look = self.belief.ledger.look
        if look != self.belief.look and look is not None and look.over:
            self.over_at = self.now()
        self.belief.look = look
        return fresh

    async def compare(self, world: World, did: str, changes: list[Change]) -> None:
        ledger = self.belief.ledger
        if not world["running"]:
            await self.is_gone(did, changes)
            return
        self.settled(world)
        now: list[Sight] = []
        looks = [self.shows, self.lists, self.begins, self.wrong_ends]
        self.random.shuffle(looks)
        for look in looks:
            now += await look()
        replied = self.replied()
        events = [event for stream in self.streams for event in self.events_of(stream)]
        sights = [*events, *(sight for sight, _ in replied), *now]
        fresh = self.judge(did, changes, sights)
        for sight in now:
            last = self.book.ledgers[sight.id] if sight.call else self.book
            if sight.rev != last.rev:
                raise Breach(f"{sight} is not of {last.rev}")
        for what, rev in self.now_at:
            if rev != self.book.rev:
                raise Breach(f"{what} is of {rev}, not of {self.book.rev}")
        self.now_at.clear()
        changed = [rev for rev in fresh if rev in ledger.revs]
        for sight, since in replied:
            first = min(changed, default=ledger.rev) if since is None else since
            if sight.rev < first:
                raise Breach(f"{sight} is older than {first}")
        self.told(fresh)
        for socket in self.sockets:
            socket.rev = socket.rev if socket.rev is not None else ledger.rev
        self.decided(world)
        await self.dials(world)
        await self.probe(world)
        await self.hears(world)
        self.websockets(world)

    async def is_gone(self, did: str, changes: list[Change]) -> None:
        status, _ = await self.ask("first", "GET", "calls")
        if status:
            raise Breach("a service that died answers")
        if not all(stream.over for stream in self.streams):
            raise Breach("a stream outlives its service")
        if did == "ServiceDies":
            events = [one for stream in self.streams for one in self.events_of(stream)]
            self.judge(did, changes, events)
            self.belief.look = None
            if self.beside is not None:
                self.beside.look = None
        self.streams.clear()
        for post in self.posts:
            if not post.reply.done():
                raise Breach(f"{post.what} outlives its service")
        self.posts.clear()
        for socket in self.sockets:
            if socket.pending or socket.open:
                raise Breach(f"a websocket of {socket.client} outlives its service")
            socket.settled = True

    def settled(self, world: World) -> None:
        if world["phase"] == "Ended" or not world["running"]:
            return
        nobodys = (
            world["phase"] in ("Dialing", "Active")
            and world["request"] == "none"
            and (world["seen"] == "over" or world["holder"] == NOBODY)
            and world["dial"] != "Sent"
        )
        asks = world["ending"] == "asking" and world["request"] == "none"
        ends = self.own_ends()
        if ends and not (world["owner"] and (asks or nobodys)):
            raise Breach("the service asks to end a call that nothing ends")
        if not ends and world["owner"] and (asks or nobodys):
            raise Breach("the service does not ask to end the call")

    async def together(
        self, work: dict[str, Coroutine[Any, Any, Any]]
    ) -> dict[str, Any]:
        tasks = {what: self.start(one) for what, one in work.items()}
        await self.loop.quiet()
        if not all(task.done() for task in tasks.values()):
            await self.loop.turn(self.now() + PATIENCE_S)
        for what, task in tasks.items():
            if not task.done():
                raise Breach(f"{what} does not come")
        return {what: task.result() for what, task in tasks.items()}

    async def shows(self) -> list[Sight]:
        asked = {
            f"the GET of {name} for {id}": (name, id)
            for name in NAMES
            for id in self.calls_known
        }
        got = await self.together(
            {
                what: self.ask(name, "GET", f"calls/{id}")
                for what, (name, id) in asked.items()
            }
        )
        return [self.found(what, *asked[what], reply) for what, reply in got.items()]

    def found(self, what: str, client: str, id: str, reply: Reply) -> Sight:
        status, body = reply
        if status == 200:
            return Sight(what, client, id, "shown", body["run"], body["rev"], body)
        self.refused(what, reply, {"not_found"})
        return Sight(what, client, id, "not found", body["run"], body["rev"])

    async def lists(self) -> list[Sight]:
        asked = {f"the list of {name}": name for name in NAMES}
        got = await self.together(
            {what: self.ask(name, "GET", "calls") for what, name in asked.items()}
        )
        sights = []
        for what, (status, body) in got.items():
            if status != 200:
                raise Breach(f"{what} got {status}")
            sights += self.of_a_list(what, asked[what], body)
            self.now_at.append((what, body["rev"]))
        return sights

    def of_a_list(self, what: str, client: str, listing: Fact) -> list[Sight]:
        run, rev, there = listing["run"], listing["rev"], listing["calls"]
        if any(call["rev"] > rev for call in there):
            raise Breach(f"{what} is older than its calls: {listing}")
        sights = [
            Sight(what, client, call["id"], "listed", run, call["rev"], call)
            for call in there
        ]
        lacks = [id for id in self.calls_known if id not in {c["id"] for c in there}]
        return sights + [Sight(what, client, id, "unlisted", run, rev) for id in lacks]

    async def wrong_ends(self) -> list[Sight]:
        asks = {f"a wrong end of {n}": Ask("end", n, self.service_run) for n in NAMES}
        got = await self.together({what: self.send(ask) for what, ask in asks.items()})
        sights = []
        for what, reply in got.items():
            sight = self.sight_of(what, asks[what].client, reply)
            if reply[0] != 200:
                self.refused(what, reply, {"not_held", "not_found"})
            sights += [sight] if sight else []
        return sights

    async def begins(self) -> list[Sight]:
        streams = [self.follows_events(name) for name in NAMES]
        await self.until(lambda: all(one.told for one in streams), "an event stream")
        self.now_at += [
            (f"a stream of {s.client}", s.told[0][1]["rev"]) for s in streams
        ]
        for task in self.tasks[-len(streams) :]:
            task.cancel()
        await self.loop.quiet()
        return [event for stream in streams for event in self.events_of(stream)]

    def events_of(self, stream: Stream) -> list[Sight]:
        what, sights = f"an event of {stream.client}", []
        for name, data in stream.told:
            if name == "calls" and not stream.began:
                stream.began = True
                sights += self.of_a_list(what, stream.client, data)
            elif name == "call" and stream.began:
                id, run, rev = data["id"], data["run"], data["rev"]
                sights.append(Sight(what, stream.client, id, "event", run, rev, data))
            elif name in ("call", "calls") or not stream.began:
                raise Breach(f"{what} is out of place: {name} {data}")
        stream.told = [(name, data) for name, data in stream.told if name == "call"]
        return sights

    def told(self, fresh: list[int]) -> None:
        expected = [rev for rev in fresh if self.book.told(rev)]
        for stream in self.streams:
            if stream.over:
                raise Breach(f"the stream of {stream.client} ended")
            revs = [data["rev"] for _, data in stream.told]
            once = [rev for n, rev in enumerate(revs) if n == 0 or revs[n - 1] != rev]
            if once != expected:
                raise Breach(f"{stream.client} was told of {once}, not of {expected}")
            stream.told.clear()

    def refused(self, what: str, reply: Reply, names: set[str]) -> str:
        status, body = reply
        name = body.get("error") if isinstance(body, dict) else None
        if name not in names or ERRORS[name] != status:
            raise Breach(f"{what} got {status} {body}, not {sorted(names)}")
        if body["run"] != self.service_run:
            raise Breach(f"{what} says run {body['run']}")
        return name

    def sight_of(self, what: str, client: str, reply: Reply) -> Sight | None:
        status, body = reply
        if status == 0:
            return None
        shown = body if status == 200 else body["call"]
        if shown is not None:
            if status != 200 and shown["rev"] > body["rev"]:
                raise Breach(f"{what} is of {body['rev']} and shows {shown}")
            run, rev = shown["run"], shown["rev"]
            return Sight(what, client, shown["id"], "reply", run, rev, shown)
        if body["error"] == "not_found":
            run, rev = body["run"], body["rev"]
            return Sight(what, client, CALL, "not found", run, rev)
        return None

    def replied(self) -> list[tuple[Sight, int | None]]:
        sights = []
        for post in self.posts:
            if post.reply.done() != (post.word is not None):
                late = "has no reply" if post.word else "got a reply before its time"
                raise Breach(f"{post.what} of {post.client} {late}")
            if post.word is None or post.ask is None:
                continue
            sight = self.sight_of(post.what, post.client, post.reply.result())
            if sight is not None:
                sights.append((sight, post.since))
        for socket in self.sockets:
            if socket.settled or socket.pending or socket.ws is not None:
                continue
            reply = socket.refusal()
            sight = self.sight_of("a refused websocket", socket.client, reply)
            if sight is not None:
                sights.append((sight, None))
        return sights

    def decided(self, world: World) -> None:
        for post in [post for post in self.posts if post.word is not None]:
            self.posts.remove(post)
            assert post.word is not None
            if post.ask is None:
                self.is_the_dial(post.what, post.reply.result(), world)
            else:
                self.answers(post, post.ask, post.word, world)

    def answers(self, post: Post, ask: Ask, word: str, world: World) -> None:
        reply, ledger = post.reply.result(), self.belief.ledger
        sight = self.sight_of(post.what, post.client, reply)
        look = ledger.look if sight is None else ledger.revs[sight.rev]
        told = self.verdict_at(look, ask, world)
        if ask.kind == "answer":
            word = "ended" if told == "ended" else word
            if told == "same" and word not in ("ok", "unknown"):
                raise Breach(f"{post.what} got {reply}, and the hold goes on")
        elif told == "over" or word == "ok":
            word = "ok"
        elif told == "not_found" or (ask.kind == "decline" and told != "acts"):
            word = told
        if word == "ok":
            if reply[0] != 200:
                raise Breach(f"{post.what} of {post.client} got {reply}")
        else:
            self.refused(post.what, reply, {word})

    def is_the_dial(self, what: str, reply: Reply, world: World) -> None:
        look, dialed = self.belief.look, world["dial"]
        hold = None if look is None or look.over else look.hold
        made = dialed == "Placed" and hold is not None and hold.began == "dial"
        expected = {
            "id": self.dial_id or (reply[1] or {}).get("id"),
            "number": NUMBER,
            "state": dialed.lower(),
            "call": CALL if dialed == "Placed" else None,
            "hold": self.belief.ledger.values[hold] if made and hold else None,
            "run": self.service_run,
            "reason": self.dial_reason if dialed == "Failed" else None,
        }
        assert expected.keys() == DIAL.keys()
        status, body = reply
        if status != 200 or any(body.get(k, "") != v for k, v in expected.items()):
            raise Breach(f"{what} got {status} {body}, not {expected}")
        self.dial_id = expected["id"]

    async def dials(self, world: World) -> None:
        dialed = self.belief.dialed
        if dialed is None:
            return
        by_key = f"dials?{urlencode({'client_key': dialed.key})}"
        for path in (lambda: by_key, lambda: f"dials/{self.dial_id}"):
            asked = {f"the dial of {name} for {path()}": name for name in NAMES}
            got = await self.together(
                {what: self.ask(name, "GET", path()) for what, name in asked.items()}
            )
            for what, reply in got.items():
                if asked[what] == dialed.client:
                    self.is_the_dial(what, reply, world)
                else:
                    self.refused(what, reply, {"not_found"})

    def asks(self, client: str) -> list[Ask]:
        runs = [self.service_run, self.service_run, self.service_run + 1]
        if self.service_run > 1:
            runs.append(self.service_run - 1)
        known = [h for h in self.belief.holds if h in self.belief.ledger.values]
        used = [name.key for name in self.belief.used if name.client == client]
        keys = [*(hold.by.key for hold in self.belief.holds), *sorted(used), self.key()]
        asks = [
            Ask(kind, client, run, key=key)
            for run in runs
            for key in keys
            for kind in ("answer", "take", "end")
        ]
        asks += [
            Ask(kind, client, run, hold=hold)
            for run in runs
            for hold in [*known, None]
            for kind in ("end", "open")
        ]
        return [*asks, *(Ask("decline", client, run) for run in runs)]

    def stands_still(self, ask: Ask, world: World) -> bool:
        told, look = self.verdict(ask, world), self.belief.look
        joins = ask.kind == "answer" and look is not None and not look.waits
        return told != "acts" and (told != "same" or joins)

    async def probe(self, world: World) -> None:
        asks = [ask for client in NAMES for ask in self.asks(client)]
        self.random.shuffle(asks)
        for ask in asks[:PROBES]:
            if self.stands_still(ask, world):
                await self.stands(ask, self.verdict(ask, world), world)

    async def stands(self, ask: Ask, told: str, world: World) -> None:
        passages, asked = list(self.gates.waiting), list(self.requests)
        reply = (await self.together({str(ask): self.send(ask)}))[str(ask)]
        if (self.gates.waiting, self.requests) != (passages, asked):
            raise Breach(f"{ask} reached the owner, and the contract says {told}")
        look = self.belief.look
        if told == "same" and look is not None and look.hold is not None:
            told = self.words.get(look.hold, "ok")
        if told in ("ok", "over"):
            if reply[0] != 200:
                raise Breach(f"{ask} got {reply}")
        else:
            self.refused(str(ask), reply, {told})
            shows = told not in ("another_run", "not_found")
            if shows != (reply[1]["call"] is not None):
                raise Breach(f"{ask} got {reply}")
        gives_up = ask.kind == "end" and ask.key is not None
        if gives_up and told not in ("another_run", "not_found"):
            self.belief.used.add(Named(ask.client, ask.key))
        sight = self.sight_of(str(ask), ask.client, reply)
        if sight is not None:
            self.stays([sight])

    def stays(self, sights: list[Sight]) -> None:
        self.book.judge({}, sights, idle=False)
        for sight in sights:
            last = self.book.ledgers[sight.id] if sight.call else self.book
            if sight.rev != last.rev:
                raise Breach(f"{sight.what} is of {sight.rev}, not of {last.rev}")

    def websockets(self, world: World) -> None:
        ledger = self.belief.ledger
        for socket in self.sockets:
            if socket.settled:
                continue
            if socket.pending:
                continue
            if socket.ws is None:
                reply = socket.refusal()
                told = self.verdict(socket.ask, world)
                word = "not_connected" if told in ("acts", "same") else told
                self.refused("a websocket", reply, {word})
                socket.fate, socket.settled = 0, True
                continue
            self.greeted(socket, ledger)
            self.started(socket, world)
            self.closed(socket, world)

    def greeted(self, socket: Socket, ledger: Ledger) -> None:
        said = [one for _, one in socket.told]
        if not said or said[0].get("type") != "held":
            raise Breach(f"the first message to {socket.client} is {said[:1]}")
        shown = said[0]["call"]
        sight = Sight(
            "the message held",
            socket.client,
            CALL,
            "reply",
            shown["run"],
            shown["rev"],
            shown,
        )
        assert socket.rev is not None
        if shown["rev"] != socket.rev:
            raise Breach(f"held shows {shown}, and the handshake was at {socket.rev}")
        if wrong := ledger.fits(ledger.revs[socket.rev], socket.rev, [sight]):
            raise Breach(wrong)
        if len(socket.messages("held")) != 1:
            raise Breach("held came twice")

    def started(self, socket: Socket, world: World) -> None:
        starts = socket.messages("start")
        if len(starts) != 1 and (starts or socket.heard):
            raise Breach(f"{socket.client} has {len(starts)} starts")
        for at, said in starts:
            if said["rate"] != RATE:
                raise Breach(f"start says {said}")
            left = [LONGEST_S]
            if world["timed"] or world["seen"] == "over":
                left = [self.limit(world) - at - 1e-6, self.limit(world) - at + 1e-6]
            elif self.connected_at is not None:
                left = [self.connected_at + LONGEST_S - at]
            if self.belief.is_ending(world, self.belief.look):
                left.append(0)
            if socket.opened_with == 0 and said["seconds_left"] not in map(int, left):
                raise Breach(f"start says {said}, and {left} are left")
        socket.opened_with = len(starts)

    def closed(self, socket: Socket, world: World) -> None:
        ends = [said["why"] for _, said in socket.messages("ended")]
        look = self.belief.look
        is_over = look is None or look.over
        if socket.closed_at is None:
            if socket.fate is not None and not self.wanted("closing"):
                raise Breach(f"the websocket of {socket.client} stays open")
            late = self.now() > self.over_at + CLOSING_S
            if socket.fate is None and is_over and late:
                raise Breach(f"the websocket of {socket.client} outlives the call")
            if ends and not is_over:
                raise Breach("ended came before the end of the call")
            return
        socket.settled = True
        if socket.fate is not None:
            fate, told = socket.fate, []
        elif is_over:
            fate, told = OVER, [] if look is None else list(look.whys)
        elif world["audio"] == NOBODY:
            fate, told = LOST, []
        else:
            raise Breach(f"the websocket of {socket.client} closed by itself")
        if ends != told:
            raise Breach(f"{socket.client} was told ended {ends}, not {told}")
        if socket.code != fate:
            raise Breach(
                f"the websocket of {socket.client} closed with {socket.code}, not {fate}"
            )

    async def hears(self, world: World) -> None:
        audio = world["audio"]
        carries = (
            world["seen"] == "on"
            and world["phase"] == "Active"
            and world["taken"]
            and world["request"] == "none"
            and not world["unsure"]
            and world["next"] == NOBODY
            and audio != NOBODY
        )
        speech: dict[bytes, Socket] = {}
        for n, socket in enumerate(self.sockets, 1):
            speaks = carries or world["next"] != NOBODY
            if speaks and socket.ws and socket.open and socket.messages("start"):
                speech[bytes([n, 255])] = socket
                await socket.ws.send_bytes(bytes([n, 255]))
        await self.loop.quiet()
        sample, spoken = await self.exchange()
        await self.loop.quiet()
        mine = [one for one in self.sockets if one.open and one.fate is None]
        said = [word for word, socket in speech.items() if socket in mine]
        if carries and spoken not in (said or [bytes(2)]):
            raise Breach(f"the phone got {spoken!r}, not {said}")
        if spoken != bytes(2) and spoken not in said:
            raise Breach(f"the phone got {spoken!r} of a hold that is over")
        heard = [one for one in self.sockets if sample in one.heard[-1:]]
        if heard and (heard != mine or heard[0].client != audio):
            raise Breach(f"{[one.client for one in heard]} hear the call of {audio}")
        if carries and not heard:
            raise Breach(f"{audio} does not hear the other party")
        for socket in self.sockets:
            got = b"".join(socket.heard)
            if got not in b"".join(self.exchanged):
                raise Breach(f"{socket.client} heard what was not said")
