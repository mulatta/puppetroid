from collections.abc import Callable, Coroutine
from typing import Any

from aiohttp import (
    ClientWebSocketResponse,
)
from belief import (
    NOBODY,
    Ask,
    Breach,
    Named,
)
from bench import NUMBER
from fakecompanion import described
from gates import Passage
from replay import Gap, Play, Replay
from stage import (
    AHEAD_S,
    ANOTHER_ID,
    ANSWER_REFUSALS,
    BESIDE,
    CALL,
    CLOSING_S,
    DIAL_REFUSALS,
    DIALERS,
    EARLY_S,
    EDGE_S,
    NAMES,
    NUMBER_BESIDE,
    OVER,
    RELEASED,
    REOPEN_S,
    REPLACED,
    RETRY_S,
    STOP_S,
    TAKEN,
    Reply,
    Socket,
    World,
)

from puppetroid import audio as owner_audio
from puppetroid import companion


def play(did: str) -> Callable[[Play], Play]:
    def known(function: Play) -> Play:
        Replay.plays[did] = function
        return function

    return known


@play("Answer")
async def answers(self: Replay, before: World, after: World, client: str) -> Named:
    self.asked_at = self.now()
    name = Named(client, self.key())
    ask = Ask("answer", client, self.service_run, key=name.key)
    self.allows(ask, before)
    self.post("the answer", client, self.send(ask), ask)
    if self.random.random() < 0.3:
        await self.loop.quiet()
        self.post("the same answer again", client, self.send(ask), ask)
    await self.until(
        lambda: len(self.asked_of_phone("answer")) == 1, "the answer at the phone"
    )
    return name


def answer_asked(self: Replay) -> dict[str, Any]:
    (request,) = self.asked_of_phone("answer")
    return request


def answers_get(self: Replay, word: str) -> None:
    look = self.belief.look
    assert look is not None and look.hold is not None
    self.words[look.hold] = word
    self.word_comes("answer", word)


@play("PhoneDecides")
async def phone_decides(self: Replay, before: World, after: World, client: str) -> None:
    answer_asked(self)
    self.took = True


@play("PhoneRefuses")
async def phone_refuses(self: Replay, before: World, after: World, client: str) -> None:
    answer_asked(self)
    self.took = False


async def end_before_the_word(self: Replay, before: World) -> None:
    look = self.belief.look
    if look is None or look.hold is None:
        return
    client, wanted = before["holder"], self.wanted("end")
    ask = Ask("end", client, self.service_run, hold=look.hold)
    self.allows(ask, before)
    self.post("the end of an answer", client, self.send(ask), ask).word = "not_held"
    await self.loop.quiet()
    if self.wanted("end") != wanted:
        raise Breach("an end reached the owner before the word on its answer")


@play("ResultArrives")
async def result_arrives(
    self: Replay, before: World, after: World, client: str
) -> None:
    if self.took:
        self.replies(answer_asked(self), "executed")
        answers_get(self, "ok")
        return
    await end_before_the_word(self, before)
    self.gates.says, word = self.random.choice(ANSWER_REFUSALS)
    with self.displaced(before, RELEASED):
        self.replies(answer_asked(self), "failed", "not ringing")
        await self.loop.quiet()
    self.gates.says, self.was_lone = None, False
    answers_get(self, word)


@play("ResultNeverComes")
async def result_never_comes(
    self: Replay, before: World, after: World, client: str
) -> None:
    self.requests.remove(answer_asked(self))
    self.counted_at = self.asked_at + companion.REPLY_TIMEOUT
    await self.passes(before, self.counted_at + EDGE_S, "ResultNeverComes")
    answers_get(self, "unknown")


@play("BecomesActive")
@play("PickedUp")
async def is_active(self: Replay, before: World, after: World, client: str) -> None:
    if before["request"] != "none":
        word_is_due = self.asked_at + companion.REPLY_TIMEOUT
        await self.passes(before, word_is_due - AHEAD_S, "BecomesActive")
    self.tells("active")


