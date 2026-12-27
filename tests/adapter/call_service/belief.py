from collections.abc import Container, Iterable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Literal

type Fact = dict[str, Any]
type Kind = Literal["event", "reply", "shown", "listed", "unlisted", "not found"]
type Asked = Literal["answer", "take", "open", "end", "decline"]


class Breach(AssertionError):
    pass


@dataclass(frozen=True, slots=True)
class Named:
    client: str
    key: str


@dataclass(frozen=True, slots=True)
class Hold:
    number: int
    by: Named
    began: str


@dataclass(frozen=True, slots=True)
class Look:
    id: str
    run: int
    number: str
    state: str
    allowed: bool
    hold: Hold | None = None
    dial: Named | None = None
    waits: bool = False
    whys: frozenset[str] = frozenset()

    @property
    def over(self) -> bool:
        return self.state == "ended"

    @property
    def visible(self) -> bool:
        return self.allowed or self.hold is not None

    @property
    def on(self) -> bool:
        return self.visible and not self.over


@dataclass(frozen=True, slots=True)
class Change:
    look: Look | None
    must: bool = True


@dataclass(frozen=True, slots=True)
class Sight:
    what: str
    client: str
    id: str
    kind: Kind
    run: int
    rev: int
    call: Fact | None = None


@dataclass(frozen=True, slots=True)
class Ask:
    kind: Asked
    client: str
    run: int
    key: str | None = None
    hold: Hold | None = None


def view(look: Look, client: str, rev: int, value: str | None, why: str | None) -> Fact:
    hold, dial = look.hold, look.dial
    mine = hold is not None and hold.by.client == client
    shown = {
        "id": look.id,
        "run": look.run,
        "rev": rev,
        "number": look.number if look.allowed or mine else None,
        "caller": "listed" if look.allowed else "stranger",
        "state": look.state,
        "held_by": None if hold is None else "you" if mine else "another",
        "hold": value if mine and not look.over else None,
        "hold_key": hold.by.key if hold is not None and mine else None,
        "dial_key": dial.key if dial is not None and dial.client == client else None,
        "why": why,
    }
    if look.visible:
        return shown
    named = {"id": look.id, "run": look.run, "rev": rev, "state": "withdrawn"}
    return dict.fromkeys(shown) | named


def verdict(
    ask: Ask,
    run: int,
    look: Look | None,
    used: Container[Named],
    ending: bool,
    takers: Container[str],
) -> str:
    if ask.run != run:
        return "another_run"
    if look is None or not look.visible:
        return "not_found"
    if look.over:
        return "over" if ask.kind in ("end", "decline") else "ended"
    hold = look.hold
    if ask.key is not None:
        name = Named(ask.client, ask.key)
        holds = hold is not None and hold.by == name
        if ask.kind == "end":
            return "acts" if holds else "not_held"
        if holds:
            return "same"
        if name in used:
            return "not_held"
        if ending:
            return "ending"
    if ask.kind in ("answer", "decline"):
        if look.state != "ringing":
            return "not_ringing"
        return "acts" if hold is None else "held_by_another"
    if ask.kind in ("end", "open"):
        holds = hold is not None and hold == ask.hold and hold.by.client == ask.client
        return "acts" if holds else "not_held"
    if hold is None:
        return "not_held"
    if hold.by.client != ask.client and ask.client not in takers:
        return "held_by_another"
    if look.state != "active" or look.waits:
        return "not_active"
    return "acts"


