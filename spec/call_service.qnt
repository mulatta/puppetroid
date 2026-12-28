module call_service {
  type Client = str
  type Rule = str

  const CLIENTS: Set[Client]
  const TAKERS: Set[Client]
  const DIALERS: Set[Client]
  const MAX_DROPS: int
  const LEFT_OUT: Set[Rule]

  pure val NOBODY: Client = "nobody"
  pure val DECLINER: Client = "a client that holds nothing"

  type Phase = Absent | Dialing | Ringing | Active | Ended
  type Dial = NotDialed | Sent | Placed | Failed | Unknown
  type Order = NotGiven | Given | Obeyed | Denied

  type World = {
    phase: Phase,
    taken: bool,
    allowed: bool,
    running: bool,
    owner: bool,
    drops: int,
    seen: str,
    request: str,
    holder: Client,
    timed: bool,
    late: bool,
    moved: bool,
    vacant: bool,
    ending: str,
    seat: Client,
    next: Client,
    audio: Client,
    unsure: bool,
    rivals: bool,
    intruded: bool,
    asked: str,
    asker: Client,
    standing: Client,
    usurped: bool,
    spared: bool,
    dial: Dial,
    dialer: Client,
    order: Order,
    sends: int,
    trespassed: bool,
    stale: bool,
    tail: bool,
  }

  var s: World

  pure def rule(name: Rule): bool = not(LEFT_OUT.contains(name))

  pure def trails(w: World): bool = w.tail or w.audio != NOBODY

  pure def left(w: World): World = {
    val on = w.seen == "on"
    {
      ...w,
      seat: if (on and w.next == w.holder) w.next else NOBODY,
      next: NOBODY,
      audio: NOBODY,
      tail: w.trails(),
      vacant: w.vacant or (on and w.timed),
      stale: false,
    }
  }

  pure def isAttended(w: World): bool =
    if (rule("only_audio_spares_the_wait")) w.audio != NOBODY else w.seat != NOBODY

  pure def isSpared(w: World): bool = w.audio == NOBODY and w.isAttended()

  pure def counted(w: World): World =
    {
      ...w,
      request: "none",
      timed: true,
      vacant: not(w.isAttended()),
      spared: w.spared or w.isSpared(),
    }

  pure def over(w: World): World =
    {
      ...w,
      seen: "over",
      timed: false,
      late: false,
      moved: false,
      vacant: false,
      ending: "no",
      request: "none",
    }

  pure def unasked(w: World): World = { ...w, asked: "nothing", asker: NOBODY }

  pure def stood(w: World): World =
    if (w.asked == "nothing") w
    else { ...w, standing: if (w.asked == "an end") w.asker else DECLINER }.unasked()

  pure def kept(w: World): str =
    if (w.standing != NOBODY and rule("an_end_is_the_calls")) "asking" else "no"

  pure def ended(w: World): World =
    { ...w, phase: Ended, audio: NOBODY, tail: w.trails(), standing: NOBODY }.unasked()

  pure def isLive(w: World): bool = w.phase != Absent and w.phase != Ended

  pure def isAnswered(w: World): bool = w.taken or w.unsure

  pure def isHeld(w: World): bool = w.seen == "on" and w.holder != NOBODY

  pure def isFree(w: World): bool = w.request == "none" and not(w.isAnswered())

  pure def isNobodys(w: World): bool = and {
    w.running,
    w.phase == Dialing or w.phase == Active,
    w.request == "none",
    w.seen == "over" or w.holder == NOBODY,
    w.dial != Sent,
    rule("a_call_that_nobody_holds_is_ended"),
  }

  pure def letGo(w: World): World =
    {
      ...w,
      request: "none",
      holder: NOBODY,
      timed: false,
      late: false,
      moved: false,
      vacant: false,
      ending: w.kept(),
      audio: NOBODY,
      tail: w.trails(),
      stale: w.stale or w.seat != NOBODY,
    }

  pure def ringsAgain(w: World): World =
    if (w.phase == Ringing and w.allowed) { ...w.letGo(), seen: "on" } else w

  pure val RINGS: World = {
    phase: Ringing,
    taken: false,
    allowed: true,
    running: true,
    owner: true,
    drops: 0,
    seen: "on",
    request: "none",
    holder: NOBODY,
    timed: false,
    late: false,
    moved: false,
    vacant: false,
    ending: "no",
    seat: NOBODY,
    next: NOBODY,
    audio: NOBODY,
    unsure: false,
    rivals: false,
    intruded: false,
    asked: "nothing",
    asker: NOBODY,
    standing: NOBODY,
    usurped: false,
    spared: false,
    dial: NotDialed,
    dialer: NOBODY,
    order: NotGiven,
    sends: 0,
    trespassed: false,
    stale: false,
    tail: false,
  }

  action init = s' = RINGS

  action free = s' = { ...RINGS, phase: Absent, seen: "over" }

  action either = any { init, free }

  def mayAnswer(c: Client): bool = and {
    s.owner,
    s.seen == "on",
    s.phase == Ringing,
    s.allowed,
    not(isEnding) or not(rule("an_ending_call_is_nobodys")),
    or {
      s.holder == NOBODY and s.isFree(),
      s.request == "sent" and s.holder != c and not(rule("first_answer_holds")),
    },
  }

  action answer(c: Client): bool = all {
    mayAnswer(c),
    s' = { ...s, holder: c, request: "sent", rivals: s.rivals or s.holder != NOBODY },
  }

  action phoneDecides: bool = all {
    s.request == "sent",
    s.phase == Ringing,
    s' = { ...s, request: "taken", taken: true },
  }

  action phoneRefuses: bool = all {
    s.request == "sent",
    s' = { ...s, request: "refused" },
  }

  action phoneSays: bool = any { phoneDecides, phoneRefuses }

  action resultArrives: bool = all {
    s.request == "taken" or s.request == "refused",
    s.owner,
    s' = if (s.request == "taken") s.counted() else s.letGo(),
  }

  action resultNeverComes: bool = all {
    s.request == "taken" or s.request == "refused",
    s.owner,
    s' = { ...s.counted(), unsure: true },
  }

  action becomesActive: bool = all {
    s.phase == Ringing,
    s' = { ...s, phase: Active },
  }

  action connect(c: Client): bool = all {
    s.running,
    s.seen == "on",
    s.holder == c,
    s.next == NOBODY,
    s' = if (s.seat == NOBODY) { ...s, seat: c } else { ...s, next: c },
  }

  def isEnding: bool = s.ending != "no" or s.asked != "nothing"

  def mayTake(c: Client): bool = and {
    s.running,
    s.seen == "on",
    s.phase == Active,
    s.timed or (s.holder == NOBODY and not(rule("take_needs_a_holder"))),
    s.holder != c,
    TAKERS.contains(c) or not(rule("take_needs_the_right")),
    not(isEnding) or not(rule("an_ending_call_is_nobodys")),
  }

  action take(c: Client): bool = all {
    mayTake(c),
    val old = s.seat != NOBODY and rule("take_closes_the_old_websocket")
    val waits = s.vacant and rule("take_keeps_the_wait")
    val cuts = old and rule("a_take_cuts_the_audio")
    s' = {
      ...s,
      holder: c,
      seat: if (s.seat == NOBODY) c else s.seat,
      next: if (old) c else s.next,
      audio: if (cuts) NOBODY else s.audio,
      tail: if (cuts) s.trails() else s.tail,
      vacant: waits,
      late: s.late and s.moved and rule("no_later_take_adds_time"),
      moved: true,
      usurped: s.usurped or not(TAKERS.contains(c)) or s.holder == NOBODY,
      spared: s.spared or (s.vacant and not(waits)),
      stale: s.stale or s.seat != NOBODY,
    },
  }

  action audioOpens: bool = all {
    s.seat != NOBODY,
    s.seen == "on",
    s.next == NOBODY,
    s.owner,
    s.holder == s.seat,
    s.audio == NOBODY,
    s.isLive(),
    not(s.isFree()),
    s' = { ...s, audio: s.seat, vacant: false },
  }

  action websocketCloses: bool = all {
    s.seat != NOBODY,
    s' = s.left(),
  }

  action replacedCloses: bool = all {
    s.next != NOBODY,
    websocketCloses,
  }

  action idleCloses: bool = all {
    s.seat != NOBODY,
    s.audio == NOBODY,
    websocketCloses,
  }

  action tailIsRead: bool = all {
    s.tail,
    s' = { ...s, tail: false },
  }

  action forsakenCloses: bool = all {
    s.seen == "over",
    rule("lost_owner_closes_the_audio"),
    websocketCloses,
  }

  def seatHolds: bool =
    s.seat == s.holder and (not(s.stale) or not(rule("a_websocket_ends_only_its_hold")))

  def mayEndOverTheWebsocket: bool = and {
    s.seat != NOBODY,
    s.seen == "on",
    seatHolds or not(rule("end_needs_the_hold")),
    s.ending == "no",
  }

  action endOverTheWebsocket: bool = all {
    mayEndOverTheWebsocket,
    s' = {
      ...s,
      ending: "asking",
      intruded: s.intruded or s.seat != s.holder or s.stale,
    },
  }

  def rings: bool = s.seen == "on" and s.holder == NOBODY and s.phase == Ringing and s.allowed

  def isAsked: bool = and {
    s.owner,
    s.seen == "on",
    answerIsKnown,
    s.asked == "nothing",
  }

  action endByRequest(c: Client): bool = all {
    isAsked,
    s.holder == c or (rings and not(rule("an_end_declines_nothing"))),
    s' = if (s.holder == c) { ...s, asked: "an end", asker: c }
      else { ...s, asked: "a decline", asker: c },
  }

  action declineByRequest(c: Client): bool = all {
    isAsked,
    rings,
    s' = { ...s, asked: "a decline" },
  }

  def endIsRefused: bool =
    s.phase == Ringing and s.isFree() and rule("a_held_end_declines_nothing")

  def requestIsRefused: bool = s.asked == "an end" and endIsRefused

  action requestEndsTheCall: bool = all {
    s.asked != "nothing",
    s.isLive(),
    not(requestIsRefused),
    s' = {
      ...s.ended(),
      intruded: or {
        s.intruded,
        s.asked == "an end" and s.holder != NOBODY and s.asker != s.holder,
        s.asked == "an end" and s.phase == Ringing and not(s.isAnswered()),
        s.asked == "a decline" and s.taken and s.isHeld(),
      },
    },
  }

  action requestHasNoEffect: bool = all {
    s.asked != "nothing",
    rule("a_refused_end_is_over"),
    s' = s.unasked(),
  }

  action requestStands: bool = all {
    s.owner,
    s.asked != "nothing",
    s' = { ...s.stood(), ending: if (rule("an_end_is_not_taken_back")) "asking" else s.ending },
  }

  action standingEndWorks: bool = all {
    s.standing != NOBODY,
    s.isLive(),
    s' = { ...s.ended(), intruded: s.intruded or (s.isHeld() and s.standing != s.holder) },
  }

  action requestIsDecided: bool = any { requestHasNoEffect, requestStands }

  action phoneSaysWhatItTook: bool = all {
    s.unsure,
    val counts = s.taken or s.phase == Active
    s' = {
      ...s,
      unsure: false,
      taken: counts,
      audio: if (counts) s.audio else NOBODY,
      tail: if (counts) s.tail else s.trails(),
    },
  }

  action nobodyCame: bool = all {
    s.vacant,
    s.ending == "no",
    s' = { ...s, ending: "asking" },
  }

  action timePasses: bool = all {
    s.timed,
    not(s.late),
    s' = { ...s, late: true },
  }

  action timeIsUp: bool = all {
    s.late,
    s.ending == "no",
    s' = { ...s, ending: "asking" },
  }

  def answerIsKnown: bool = s.request == "none" or not(rule("end_waits_for_the_answer"))

  def asks: bool = and {
    s.owner,
    s.isLive(),
    answerIsKnown,
    s.ending == "asking" or s.isNobodys(),
  }

  def isTheServicesToEnd: bool =
    asks and (not(endIsRefused) or s.holder == NOBODY)

  action endWorks: bool = all {
    isTheServicesToEnd,
    val declines = s.phase == Ringing and s.isFree() and s.standing == NOBODY
    s' = { ...s.ended(), intruded: s.intruded or declines },
  }

  action endStands: bool = all {
    isTheServicesToEnd,
    s.standing == NOBODY,
    s.isHeld(),
    s' = { ...s, standing: s.holder },
  }

  def opensAudio: bool = s.seat == s.holder and s.next == NOBODY and s.audio == NOBODY

  action phoneTookNothing: bool = all {
    s.owner,
    s.seen == "on",
    s.phase == Ringing or s.phase == Active,
    s.holder != NOBODY,
    s.isFree(),
    or {
      s.phase == Ringing and (s.ending == "asking" or s.asked == "an end"),
      opensAudio,
    },
    s' = s.letGo().unasked(),
  }

  action endHasNoEffect: bool = all {
    asks,
    s' = if (rule("asks_until_it_ends")) s else { ...s, ending: "gave up" },
  }

  action otherPartyEnds: bool = all {
    s.isLive(),
    s' = s.ended(),
  }

  action ownerEnds: bool = all {
    s.phase == Active,
    s.request == "none",
    s.audio == NOBODY,
    s' = s.ended(),
  }

  action endIsTold: bool = all {
    s.owner,
    s.phase == Ended,
    s.seen == "on",
    s' = s.over(),
  }

  action ownerIsLost: bool = all {
    s.owner,
    s.drops < MAX_DROPS,
    val w = {
      ...s,
      owner: false,
      drops: s.drops + 1,
      dial: if (s.dial == Sent) Unknown else s.dial,
      audio: if (rule("lost_owner_closes_the_audio")) NOBODY else s.audio,
      tail: s.tail and not(rule("lost_owner_drops_the_tail")),
    }
    s' = if (s.seen == "on") {
        ...w.over(),
        unsure: s.unsure or s.request != "none",
      }
      else w,
  }

  action ownerIsBack: bool = all {
    s.running,
    not(s.owner),
    s' = { ...s, owner: true }.stood().ringsAgain(),
  }

  action serviceDies: bool = all {
    s.running,
    s.drops < MAX_DROPS,
    s' = {
      ...s.over(),
      running: false,
      owner: false,
      drops: s.drops + 1,
      holder: NOBODY,
      seat: NOBODY,
      next: NOBODY,
      audio: NOBODY,
      tail: false,
      standing: NOBODY,
      unsure: s.unsure or s.request != "none",
      stale: false,
    },
  }

  pure def started(w: World): World = {
    val again = w.dial == Sent and not(rule("a_restart_sends_nothing_again"))
    {
      ...w.unasked(),
      running: true,
      dial: if (w.dial == Sent and not(again)) Unknown else w.dial,
      order: if (again) Given else w.order,
      sends: if (again) w.sends + 1 else w.sends,
    }
  }

  action serviceStarts: bool = all {
    not(s.running),
    s' = s.started(),
  }

  def mayDial(c: Client): bool = and {
    s.running,
    s.owner,
    s.seen == "over",
    s.phase == Absent,
    DIALERS.contains(c) or not(rule("dial_needs_the_right")),
    or {
      s.dial == NotDialed,
      s.dialer == c and s.dial != Sent and not(rule("one_dial_for_one_key")),
    },
  }

  action dial(c: Client): bool = all {
    mayDial(c),
    s' = {
      ...s,
      dial: Sent,
      dialer: c,
      order: Given,
      sends: s.sends + 1,
      trespassed: s.trespassed or not(DIALERS.contains(c)),
    },
  }

  action phoneDials: bool = all {
    s.order == Given,
    s.phase == Absent,
    s' = { ...s, order: Obeyed, phase: Dialing, taken: true },
  }

  action phoneRefusesTheDial: bool = all {
    s.order == Given,
    s' = { ...s, order: Denied },
  }

  def dialIsAwaited: bool = s.running and s.owner and s.dial == Sent

  pure def placed(w: World): World = {
    val heard = w.phase == Active
    val waits = not(rule("dialing_does_not_wait")) and w.phase == Dialing
    {
      ...w,
      dial: Placed,
      seen: "on",
      holder: if (rule("a_dialed_call_is_its_dialers")) w.dialer else NOBODY,
      timed: heard,
      vacant: (heard or waits) and not(w.isAttended()),
    }
  }

  action dialResultArrives: bool = all {
    dialIsAwaited,
    s.order == Obeyed or s.order == Denied,
    s' = if (s.order == Obeyed) s.placed() else { ...s, dial: Failed },
  }

  action dialResultNeverComes: bool = all {
    dialIsAwaited,
    s.order == Given,
    s' = { ...s, dial: if (rule("an_unanswered_dial_is_unknown")) Unknown else Failed },
  }

  action pickedUp: bool = all {
    s.phase == Dialing,
    val held = s.seen == "on" and s.holder != NOBODY
    s' = if (held) {
      ...s,
      phase: Active,
      timed: true,
      vacant: s.vacant or not(s.isAttended()),
      spared: s.spared or s.isSpared(),
    } else { ...s, phase: Active },
  }

  action deny: bool = all {
    s.allowed,
    s' = { ...s, allowed: false },
  }

  def serviceJudges: bool = s.running and (s.seen == "over" or s.phase != Ended)

  action answerIsRefused(c: Client): bool = all {
    serviceJudges,
    s.holder != c,
    not(mayAnswer(c)),
    s' = s,
  }

  action connectIsRefused(c: Client): bool = all {
    s.running,
    s.holder != c,
    s' = s,
  }

  action takeIsRefused(c: Client): bool = all {
    serviceJudges,
    s.holder != c,
    not(mayTake(c)),
    s' = s,
  }

  action endRequestIsRefused(c: Client): bool = all {
    serviceJudges,
    s.holder != c,
    s' = s,
  }

  action declineIsRefused(c: Client): bool = all {
    serviceJudges,
    not(rings),
    s' = s,
  }

  action endOverTheWebsocketIsIgnored: bool = all {
    s.seat != NOBODY,
    not(mayEndOverTheWebsocket),
    s' = s,
  }

  action dialIsRefused(c: Client): bool = all {
    s.running,
    or { not(DIALERS.contains(c)), not(s.owner), s.seen == "on", s.dial == Sent },
    s' = s,
  }

  action dialIsRepeated(c: Client): bool = all {
    s.running,
    s.dialer == c,
    s.dial == Placed or s.dial == Failed or s.dial == Unknown,
    rule("one_dial_for_one_key"),
    s' = s,
  }

  action step: bool = {
    nondet c = CLIENTS.oneOf()
    any {
      answer(c),
      phoneDecides,
      phoneRefuses,
      resultArrives,
      resultNeverComes,
      becomesActive,
      connect(c),
      take(c),
      audioOpens,
      websocketCloses,
      tailIsRead,
      endOverTheWebsocket,
      endByRequest(c),
      declineByRequest(c),
      requestEndsTheCall,
      requestHasNoEffect,
      requestStands,
      standingEndWorks,
      phoneSaysWhatItTook,
      nobodyCame,
      timePasses,
      timeIsUp,
      endWorks,
      endStands,
      phoneTookNothing,
      endHasNoEffect,
      otherPartyEnds,
      ownerEnds,
      endIsTold,
      ownerIsLost,
      ownerIsBack,
      serviceDies,
      serviceStarts,
      deny,
      dial(c),
      phoneDials,
      phoneRefusesTheDial,
      dialResultArrives,
      dialResultNeverComes,
      pickedUp,
    }
  }

  val oneHolder: bool = not(s.rivals)
  val onlyTheHolderHears: bool = s.audio != NOBODY implies s.audio == s.holder
  val noAudioWithoutTheOwner: bool = s.audio != NOBODY implies s.owner
  val noTailWithoutTheOwner: bool = s.tail implies s.owner
  val onlyWhoAnsweredEnds: bool = not(s.intruded)
  val anEndDeclinesNothing: bool = not(s.asked == "a decline" and s.asker != NOBODY)
  val noEndOvertakesItsAnswer: bool = s.asked == "an end" implies s.request == "none"
  val onlyWhoMayTakesAHeldCall: bool = not(s.usurped)
  val onlyAudioStopsTheWait: bool = not(s.spared)
  val aHeldCallIsServed: bool = and {
    s.timed implies s.holder != NOBODY,
    s.timed and s.seat == NOBODY implies s.vacant,
  }
  val oneSendForOneDial: bool = s.sends <= 1
  val onlyWhoMayDials: bool = not(s.trespassed)
  val aFailedDialPlacedNoCall: bool = s.dial == Failed implies s.phase == Absent
  val aDialedCallIsItsDialersFromTheStart: bool =
    s.seen == "on" and s.phase == Dialing implies s.holder == s.dialer
  val onlyAnAnsweredCallWaits: bool = s.vacant implies s.phase != Dialing

  temporal serviceAndOwnerGoOn = and {
    weakFair(phoneSays, s),
    weakFair(resultArrives, s),
    weakFair(replacedCloses, s),
    weakFair(idleCloses, s),
    weakFair(forsakenCloses, s),
    weakFair(nobodyCame, s),
    weakFair(requestIsDecided, s),
    weakFair(phoneTookNothing, s),
    strongFair(endWorks, s),
    weakFair(ownerEnds, s),
    weakFair(endIsTold, s),
  }

  val connected: bool = s.phase == Active

  temporal aConnectedCallGetsAudioOrEnds = serviceAndOwnerGoOn implies
    always((connected and s.audio == NOBODY) implies
      eventually(s.audio != NOBODY or s.phase == Ended))

  temporal timeGoesOn = weakFair(timePasses, s) and weakFair(timeIsUp, s)

  temporal everyConnectedCallEnds = (serviceAndOwnerGoOn and timeGoesOn) implies
    always(connected implies eventually(s.phase == Ended))

  temporal noCallIsKeptByAnEnd = serviceAndOwnerGoOn implies
    always((s.seen == "on" and s.isLive() and isEnding) implies eventually(not(isEnding) or s.phase == Ended))

  val reachedReplacement: bool = s.seat != NOBODY and s.next != NOBODY
  val reachedCallThatOutlivesTheOwner: bool =
    s.seen == "over" and s.owner and s.running and connected
  val reachedCallThatNobodyAnswered: bool =
    s.seen == "on" and s.phase == Active and s.holder == NOBODY and s.isFree()
  val reachedEndThatOutlivesItsHold: bool =
    s.seen == "on" and s.standing != NOBODY and s.holder == NOBODY and s.phase == Ringing
  val reachedDeclineThatOutlivesTheOwner: bool =
    s.drops == 1 and s.running and s.standing == DECLINER and rings
  val reachedLateDecline: bool =
    s.asked == "a decline" and s.phase == Active and not(s.isAnswered())
  val reachedDeclineOfTheOwnersCall: bool =
    s.asked == "a decline" and s.isLive() and s.isAnswered() and s.holder == NOBODY
  val reachedDecline: bool = s.asked == "a decline" and s.phase == Ringing and not(s.isAnswered())
  val reachedOldWebsocketOfTheHolder: bool = s.stale and s.seat == s.holder
  val reachedHoldThatThePhoneDidNotTake: bool = s.timed and s.phase == Active and s.isFree()
  val reachedTake: bool = s.next != NOBODY and s.next != s.seat
  val reachedTakeWithoutAudio: bool = s.moved and s.vacant and s.seat != NOBODY
  val reachedDeniedTalk: bool = not(s.allowed) and s.audio != NOBODY
  val reachedDialedTalk: bool = s.dial == Placed and s.phase == Active and s.audio == s.dialer
  val reachedDialedTake: bool = s.dial == Placed and s.moved and s.audio == s.holder
  val reachedEndBeforeTheResult: bool = s.dial == Sent and s.phase == Ended and s.running
  val reachedLateCall: bool = s.dial == Unknown and s.isLive() and s.drops == 0
  val reachedCallOfADeadService: bool = s.dial == Unknown and s.isLive() and s.owner and s.drops > 0
  val reachedRefusedDial: bool = s.dial == Failed
  val reachedCancelledDial: bool = s.dial == Placed and s.phase == Dialing and s.asked == "an end"
}

module call_service_as_coded {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set(),
  ).*
}