async def asks_for_audio(self: Replay, before: World, ask: Ask, fate: int) -> None:
    self.allows(ask, before)
    with self.displaced(before, fate):
        opening = self.start(self.opens(ask))
        await self.loop.quiet()
    self.sockets.append(Socket(ask.client, ask, opening))


@play("Connect")
async def connects(self: Replay, before: World, after: World, client: str) -> None:
    look = self.belief.look
    ask = Ask("open", client, self.service_run, hold=look.hold if look else None)
    await asks_for_audio(self, before, ask, REPLACED)


@play("Take")
@play("TakeWithin")
async def takes(self: Replay, before: World, after: World, client: str) -> Named:
    name = Named(client, self.key())
    ask = Ask("take", client, self.service_run, key=name.key)
    await asks_for_audio(self, before, ask, TAKEN)
    return name


def seated(self: Replay, client: str) -> Socket:
    waiting = [one for one in self.sockets if one.pending and one.client == client]
    if not waiting:
        raise Breach(f"no websocket of {client} waits")
    return waiting[-1]


@play("AudioOpens")
async def audio_opens(self: Replay, before: World, after: World, client: str) -> None:
    socket = seated(self, before["seat"])
    passages = self.wanted("audio")
    if len(passages) != 1:
        raise Breach(f"the service opens the audio {len(passages)} times")
    passages[0].go.set()
    await self.until(lambda: not socket.pending, "the websocket")
    opened = socket.opening.result()
    if not isinstance(opened, ClientWebSocketResponse):
        raise Breach(f"the websocket of {socket.client} got {opened}")
    socket.ws = opened
    self.start(socket.read())


async def fails(self: Replay, passage: Passage) -> None:
    there = self.socket.exists()
    if there:
        self.socket.rename(self.away)
    passage.go.set()
    await self.loop.quiet()
    if there:
        self.away.rename(self.socket)


async def closes(self: Replay, socket: Socket, before: World) -> None:
    assert socket.ws is not None
    when = self.now() + CLOSING_S
    lost = before["seen"] == "over" or before["audio"] == NOBODY
    if lost and all(at > when + EDGE_S for at in self.due(before).values()):
        await self.loop.turn(when)
        if socket.open:
            raise Breach("a websocket without audio stays open")
        return
    closing = self.start(socket.ws.close())
    await self.until(closing.done, "the end of a websocket that its client closed")
    if socket.ws.close_code != OVER:
        raise Breach(f"a closed websocket was confirmed with {socket.ws.close_code}")
    socket.settled = True
    self.left_at = self.now()


@play("WebsocketCloses")
async def websocket_closes(
    self: Replay, before: World, after: World, client: str
) -> None:
    promoted = [seated(self, after["seat"])] if after["seat"] != NOBODY else []
    for passage in self.wanted("closing"):
        passage.go.set()
    await self.loop.quiet()
    for socket in [one for one in self.sockets if one.ws and not one.settled]:
        if socket.open:
            await closes(self, socket, before)
        self.left_at = socket.closed_at or self.left_at
    waiting = [one for one in self.sockets if one.pending]
    while waiting != promoted and (passages := self.wanted("audio")):
        if self.verdict(waiting[0].ask, before) in ("acts", "same"):
            await fails(self, passages[0])
        else:
            passages[0].go.set()
            await self.loop.quiet()
            self.was_lone = self.was_lone and not before["owner"]
        waiting = [one for one in self.sockets if one.pending]
    if waiting != promoted:
        raise Breach(f"{len(waiting)} websockets wait for the audio")
    if len(self.wanted("audio")) != len(waiting):
        raise Breach("the service does not open the audio of the websocket that waits")


def speaker(self: Replay, client: str) -> ClientWebSocketResponse:
    mine = [one for one in self.sockets if one.client == client and one.open]
    if not mine or mine[-1].ws is None:
        raise Gap("race: a websocket opens only with its audio")
    return mine[-1].ws


@play("EndOverTheWebsocket")
@play("EndOverTheWebsocketIsIgnored")
async def ends_over_the_websocket(
    self: Replay, before: World, after: World, client: str
) -> None:
    await speaker(self, before["seat"]).send_json({"type": "end"})