@dataclass
class Ledger:
    run: int
    revs: dict[int, Look | None] = field(default_factory=lambda: {0: None})
    values: dict[Hold, str] = field(default_factory=dict)

    @property
    def rev(self) -> int:
        return max(self.revs)

    @property
    def look(self) -> Look | None:
        return self.revs[self.rev]

    def at(self, rev: int) -> Look | None:
        return self.revs[max(known for known in self.revs if known <= rev)]

    def why_not(self, look: Look | None, sight: Sight) -> str | None:
        if sight.kind == "unlisted":
            return "it lacks a call that is on" if look and look.on else None
        if sight.kind == "not found":
            return "there is a call to see" if look and look.visible else None
        if look is None:
            return "the service cannot know the call"
        if sight.kind == "listed" and not look.on:
            return "it lists a call that is not on"
        if sight.kind == "shown" and not look.visible:
            return "it shows a call that nobody may see"
        assert sight.call is not None
        value, why = sight.call.get("hold"), sight.call.get("why")
        known = None if look.hold is None else self.values.get(look.hold)
        fresh = isinstance(value, str) and value and value not in self.values.values()
        expected = view(
            look,
            sight.client,
            sight.rev,
            known or (value if fresh else "a new hold"),
            why if why in look.whys else min(look.whys, default=None),
        )
        wrong = [
            f"{name} is {sight.call.get(name, 'missing')!r}, not {wanted!r}"
            for name, wanted in expected.items()
            if name not in sight.call or sight.call[name] != wanted
        ]
        return ", ".join(wrong) or None

    def learn(self, rev: int, look: Look | None, sights: Iterable[Sight]) -> None:
        for sight in sights:
            if look is None or sight.call is None:
                continue
            if why := sight.call.get("why"):
                look = replace(look, whys=frozenset({why}))
            if look.hold is not None and (value := sight.call.get("hold")):
                self.values[look.hold] = value
        self.revs[rev] = look

    def fits(self, look: Look | None, rev: int, sights: Sequence[Sight]) -> str | None:
        trial = Ledger(self.run, dict(self.revs), dict(self.values))
        for sight in sights:
            if wrong := trial.why_not(look, sight):
                return f"{sight.what} at {rev}: {wrong}"
            trial.learn(rev, look, [sight])
            look = trial.revs[rev]
        return None

    def judge(
        self, changes: Sequence[Change], sights: Sequence[Sight], idle: bool
    ) -> list[int]:
        rows: dict[int, list[Sight]] = {}
        for sight in sights:
            rows.setdefault(sight.rev, []).append(sight)
        for rev in sorted(rows.keys() & self.revs.keys()):
            if wrong := self.fits(self.revs[rev], rev, rows[rev]):
                raise Breach(wrong)
            self.learn(rev, self.revs[rev], rows[rev])
        fresh, at = sorted(rows.keys() - self.revs.keys()), 0
        for rev in fresh:
            if rev < self.rev:
                raise Breach(f"{rows[rev][0].what}: nothing was at {rev}")
            at = self._place(changes, at, rev, rows[rev], idle)
        for change in changes[at:]:
            if change.must:
                raise Breach(f"no revision has the change to {change.look}")
        return fresh

    def _place(
        self,
        changes: Sequence[Change],
        at: int,
        rev: int,
        sights: Sequence[Sight],
        idle: bool,
    ) -> int:
        why = None
        for n, change in enumerate(changes[at:], at + 1):
            wrong = self.fits(change.look, rev, sights)
            if wrong is None:
                self.learn(rev, change.look, sights)
                return n
            why = why or wrong
            if change.must:
                break
        if why is None or idle:
            wrong = self.fits(self.look, rev, sights)
            if wrong is None and idle:
                self.learn(rev, self.look, sights)
                return at
            why = why or wrong or f"{sights[0].what} at {rev}: nothing changed the call"
        raise Breach(why)

    def told(self, rev: int) -> bool:
        look = self.revs[rev]
        before = self.revs[max(r for r in self.revs if r < rev)]
        return look is not None and (
            look.visible or (before is not None and before.visible)
        )


@dataclass
class Book:
    run: int
    ledgers: dict[str, Ledger]

    @property
    def rev(self) -> int:
        return max(ledger.rev for ledger in self.ledgers.values())

    def judge(
        self, changes: dict[str, list[Change]], sights: Sequence[Sight], idle: bool
    ) -> list[int]:
        for sight in sights:
            if sight.run != self.run:
                raise Breach(f"{sight.what} is of run {sight.run}, not {self.run}")
            if sight.id not in self.ledgers:
                raise Breach(f"{sight.what} is of the unknown call {sight.id}")
        rows: dict[str, list[Sight]] = {id: [] for id in self.ledgers}
        lacks = [sight for sight in sights if sight.call is None]
        for sight in sights:
            if sight.call is not None:
                rows[sight.id].append(sight)
        known = {sight.rev: sight.id for sight in sights if sight.call is not None}
        for id, ledger in self.ledgers.items():
            known |= {rev: id for rev in ledger.revs if rev}
        hidden = [
            id
            for id, changed in changes.items()
            if any(not one.look or not one.look.visible for one in changed)
        ]
        for sight in lacks:
            owner = known.get(sight.rev, (hidden or [*self.ledgers])[0])
            if owner == sight.id:
                rows[owner].append(sight)
        fresh = []
        for id, ledger in self.ledgers.items():
            fresh += ledger.judge(changes.get(id, []), rows[id], idle)
        if len(fresh) != len(set(fresh)):
            raise Breach(f"two calls have one revision: {fresh}")
        for sight in lacks:
            ledger = self.ledgers[sight.id]
            if wrong := ledger.why_not(ledger.at(sight.rev), sight):
                raise Breach(f"{sight.what} at {sight.rev}: {wrong}")
        return sorted(fresh)

    def told(self, rev: int) -> bool:
        return any(rev in one.revs and one.told(rev) for one in self.ledgers.values())


NOBODY = "nobody"
type World = dict[str, Any]


ANOTHER_ID = ("AnotherIdComesFirst", "AnotherIdReplacesTheCall")
CAUSES = {
    "EndOverTheWebsocket": "client",
    "NobodyCame": "unattended",
    "TimeIsUp": "time_limit",
}


