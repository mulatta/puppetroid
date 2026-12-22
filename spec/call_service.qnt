module call_service {
  type Client = str
  type Rule = str

  const CLIENTS: Set[Client]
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
    { ...w, seen: "over", timed: false, vacant: false, ending: "no", request: "none" }

  pure def ended(w: World): World =
    { ...w, phase: "ended", audio: NOBODY, orphan: false, asked: "nothing" }

  pure def isAPersons(w: World): bool = not(w.taken) and not(w.unsure)

  pure def nobodyAnswered(w: World): bool = w.request == "none" and w.isAPersons()

  pure def letGo(w: World): World =
    { ...w, holder: NOBODY, timed: false, vacant: false, ending: "no", orphan: false }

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
  }

  action answer(c: Client): bool = all {
    s.owner,
    s.seen == "on",
    s.phase == "ringing",
    s.allowed,
    s.holder == NOBODY or (s.request == "sent" and s.holder != c and not(rule("first_answer_holds"))),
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

  action endOverTheWebsocket: bool = all {
    s.seat != NOBODY,
    s.seen == "on",
    s.seat == s.holder or not(rule("end_needs_the_hold")),
    s.ending == "no",
    s' = { ...s, ending: "asking", intruded: s.intruded or s.seat != s.holder },
  }

  action endByRequest(c: Client): bool = all {
    s.owner,
    s.seen == "on",
    answerIsKnown,
    s.asked == "nothing",
    s.holder == c or (s.holder == NOBODY and s.phase == "ringing" and s.allowed),
    s' = { ...s, asked: if (s.holder == c) "an end" else "a decline" },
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
      intruded: s.intruded or (s.phase == "active" and s.isAPersons()),
    },
  }

  action requestHasNoEffect: bool = all {
    s.asked != "nothing",
    val w = { ...s, asked: "nothing" }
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

  action timeIsUp: bool = all {
    s.timed,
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

  action step: bool = {
    nondet c = CLIENTS.oneOf()
    any {
      answer(c),
      phoneDecides,
      resultArrives,
      resultNeverComes,
      becomesActive,
      connect(c),
      audioOpens,
      websocketCloses,
      endOverTheWebsocket,
      endByRequest(c),
      requestEndsTheCall,
      requestHasNoEffect,
      phoneSaysWhoAnswered,
      nobodyCame,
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
  val onlyTheHolderHears: bool = s.audio != NOBODY implies s.audio == s.holder
  val onlyWhoAnsweredEnds: bool = not(s.intruded)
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
    weakFair(timeIsUp, s),
    strongFair(endWorks, s),
    weakFair(ownerEnds, s),
    weakFair(endIsTold, s),
  }

  val answered: bool = s.phase == "active" and s.taken

  temporal anAnsweredCallGetsAudioOrEnds = serviceAndOwnerGoOn implies
    always((answered and s.audio == NOBODY) implies
      eventually(s.audio != NOBODY or s.phase == "ended"))

  temporal everyAnsweredCallEnds = serviceAndOwnerGoOn implies
    always(answered implies eventually(s.phase == "ended"))

  val reachedReplacement: bool = s.seat != NOBODY and s.next != NOBODY
  val reachedOrphan: bool = s.orphan and s.owner and answered
  val reachedLateDecline: bool =
    s.asked == "a decline" and s.phase == "active" and s.isAPersons()
  val reachedAPersonsCallHeld: bool =
    s.timed and s.phase == "active" and s.nobodyAnswered()
  val reachedDeniedTalk: bool = not(s.allowed) and s.audio != NOBODY
}

module call_service_as_coded {
  import call_service(
    CLIENTS = Set("first", "second"),
    MAX_DROPS = 2,
    LEFT_OUT = Set(),
  ).*
}