async def requests_the_end(self: Replay, before: World, ask: Ask) -> None:
    self.allows(ask, before)
    wanted = self.wanted("end")
    self.post(f"the {ask.kind}", ask.client, self.send(ask), ask)
    await self.loop.quiet()
    new = [passage for passage in self.wanted("end") if passage not in wanted]
    if [passage.held for passage in new] != [ask.kind == "end"]:
        raise Breach(f"{ask} brings the owner {new}")
    (self.requested,) = new


@play("EndByRequest")
async def ends_by_request(
    self: Replay, before: World, after: World, client: str
) -> None:
    look = self.belief.look
    assert look is not None and look.hold is not None
    ask = Ask("end", client, self.service_run, hold=look.hold)
    if self.random.random() < 0.5:
        ask = Ask("end", client, self.service_run, key=look.hold.by.key)
    await requests_the_end(self, before, ask)


@play("DeclineByRequest")
async def declines_by_request(
    self: Replay, before: World, after: World, client: str
) -> None:
    decliner = self.random.choice(NAMES) if client == NOBODY else client
    ask = Ask("decline", decliner, self.service_run)
    await requests_the_end(self, before, ask)


def request_gets(self: Replay, before: World, word: str) -> None:
    kind = "end" if before["asked"] == "an end" else "decline"
    self.word_comes(kind, word)
    if before["asked"] != "nothing" and word in ("ok", "unknown"):
        self.belief.standing.add("client")


async def request_goes(self: Replay, before: World, action: str) -> None:
    if self.requested is not None and not self.requested.go.is_set():
        await self.arrives(before, self.requested, action)


@play("RequestEndsTheCall")
async def request_ends_the_call(
    self: Replay, before: World, after: World, client: str
) -> None:
    await request_goes(self, before, "RequestEndsTheCall")
    await self.hangs_up()
    request_gets(self, before, self.word_of_owner())


@play("RequestHasNoEffect")
async def request_has_no_effect(
    self: Replay, before: World, after: World, client: str
) -> None:
    await request_goes(self, before, "RequestHasNoEffect")
    is_on = before["seen"] == "on" and before["phase"] != "Ended"
    for request in self.ends_at_phone(CALL) if is_on else ():
        self.replies(request, "failed", "no effect")
    await self.loop.quiet()
    request_gets(self, before, self.word_of_owner())


async def obeys_without_effect(self: Replay) -> None:
    for request in self.ends_at_phone(CALL):
        self.replies(request, "executed")
    self.end_stands_until = self.end_asked_at + companion.END_AGAIN
    await self.loop.quiet()


@play("RequestIsObeyedWithoutEffect")
async def request_is_obeyed_without_effect(
    self: Replay, before: World, after: World, client: str
) -> None:
    await request_goes(self, before, "RequestIsObeyedWithoutEffect")
    await obeys_without_effect(self)
    request_gets(self, before, self.word_of_owner())


@play("RequestGetsNoWord")
async def request_gets_no_word(
    self: Replay, before: World, after: World, client: str
) -> None:
    await request_goes(self, before, "RequestGetsNoWord")
    late = self.end_asked_at + companion.REPLY_TIMEOUT
    await self.passes(before, late, "RequestGetsNoWord")
    self.requests = [one for one in self.requests if one["type"] != "end"]
    request_gets(self, before, self.word_of_owner())


async def lapses(self: Replay, before: World, action: str, when: float) -> None:
    asks_already = before["phase"] == "Ended" and self.own_ends()
    await self.passes(before, when - EDGE_S, action)
    if self.own_ends() and not asks_already:
        raise Breach(f"{action}: the service asks too early")
    await self.passes(before, when + EDGE_S, action)


@play("NobodyCame")
async def nobody_came(self: Replay, before: World, after: World, client: str) -> None:
    await lapses(self, before, "NobodyCame", self.vacant_at + REOPEN_S)


@play("TimePasses")
async def time_passes(self: Replay, before: World, after: World, client: str) -> None:
    almost = self.limit(before) - EARLY_S
    if self.now() >= almost:
        raise Gap("time order: the time of the call is over already")
    await self.passes(before, almost, "TimePasses")


