module call {
  type Adapter = str
  type Rule = str

  const ADAPTERS: Set[Adapter]
  const MAX_CUTS: int
  const LEFT_OUT: Set[Rule]

  pure val NOBODY: Adapter = "nobody"

  type World = {
    phase: str,
    taken: bool,
    pending: Adapter,
    request: str,
    heard: bool,
    holder: Adapter,
    claimant: Adapter,
    counted: bool,
    unsure: bool,
    link: str,
    audio: str,
    connected: Adapter,
    queued: bool,
    usb: bool,
    listing: str,
    cuts: int,
    ends: int,
    declining: bool,
    asked: bool,
    marked: bool,
    leaked: bool,
    strayed: bool,
    intruded: bool,
    second: str,
    told: str,
    hold: bool,
    toldHold: str,
    overheard: bool,
    cut: bool,
  }

  var s: World

  pure def rule(name: Rule): bool = not(LEFT_OUT.contains(name))

  pure def held(w: World): bool = and {
    w.phase == "active",
    if (rule("refusal_leaves_no_holder")) w.counted else w.holder != NOBODY,
  }

  pure def closed(w: World): World = { ...w, connected: NOBODY, queued: false }

  pure def lost(w: World): World = { ...w.closed(), audio: "ended" }

  pure def ended(w: World): World =
    { ...w.lost(), phase: "ended", hold: false, toldHold: "no", pending: NOBODY, request: "none", ends: 0, declining: false, asked: false }

  pure def disowned(w: World): World = {
    ...w.closed(),
    holder: NOBODY,
    counted: false,
    unsure: w.unsure and w.ends > 0,
    audio: "no audio yet",
  }

  pure def isAPersons(w: World): bool = not(w.taken) and not(w.unsure)

  pure def unanswered(w: World): bool = w.holder == NOBODY and not(w.counted)

  pure def seen(w: World): bool = w.usb and w.listing == "none"

  pure def aPersonTalks(w: World): bool = Set("dialing", "on").contains(w.second)

  pure def paused(w: World): bool = or {
    w.told == "on" and rule("second_call_pauses"),
    w.told == "dialing" and rule("dialing_is_reported"),
    not(w.seen()) and rule("lost_link_pauses"),
  }

  pure def leftOnHold(w: World): bool =
    w.seen() and w.toldHold == "left" and rule("a_hold_has_a_clock")

  pure def carries(w: World): bool = not(w.paused()) and w.toldHold == "no"

  pure def tellsAll(w: World): World = {
    ...w,
    told: w.second,
    toldHold: if (not(w.hold)) "no" else if (w.aPersonTalks()) "explained" else "left",
  }

  pure def told(w: World): World = if (w.seen()) w.tellsAll() else w

  pure def secondIs(w: World, now: str): World =
    told({ ...w, second: now })

  pure def spared(w: World): bool = w.declining and (w.phase == "active" or w.taken)