@dataclass
class Belief:
    id: str
    number: str
    ledger: Ledger
    look: Look | None = None
    dialed: Named | None = None
    used: set[Named] = field(default_factory=set)
    holds: list[Hold] = field(default_factory=list)
    asking: set[str] = field(default_factory=set)
    standing: set[str] = field(default_factory=set)
    ended_for: frozenset[str] = frozenset()
    picked_up: bool = False

    def starts(self, run: int) -> None:
        self.ledger = Ledger(run, values=self.ledger.values)
        self.look = None
        self.used.clear()
        self.standing.clear()

    def hold(self, name: Named, began: str) -> Hold:
        hold = Hold(len(self.holds) + 1, name, began)
        self.holds.append(hold)
        self.used.add(name)
        return hold

    def rings(self, allowed: bool = True) -> Look:
        return Look(self.id, self.ledger.run, self.number, "ringing", allowed)

    def follow(self, before: World, after: World, did: str, name: Named | None) -> None:
        if did in ("PickedUp", "BecomesActive"):
            self.picked_up = True
        if did == "Dials":
            self.dialed = name
        if did == "EndStands":
            self.standing |= self.asking
        if after["ending"] == "no":
            self.asking.clear()
        if before["ending"] == "no" and did in CAUSES:
            self.asking.add(CAUSES[did])
            if after["phase"] == "Ended" and "remote" not in self.ended_for:
                self.ended_for |= self.asking
        if before["phase"] != "Ended" and after["phase"] == "Ended":
            self.ended_for = self._causes(before, did)

    def is_ending(self, world: World, look: Look | None) -> bool:
        is_nobodys = look is not None and look.state != "ringing" and look.hold is None
        is_asked = world["ending"] != "no" or world["asked"] != "nothing"
        return is_nobodys or is_asked or bool(self.standing)

    def _causes(self, before: World, did: str) -> frozenset[str]:
        if did == "OtherPartyEnds":
            return frozenset({"remote"})
        if did in ANOTHER_ID:
            return frozenset({"other"})
        causes = self.asking | self.standing
        if before["asked"] != "nothing":
            causes.add("client")
        if did == "OwnerEnds":
            causes.add("unattended")
        if did == "EndWorks" and before["ending"] != "asking":
            causes.add("other")
        return frozenset(causes)

    def changes_beside(self, did: str) -> list[Change]:
        if did in ("Began", "OwnerIsBack"):
            return [Change(self.rings())]
        if self.look is None or self.look.over:
            return []
        over = replace(self.look, state="ended", whys=frozenset({"owner"}))
        if did == "OwnerIsLost":
            return [Change(over)]
        return [Change(over, must=False)] if did == "ServiceDies" else []

    def changes(
        self, before: World, after: World, did: str, name: Named | None
    ) -> list[Change]:
        last = self.look
        if did == "ServiceDies":
            on = last is not None and not last.over
            lost = {"state": "ended", "waits": False, "whys": frozenset({"owner"})}
            return [Change(replace(last, **lost), must=False)] if on and last else []
        if did == "OwnerIsBack" and after["seen"] == "on":
            return [Change(self.rings())]
        if did == "DialResultArrives" and after["dial"] == "Placed":
            assert self.dialed is not None
            look = replace(
                self.rings(after["allowed"]),
                state="dialing",
                hold=self.hold(self.dialed, "dial"),
                dial=self.dialed,
            )
            dialing = Change(look, must=not self.picked_up)
            active = Change(replace(look, state="active"))
            return [dialing, active] if self.picked_up else [dialing]
        if last is None:
            return []
        if did == "AnswerIsRefused" and name is not None:
            held = replace(last, hold=self.hold(name, "answer"), waits=True)
            return [Change(held), Change(last)]
        look = self._after(last, before, after, did, name)
        return [] if look == last else [Change(look)]

    def _after(
        self, look: Look, before: World, after: World, did: str, name: Named | None
    ) -> Look:
        on = after["seen"] == "on"
        if did in ("Answer", "Take", "TakeWithin") and name is not None:
            hold = self.hold(name, "answer" if did == "Answer" else "take")
            look = replace(look, hold=hold, waits=did == "Answer")
        elif on and after["holder"] == NOBODY:
            look = replace(look, hold=None)
        if after["request"] == "none":
            look = replace(look, waits=False)
        if on and after["phase"] != "Ended":
            look = replace(look, state=after["phase"].lower())
        if before["seen"] == "on" and not on:
            is_told = did == "EndIsTold" or did in ANOTHER_ID
            whys = self.ended_for if is_told else frozenset({"owner"})
            look = replace(look, state="ended", whys=whys)
        return replace(look, allowed=after["allowed"])