@play("TimeIsUp")
async def time_is_up(self: Replay, before: World, after: World, client: str) -> None:
    await lapses(self, before, "TimeIsUp", self.limit(before))


async def own_end_goes(self: Replay, before: World, action: str) -> None:
    ends = self.own_ends()
    if not ends:
        raise Breach("the service does not ask to end the call")
    await self.arrives(before, ends[0], action)


@play("EndWorks")
async def end_works(self: Replay, before: World, after: World, client: str) -> None:
    await own_end_goes(self, before, "EndWorks")
    await self.hangs_up()
    request_gets(self, before, self.word_of_owner())


@play("EndHasNoEffect")
async def end_has_no_effect(
    self: Replay, before: World, after: World, client: str
) -> None:
    await own_end_goes(self, before, "EndHasNoEffect")
    for request in self.ends_at_phone(CALL):
        self.replies(request, "failed", "no effect")


@play("EndStands")
async def end_stands(self: Replay, before: World, after: World, client: str) -> None:
    await own_end_goes(self, before, "EndStands")
    await obeys_without_effect(self)


@play("PhoneTookNothing")
async def phone_took_nothing(
    self: Replay, before: World, after: World, client: str
) -> None:
    ends = self.wanted("end") if self.rang == "ringing" else []
    passages = ends or self.wanted("audio")
    if not passages:
        raise Breach("the service asks nothing that shows whose call it is")
    with self.displaced(before, RELEASED):
        for passage in passages:
            passage.go.set()
        await self.loop.quiet()
    if self.asked_of_phone("end"):
        raise Breach("the owner asked the phone to end a call that nobody answered")
    request_gets(self, before, "not_held")


@play("PhoneSaysWhatItTook")
async def phone_says_what_it_took(
    self: Replay, before: World, after: World, client: str
) -> None:
    beside = [described(BESIDE, "ringing", NUMBER_BESIDE)] if self.beside else []
    if self.rang == "ended":
        self.phone.calls(*beside)
    else:
        own = described(CALL, self.rang, NUMBER, answered=self.took)
        self.phone.calls(own, *beside)


@play("OtherPartyEnds")
async def other_party_ends(
    self: Replay, before: World, after: World, client: str
) -> None:
    await self.is_over("remote")
    request_gets(self, before, self.word_of_owner())


@play("OwnerEnds")
async def owner_ends(self: Replay, before: World, after: World, client: str) -> None:
    if self.wanted("closing"):
        raise Gap("race: the audio of an earlier hold still closes")
    when = self.lone_at + owner_audio.UNATTENDED
    if when < self.end_stands_until:
        when += companion.END_AGAIN
    await self.passes(before, when + EDGE_S, "OwnerEnds")
    await self.hangs_up()
    request_gets(self, before, self.word_of_owner())


@play("EndIsTold")
async def end_is_told(self: Replay, before: World, after: World, client: str) -> None:
    for passage in self.wanted("event"):
        passage.go.set()
    await self.loop.quiet()
    for request in self.asked_of_phone("answer"):
        late = "executed" if self.random.random() < 0.3 else "failed"
        self.replies(request, late, "no such call" if late == "failed" else "")
        answers_get(self, "ended")


def forsaken(before: World) -> World:
    return before | {"seen": "over", "next": NOBODY}


async def answer_is_lost(self: Replay, before: World, action: str) -> None:
    if before["request"] != "none":
        for request in self.asked_of_phone("answer"):
            self.requests.remove(request)
        lost = self.asked_at + companion.REPLY_TIMEOUT + EDGE_S
        await self.passes(forsaken(before), lost, action)


@play("OwnerIsLost")
async def owner_is_lost(self: Replay, before: World, after: World, client: str) -> None:
    await request_goes(self, before, "OwnerIsLost")
    for post in self.posts:
        post.since = self.belief.ledger.rev
    self.socket.rename(self.away)
    self.gates.dialing = False
    for passage in self.gates.waiting:
        if passage.op in ("event", "dialing", "dialed"):
            passage.lost = True
            passage.go.set()
    for link in self.links:
        await link.close()
    self.links.clear()
    await self.loop.quiet()
    for passage in self.wanted("end"):
        passage.go.set()
    await self.loop.quiet()
    for kind in ("answer", "dial"):
        self.word_comes(kind, "unknown")
    request_gets(self, before, self.word_of_owner())
    await answer_is_lost(self, before, "OwnerIsLost")