  action init = s' = {
    phase: "ringing",
    taken: false,
    pending: NOBODY,
    request: "none",
    heard: true,
    holder: NOBODY,
    claimant: "agent",
    counted: false,
    unsure: false,
    link: "down",
    audio: "no audio yet",
    connected: NOBODY,
    queued: false,
    usb: true,
    listing: "none",
    cuts: 0,
    ends: 0,
    declining: false,
    asked: false,
    marked: false,
    leaked: false,
    strayed: false,
    intruded: false,
    second: "none",
    told: "none",
    hold: false,
    toldHold: "no",
    overheard: false,
    cut: false,
  }

  def canAnswer(a: Adapter): bool = and {
    s.phase == "ringing",
    s.unanswered(),
    a == s.claimant,
    s.usb,
    s.pending == NOBODY,
    s.request == "none",
    not(s.aPersonTalks()),
  }

  pure def sent(w: World, a: Adapter): World =
    { ...w, pending: NOBODY, holder: a, request: "sent", heard: true }

  action answerWithoutAudio(a: Adapter): bool = all {
    canAnswer(a),
    s' = s.sent(a),
  }

  action answer(a: Adapter): bool = all {
    canAnswer(a),
    s.seen(),
    s' = { ...s, pending: a },
  }

  action linkIdle: bool = all {
    s.pending != NOBODY,
    s' = { ...s.sent(s.pending), link: "silent" },
  }

  action linkWaitFails: bool = all {
    s.pending != NOBODY,
    s' = { ...s, pending: NOBODY },
  }

  action phoneDecides: bool = all {
    s.request == "sent",
    s' = if (s.phase == "ringing") { ...s, request: "taken", taken: true }
      else { ...s, request: "refused" },
  }

  action resultArrives: bool = all {
    Set("taken", "refused").contains(s.request),
    s.listing == "none",
    val w = { ...s, request: "none" }
    s' = if (not(s.heard)) w
      else if (s.request == "taken") { ...w, counted: true }
      else if (s.counted or not(rule("refusal_leaves_no_holder"))) w
      else w.disowned(),
  }

  action resultNeverComes: bool = all {
    Set("taken", "refused").contains(s.request),
    s.listing == "none",
    s' = { ...s, request: "none", counted: true, unsure: true },
  }

  action adapterDies: bool = all {
    s.pending != NOBODY or s.request != "none",
    s' = if (s.pending != NOBODY) { ...s, pending: NOBODY }
      else if (rule("answer_outlives_its_adapter")) s else { ...s, heard: false },
  }

  action becomesActive: bool = all {
    s.phase == "ringing",
    s' = { ...s, phase: "active", pending: NOBODY },
  }

  action open(a: Adapter): bool = all {
    s.phase != "ended",
    a == s.claimant,
    a == s.holder or not(rule("holder_only")),
    s.connected == NOBODY,
    s.audio != "ended",
    s.link != "down",
    s' = { ...s, connected: a },
  }

  action close: bool = all {
    s.connected != NOBODY,
    s' = s.closed(),
  }

  action speak: bool = all {
    s.connected != NOBODY,
    s.audio == "carrying",
    s' = { ...s, queued: true },
  }

  action reload(a: Adapter): bool = all {
    a != s.claimant,
    val w = { ...s, claimant: a }
    s' = if (rule("reload_drops_the_audio")) w.closed() else w,
  }

  action linkUp: bool = all {
    s.link == "down",
    s' = { ...s, link: "silent" },
  }

  action linkSounds: bool = all {
    s.link == "silent",
    s' = { ...s, link: "sounding" },
  }

  action linkGoesSilent: bool = all {
    s.link == "sounding",
    s' = { ...s, link: "silent" },
  }

  action linkDrops: bool = all {
    s.link != "down",
    val w = { ...s, link: "down" }
    s' = if (s.held() and (s.carries() or not(rule("a_paused_call_waits_for_the_link"))))
        { ...w.lost(), cut: s.cut or s.aPersonTalks() }
      else w,
  }

  action personTalksInASecondCall(by: str): bool = all {
    s.phase != "ended",
    s.second == "none",
    s' = { ...s, hold: s.phase == "active", pending: NOBODY }.secondIs(by),
  }

  action personPicksUpASecondCall: bool = personTalksInASecondCall("on")

  action personDialsASecondCall: bool = personTalksInASecondCall("dialing")

  action dialedCallIsAnswered: bool = all {
    s.second == "dialing",
    s' = s.secondIs("on"),
  }

  action secondCallEnds: bool = all {
    s.aPersonTalks(),
    s' = s.secondIs("over"),
  }

  action comesOffHold: bool = all {
    s.hold,
    not(s.aPersonTalks()),
    s' = told({ ...s, hold: false }),
  }

  action chunk: bool = all {
    s.held(),
    s.carries(),
    s.link == "sounding",
    s.audio != "ended",
    s' = {
      ...s,
      audio: "carrying",
      queued: false,
      leaked: s.leaked or not(Set(NOBODY, s.holder).contains(s.connected)),
      strayed: s.strayed or (s.queued and s.connected != s.claimant),
      intruded: s.intruded or (s.connected != NOBODY and s.isAPersons()),
      overheard: s.overheard or (s.connected != NOBODY and s.aPersonTalks()),
    },
  }

  action waitIsOver: bool = all {
    s.held(),
    s.audio != "ended",
    s.leftOnHold() or and {
      s.link != "sounding",
      s.carries() or not(rule("pause_stops_the_wait")),
      s.audio == "no audio yet" or rule("silence_is_a_loss"),
    },
    s' = { ...s.lost(), cut: s.cut or s.aPersonTalks() },
  }

  action unattendedIsOver: bool = all {
    s.held(),
    s.connected == NOBODY,
    s.audio != "ended",
    s' = s.lost(),
  }

  action linkStaysAway: bool = all {
    rule("lost_link_closes_the_audio"),
    not(s.seen()),
    s.holder != NOBODY or s.counted,
    s.audio != "ended",
    s' = s.lost(),
  }

  action sendEnd(declines: bool): bool = all {
    s.phase != "ended",
    s.usb,
    s.ends == 0 or not(rule("ends_are_shared")),
    s' = {
      ...s,
      pending: NOBODY,
      ends: s.ends + 1,
      declining: declines and rule("decline_spares_an_answered_call"),
      asked: not(rule("asks_again")),
    },
  }

  action ownerEnds: bool = all {
    s.held(),
    s.audio == "ended",
    not(s.asked),
    sendEnd(false),
  }

  action adapterEnds: bool = all {
    s.claimant != NOBODY,
    s.ends <= 1,
    s.holder == NOBODY or s.counted or not(rule("end_waits_for_who_answered")),
    s.phase == "ringing" or not(s.unanswered()) or not(rule("adapter_spares_a_person")),
    sendEnd(s.phase == "ringing" and s.unanswered()),
  }

  action adapterEndsIfHeld: bool = all {
    s.claimant != NOBODY,
    s.pending != NOBODY,
    s' = { ...s, pending: NOBODY },
  }

  action endWorks: bool = all {
    s.ends > 0,
    not(s.spared()),
    s' = {
      ...s.ended(),
      intruded: s.intruded or (s.phase == "active" and s.isAPersons()),
    },
  }

  action declineComesTooLate: bool = all {
    s.ends > 0,
    s.spared(),
    s' = { ...s, ends: s.ends - 1, declining: false },
  }

  action endFails: bool = all {
    s.ends > 0,
    s' = { ...s, ends: s.ends - 1, declining: false },
  }

  action endHasNoEffect: bool = all {
    s.ends > 0,
    not(s.spared()),
    s' = { ...s, ends: s.ends - 1, declining: false, marked: not(rule("grace_ends_what_an_end_left")) },
  }

  action otherPartyEnds: bool = all {
    s.phase != "ended",
    s' = s.ended(),
  }

  action usbDrops: bool = all {
    s.usb,
    s.cuts < MAX_CUTS,
    val waits = rule("lost_answer_waits_for_the_list") or s.request == "none"
    s' = {
      ...s,
      usb: false,
      pending: NOBODY,
      listing: "none",
      cuts: s.cuts + 1,
      request: "none",
      counted: s.counted or not(waits),
      ends: 0,
      declining: false,
      asked: false,
    },
  }

  action ownerRestarts: bool = all {
    s.cuts < MAX_CUTS,
    s' = {
      ...s.disowned(),
      usb: false,
      pending: NOBODY,
      listing: "none",
      cuts: s.cuts + 1,
      request: "none",
      link: "down",
      told: "none",
      toldHold: "no",
      ends: 0,
      declining: false,
      asked: false,
    },
  }

  action usbUp: bool = all {
    not(s.usb),
    s' = { ...s, usb: true, listing: if (s.taken) "taken" else "not taken" },
  }

  action listArrives: bool = all {
    s.listing != "none",
    val w = { ...s, listing: "none" }.tellsAll()
    s' = if (not(rule("list_says_who_answered"))) w
      else if (s.listing == "taken") { ...w, counted: true, unsure: false }
      else if (s.request != "none" and rule("list_is_older_than_an_answer")) w
      else w.disowned(),
  }

  action graceIsOver: bool = all {
    not(s.usb),
    s.taken,
    not(s.marked),
    s' = s.ended(),
  }

  action step: bool = {
    nondet a = ADAPTERS.oneOf()
    any {
      any {
        answer(a),
        answerWithoutAudio(a),
        linkIdle,
        phoneDecides,
        resultArrives,
        becomesActive,
        open(a),
        linkSounds,
        chunk,
      },
      any {
        linkWaitFails,
        resultNeverComes,
        adapterDies,
        close,
        speak,
        reload(a),
        reload(NOBODY),
        linkUp,
        linkGoesSilent,
        linkDrops,
        personPicksUpASecondCall,
        personDialsASecondCall,
        dialedCallIsAnswered,
        secondCallEnds,
        comesOffHold,
        waitIsOver,
        unattendedIsOver,
        linkStaysAway,
        ownerEnds,
        adapterEnds,
        adapterEndsIfHeld,
        endWorks,
        declineComesTooLate,
        endFails,
        endHasNoEffect,
        otherPartyEnds,
        usbDrops,
        ownerRestarts,
        usbUp,
        listArrives,
        graceIsOver,
      },
    }
  }

  val onlyTheHolderHears: bool = not(s.leaked)
  val onlyTheClaimantSpeaks: bool = not(s.strayed)
  val aPersonsCallIsLeftAlone: bool = not(s.intruded)
  val aSecondCallIsPrivate: bool = not(s.overheard)
  val aHeldCallOutlivesASecondOne: bool = not(s.cut)
  val oneEndAtATime: bool = s.ends <= 1
  val anAnswerHasItsHolder: bool = s.request != "none" implies s.holder != NOBODY
  val aReservationLeavesTheCallRinging: bool = s.pending != NOBODY implies and {
    s.phase == "ringing",
    s.seen(),
    not(s.aPersonTalks()),
    s.unanswered(),
    s.request == "none",
  }
  val noConnectionWithoutAudio: bool = s.audio == "ended" implies s.connected == NOBODY

  temporal ownerAndPhoneGoOn = and {
    weakFair(phoneDecides, s),
    weakFair(resultArrives, s),
    weakFair(waitIsOver, s),
    weakFair(unattendedIsOver, s),
    weakFair(linkStaysAway, s),
    weakFair(ownerEnds, s),
    strongFair(endWorks, s),
    weakFair(declineComesTooLate, s),
    weakFair(secondCallEnds, s),
    weakFair(listArrives, s),
    weakFair(graceIsOver, s),
  }

  val answered: bool = s.phase == "active" and s.taken

  temporal noCallWithoutALink = ownerAndPhoneGoOn implies
    always((answered and s.link != "sounding") implies
      eventually(s.link == "sounding" or s.phase == "ended"))

  temporal noCallIsLeftOnHold = ownerAndPhoneGoOn implies
    always((answered and s.hold and not(s.aPersonTalks())) implies
      eventually(not(s.hold) or s.phase == "ended"))

  temporal noCallWithoutAnAdapter = ownerAndPhoneGoOn implies
    always((answered and s.connected == NOBODY) implies
      eventually(s.connected != NOBODY or s.phase == "ended"))

  temporal noConnectionWithoutThePhone = ownerAndPhoneGoOn implies
    always((not(s.seen()) and s.connected != NOBODY) implies
      eventually(s.seen() or s.connected == NOBODY))

  val reachedAnswerThatWaits: bool = s.pending != NOBODY and s.link == "down"
  val reachedConversation: bool =
    s.link == "sounding" and held(s) and s.connected != NOBODY
  val reachedEndOverASecondLink: bool = and {
    s.phase == "active",
    s.audio == "ended",
    s.cuts > 0,
    s.ends > 0,
  }
  val reachedRestartInACall: bool = held(s) and s.holder == NOBODY
  val reachedLateDecline: bool = s.phase == "active" and s.declining and s.isAPersons()
  val reachedHeldCallBesideAPersons: bool = held(s) and s.second == "on"
  val reachedHeldCallBesideADialedOne: bool = held(s) and s.toldHold == "explained" and s.second == "dialing"
  val reachedCallLeftOnHold: bool = held(s) and s.leftOnHold() and s.link == "sounding"
  val reachedSecondCallInABreak: bool = held(s) and s.second == "on" and s.told != "on"
  val reachedListDuringAnAnswer: bool = s.listing == "not taken" and s.request == "taken"
}

module call_as_coded {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set(),
  ).*
}
