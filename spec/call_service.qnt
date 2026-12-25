module call_service {
  type Client = str
  type Rule = str

  const CLIENTS: Set[Client]
  const TAKERS: Set[Client]
  const MAX_DROPS: int
  const LEFT_OUT: Set[Rule]

  pure val NOBODY: Client = "nobody"

  type World = {
    phase: str,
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
    orphan: bool,
    seat: Client,
    next: Client,
    audio: Client,
    unsure: bool,
    rivals: bool,
    intruded: bool,
    asked: str,
    asker: Client,
    usurped: bool,
    spared: bool,
  }

  var s: World

  pure def rule(name: Rule): bool = not(LEFT_OUT.contains(name))

  pure def left(w: World): World = {
    val on = w.seen == "on"
    {
      ...w,
      seat: if (on and w.next == w.holder) w.next else NOBODY,
      next: NOBODY,
      audio: NOBODY,
      vacant: w.vacant or (on and w.timed),
    }
  }

  pure def counted(w: World): World =
    { ...w, request: "none", timed: true, vacant: w.seat == NOBODY }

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

  pure def ended(w: World): World =
    { ...w, phase: "ended", audio: NOBODY, orphan: false }.unasked()

  pure def isAPersons(w: World): bool = not(w.taken) and not(w.unsure)

  pure def nobodyAnswered(w: World): bool = w.request == "none" and w.isAPersons()

  pure def letGo(w: World): World =
    {
      ...w,
      holder: NOBODY,
      timed: false,
      late: false,
      moved: false,
      vacant: false,
      ending: "no",
      orphan: false,
    }

  pure def ringsAgain(w: World): World =
    if (w.phase == "ringing" and w.allowed and not(w.orphan) and w.seat == NOBODY)
      { ...w, seen: "on", holder: NOBODY }
    else w

  action init = s' = {
    phase: "ringing",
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
    orphan: false,
    seat: NOBODY,
    next: NOBODY,
    audio: NOBODY,
    unsure: false,
    rivals: false,
    intruded: false,
    asked: "nothing",
    asker: NOBODY,
    usurped: false,
    spared: false,
  }

  def mayAnswer(c: Client): bool = and {
    s.owner,
    s.seen == "on",
    s.phase == "ringing",
    s.allowed,
    or {
      s.holder == NOBODY and s.nobodyAnswered(),
      s.request == "sent" and s.holder != c and not(rule("first_answer_holds")),
    },
  }

  action answer(c: Client): bool = all {
    mayAnswer(c),
    s' = { ...s, holder: c, request: "sent", rivals: s.rivals or s.holder != NOBODY },
  }

  action phoneDecides: bool = all {
    s.request == "sent",
    s' = if (s.phase == "ringing") { ...s, request: "taken", taken: true }
      else { ...s, request: "refused" },
  }

  action resultArrives: bool = all {
    s.request == "taken" or s.request == "refused",
    s.owner,
    s' = if (s.request == "taken") s.counted()
      else { ...s, request: "none", holder: NOBODY, audio: NOBODY, ending: "no" },
  }

  action resultNeverComes: bool = all {
    s.request == "taken" or s.request == "refused",
    s.owner,
    s' = { ...s.counted(), unsure: true },
  }

  action becomesActive: bool = all {
    s.phase == "ringing",
    s' = { ...s, phase: "active" },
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
    s.phase == "active",
    s.timed or (s.holder == NOBODY and not(rule("take_needs_a_holder"))),
    s.holder != c,
    TAKERS.contains(c) or not(rule("take_needs_the_right")),
    not(isEnding) or not(rule("take_spares_an_ending_call")),
  }

  action take(c: Client): bool = all {
    mayTake(c),
    val old = s.seat != NOBODY and rule("take_closes_the_old_websocket")
    val waits = s.vacant and rule("take_keeps_the_wait")
    s' = {
      ...s,
      holder: c,
      seat: if (s.seat == NOBODY) c else s.seat,
      next: if (old) c else s.next,
      vacant: waits,
      late: s.late and s.moved and rule("no_later_take_adds_time"),
      moved: true,
      usurped: s.usurped or not(TAKERS.contains(c)) or s.holder == NOBODY,
      spared: s.spared or (s.vacant and not(waits)),
    },
  }

  action audioOpens: bool = all {
    s.seat != NOBODY,
    s.seen == "on",
    s.next == NOBODY,
    s.owner,
    s.holder == s.seat,
    s.audio == NOBODY,
    s.phase != "ended",
    not(s.nobodyAnswered()),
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

  action forsakenCloses: bool = all {
    s.seen == "over",
    rule("lost_owner_closes_the_audio"),
    websocketCloses,
  }

  def mayEndOverTheWebsocket: bool = and {
    s.seat != NOBODY,
    s.seen == "on",
    s.seat == s.holder or not(rule("end_needs_the_hold")),
    s.ending == "no",
  }

  action endOverTheWebsocket: bool = all {
    mayEndOverTheWebsocket,
    s' = { ...s, ending: "asking", intruded: s.intruded or s.seat != s.holder },
  }

  action endByRequest(c: Client): bool = all {
    s.owner,
    s.seen == "on",
    answerIsKnown,
    s.asked == "nothing",
    s.holder == c or (s.holder == NOBODY and s.phase == "ringing" and s.allowed),
    s' = if (s.holder == c) { ...s, asked: "an end", asker: c }
      else { ...s, asked: "a decline" },
  }

  def requestIsRefused: bool = or {
    s.asked == "a decline" and (s.phase == "active" or s.taken) and
      rule("decline_spares_an_answered_call"),
    s.asked == "an end" and s.nobodyAnswered() and rule("owner_spares_a_persons_call"),
  }

  action requestEndsTheCall: bool = all {
    s.asked != "nothing",
    s.phase != "ended",
    not(requestIsRefused),
    s' = {
      ...s.ended(),
      intruded: or {
        s.intruded,
        s.phase == "active" and s.isAPersons(),
        s.asked == "an end" and s.moved and s.asker != s.holder,
      },
    },
  }

  action requestHasNoEffect: bool = all {
    s.asked != "nothing",
    rule("an_end_without_effect_is_over"),
    val w = s.unasked()
    s' = if (requestIsRefused and s.asked == "an end") w.letGo() else w,
  }

  action phoneSaysWhoAnswered: bool = all {
    s.unsure,
    s' = { ...s, unsure: false, audio: if (s.taken) s.audio else NOBODY },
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

  def asks: bool =
    s.owner and s.phase != "ended" and answerIsKnown and (s.ending == "asking" or s.orphan)

  def endIsRefused: bool = s.nobodyAnswered() and rule("owner_spares_a_persons_call")

  action endWorks: bool = all {
    asks,
    not(endIsRefused),
    s' = { ...s.ended(), intruded: s.intruded or s.isAPersons() },
  }

  action ownerRefusesTheEnd: bool = all {
    asks,
    endIsRefused,
    s' = s.letGo().ringsAgain(),
  }

  action endHasNoEffect: bool = all {
    asks,
    not(endIsRefused),
    s' = if (rule("asks_until_it_ends")) s else { ...s, ending: "gave up", orphan: false },
  }

  action otherPartyEnds: bool = all {
    s.phase != "ended",
    s' = s.ended(),
  }

  action ownerEnds: bool = all {
    s.phase == "active",
    s.taken,
    s.audio == NOBODY,
    s' = s.ended(),
  }

  action endIsTold: bool = all {
    s.owner,
    s.phase == "ended",
    s.seen == "on",
    s' = s.over(),
  }

  action ownerIsLost: bool = all {
    s.owner,
    s.drops < MAX_DROPS,
    val w = { ...s, owner: false, drops: s.drops + 1 }
    s' = if (s.seen == "on") {
        ...w.over(),
        orphan: s.holder != NOBODY,
        unsure: s.unsure or s.request != "none",
      }
      else w,
  }

  action ownerIsBack: bool = all {
    s.running,
    not(s.owner),
    s' = { ...s, owner: true }.ringsAgain(),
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
      orphan: false,
      seat: NOBODY,
      next: NOBODY,
      audio: NOBODY,
      unsure: s.unsure or s.request != "none",
    },
  }

  action serviceStarts: bool = all {
    not(s.running),
    s' = { ...s, running: true },
  }

  action deny: bool = all {
    s.allowed,
    s' = { ...s, allowed: false },
  }

  def serviceJudges: bool = s.running and (s.seen == "over" or s.phase != "ended")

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
    not(s.seen == "on" and s.holder == NOBODY and s.phase == "ringing" and s.allowed),
    s' = s,
  }

  action endOverTheWebsocketIsIgnored: bool = all {
    s.seat != NOBODY,
    not(mayEndOverTheWebsocket),
    s' = s,
  }

  action step: bool = {
    nondet c = CLIENTS.oneOf()
    any {
      answer(c),
      phoneDecides,
      resultArrives,
      resultNeverComes,
      becomesActive,
      connect(c),
      take(c),
      audioOpens,
      websocketCloses,
      endOverTheWebsocket,
      endByRequest(c),
      requestEndsTheCall,
      requestHasNoEffect,
      phoneSaysWhoAnswered,
      nobodyCame,
      timePasses,
      timeIsUp,
      endWorks,
      ownerRefusesTheEnd,
      endHasNoEffect,
      otherPartyEnds,
      ownerEnds,
      endIsTold,
      ownerIsLost,
      ownerIsBack,
      serviceDies,
      serviceStarts,
      deny,
    }
  }

  val oneHolder: bool = not(s.rivals)
  val onlyTheHolderHears: bool =
    s.audio != NOBODY implies s.holder != NOBODY and (s.audio == s.holder or s.next == s.holder)
  val onlyWhoAnsweredEnds: bool = not(s.intruded)
  val onlyWhoMayTakesAHeldCall: bool = not(s.usurped)
  val onlyAudioStopsTheWait: bool = not(s.spared)
  val aHeldCallIsServed: bool = and {
    s.timed implies s.holder != NOBODY,
    s.timed and s.seat == NOBODY implies s.vacant,
  }

  temporal serviceAndOwnerGoOn = and {
    weakFair(phoneDecides, s),
    weakFair(resultArrives, s),
    weakFair(replacedCloses, s),
    weakFair(idleCloses, s),
    weakFair(forsakenCloses, s),
    weakFair(nobodyCame, s),
    weakFair(requestHasNoEffect, s),
    strongFair(endWorks, s),
    weakFair(ownerEnds, s),
    weakFair(endIsTold, s),
  }

  val answered: bool = s.phase == "active" and s.taken

  temporal anAnsweredCallGetsAudioOrEnds = serviceAndOwnerGoOn implies
    always((answered and s.audio == NOBODY) implies
      eventually(s.audio != NOBODY or s.phase == "ended"))

  temporal timeGoesOn = weakFair(timePasses, s) and weakFair(timeIsUp, s)

  temporal everyAnsweredCallEnds = (serviceAndOwnerGoOn and timeGoesOn) implies
    always(answered implies eventually(s.phase == "ended"))

  temporal noEndKeepsACallFromBeingTaken = serviceAndOwnerGoOn implies
    always((answered and isEnding) implies eventually(not(isEnding) or s.phase == "ended"))

  val reachedReplacement: bool = s.seat != NOBODY and s.next != NOBODY
  val reachedOrphan: bool = s.orphan and s.owner and answered
  val reachedLateDecline: bool =
    s.asked == "a decline" and s.phase == "active" and s.isAPersons()
  val reachedAPersonsCallHeld: bool =
    s.timed and s.phase == "active" and s.nobodyAnswered()
  val reachedTake: bool = s.next != NOBODY and s.next != s.seat
  val reachedTakeWithoutAudio: bool = s.moved and s.vacant and s.seat != NOBODY
  val reachedDeniedTalk: bool = not(s.allowed) and s.audio != NOBODY
}

module call_service_as_coded {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set(),
  ).*
}