@play("OwnerIsBack")
async def owner_is_back(self: Replay, before: World, after: World, client: str) -> None:
    self.away.rename(self.socket)
    back = before | {"owner": True}
    await self.passes(back, self.now() + 2 * RETRY_S, "OwnerIsBack")


@play("ServiceDies")
async def service_dies(self: Replay, before: World, after: World, client: str) -> None:
    await request_goes(self, before, "ServiceDies")
    if self.socket.exists():
        self.socket.rename(self.away)
    self.gates.dialing = False
    dying = self.start(self.die())
    await self.passes(forsaken(before), self.now() + 2 * STOP_S, "ServiceDies")
    if not dying.done():
        raise Breach("the service did not stop")
    self.links.clear()
    await answer_is_lost(self, before, "ServiceDies")


@play("ServiceStarts")
async def service_starts(
    self: Replay, before: World, after: World, client: str
) -> None:
    self.lives = -self.lives
    await self.serve()


@play("Deny")
async def denies(self: Replay, before: World, after: World, client: str) -> None:
    self.operate(lambda numbers: numbers.deny(NUMBER))


async def is_refused(self: Replay, before: World, ask: Ask) -> None:
    told = self.verdict(ask, before)
    if told in ("acts", "same"):
        raise Breach(f"the model refuses {ask}, and the contract says {told}")
    await self.stands(ask, told, before)


@play("AnswerIsRefused")
async def answer_is_refused(
    self: Replay, before: World, after: World, client: str
) -> Named | None:
    name = Named(client, self.key())
    ask = Ask("answer", client, self.service_run, key=name.key)
    if self.verdict(ask, before) != "acts":
        await is_refused(self, before, ask)
        return None
    if before["owner"] and not (before["taken"] or before["unsure"]):
        raise Breach("the model refuses an answer that nothing keeps from the phone")
    post = self.post("the answer to a call of the owner", client, self.send(ask), ask)
    post.word = "busy" if before["owner"] else "not_connected"
    return name


@play("ConnectIsRefused")
async def connect_is_refused(
    self: Replay, before: World, after: World, client: str
) -> None:
    known = [hold for hold in self.belief.holds if hold in self.belief.ledger.values]
    hold = self.random.choice([*known, None])
    await is_refused(self, before, Ask("open", client, self.service_run, hold=hold))


@play("TakeIsRefused")
async def take_is_refused(
    self: Replay, before: World, after: World, client: str
) -> None:
    ask = Ask("take", client, self.service_run, key=self.key())
    await is_refused(self, before, ask)


@play("EndRequestIsRefused")
async def end_request_is_refused(
    self: Replay, before: World, after: World, client: str
) -> None:
    known = [hold for hold in self.belief.holds if hold in self.belief.ledger.values]
    hold = self.random.choice([*known, None])
    await is_refused(self, before, Ask("end", client, self.service_run, hold=hold))


@play("DeclineIsRefused")
async def decline_is_refused(
    self: Replay, before: World, after: World, client: str
) -> None:
    await is_refused(self, before, Ask("decline", client, self.service_run))


def places(self: Replay, client: str, key: str) -> Coroutine[Any, Any, Reply]:
    return self.ask(client, "POST", "dials", {"number": NUMBER, "client_key": key})


@play("Dials")
async def dials(self: Replay, before: World, after: World, client: str) -> Named:
    self.gates.dialing, self.dialed_at = True, self.now()
    name = Named(client, self.key())
    self.post("the dial", client, places(self, client, name.key))
    if self.random.random() < 0.3:
        await self.loop.quiet()
        self.post("the same dial again", client, places(self, client, name.key))
    await self.until(
        lambda: len(self.asked_of_phone("dial")) == 1, "the dial at the phone"
    )
    (self.asked_to_dial,) = self.asked_of_phone("dial")
    self.dial_id = None
    return name


def phone_answers(self: Replay, outcome: str, **said: str) -> None:
    asked = self.asked_to_dial
    if asked in self.requests:
        self.requests.remove(asked)
        if self.now() < self.dialed_at + companion.DIAL_WAIT:
            self.phone.send(type="result", id=asked["id"], outcome=outcome, **said)


@play("PhoneDials")
async def phone_dials(self: Replay, before: World, after: World, client: str) -> None:
    phone_answers(self, "executed")
    self.tells("dialing")


@play("PhoneRefusesTheDial")
async def phone_refuses_the_dial(
    self: Replay, before: World, after: World, client: str
) -> None:
    phone_answers(self, "failed", reason="refused by Android")


@play("DialResultArrives")
async def dial_result_arrives(
    self: Replay, before: World, after: World, client: str
) -> None:
    waiting = self.wanted("dialing") + self.wanted("dialed")
    if not waiting:
        raise Breach("the owner said nothing of the dial")
    self.gates.dialing = False
    self.gates.says, self.dial_reason = self.random.choice(DIAL_REFUSALS)
    for passage in waiting:
        passage.go.set()
    await self.loop.quiet()
    self.gates.says = None
    self.word_comes("dial", "ok")


@play("DialResultNeverComes")
async def dial_result_never_comes(
    self: Replay, before: World, after: World, client: str
) -> None:
    gone = self.dialed_at + companion.DIAL_WAIT + EDGE_S
    await self.passes(before, gone, "DialResultNeverComes")
    self.gates.dialing = False
    self.word_comes("dial", "unknown")


async def events_are_told(self: Replay) -> None:
    await self.loop.quiet()
    for passage in self.wanted("event"):
        passage.go.set()
    await self.loop.quiet()


async def another_id_is_ended(self: Replay, before: World, action: str) -> None:
    await own_end_goes(self, before, action)
    for request in self.ends_at_phone(ANOTHER_ID):
        self.replies(request, "executed")
    self.phone.call(ANOTHER_ID, "ended", NUMBER, cause="host", ms=900)
    await events_are_told(self)


def under_another_id(self: Replay) -> dict[str, Any]:
    named = self.random.choice((None, self.asked_to_dial["request"]))
    return described(ANOTHER_ID, self.rang, NUMBER, dialed=True, request=named)


@play("AnotherIdComesFirst")
async def another_id_comes_first(
    self: Replay, before: World, after: World, client: str
) -> None:
    self.phone.send(type="call", **under_another_id(self))
    await self.loop.quiet()
    await another_id_is_ended(self, before, "AnotherIdComesFirst")
    self.rang = "ended"
    self.phone.calls()
    await events_are_told(self)


@play("AnotherIdReplacesTheCall")
async def another_id_replaces_the_call(
    self: Replay, before: World, after: World, client: str
) -> None:
    self.phone.calls(under_another_id(self))
    self.rang = "ended"
    await events_are_told(self)
    await another_id_is_ended(self, before, "AnotherIdReplacesTheCall")


@play("DialIsRefused")
async def dial_is_refused(
    self: Replay, before: World, after: World, client: str
) -> None:
    if client not in DIALERS:
        told = "dial_not_allowed"
    elif not before["owner"]:
        told = "not_connected"
    else:
        told = "busy"
    asked = list(self.requests)
    asking = {"a dial": places(self, client, self.key())}
    self.refused("a dial", (await self.together(asking))["a dial"], {told})
    if self.requests != asked:
        raise Breach("a refused dial reached the phone")


@play("DialIsRepeated")
async def dial_is_repeated(
    self: Replay, before: World, after: World, client: str
) -> None:
    assert self.belief.dialed is not None
    asked = list(self.requests)
    again = places(self, client, self.belief.dialed.key)
    got = await self.together({"the dial that was sent again": again})
    for what, reply in got.items():
        self.is_the_dial(what, reply, before)
    if self.requests != asked:
        raise Breach("a dial that was sent again reached the phone")
