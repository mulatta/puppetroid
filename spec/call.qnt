module call {
  type Adapter = str
  type Rule = str

  const ADAPTERS: Set[Adapter]
  const MAX_CUTS: int
  const LEFT_OUT: Set[Rule]

  pure val NOBODY: Adapter = "nobody"

  type Dial =
    | NotAsked
    | Waits(Adapter)
    | Sent(Adapter)
    | Lost(Adapter)
    | Showed(Adapter)
    | Refused

  type Said = SaidNothing | SaidDialing | SaidActive

  type Companion = HasTheCall | LostTheCall

  type Listing = NotDue | Without | Ringing | On

  type End = NoEnd | AnyEnd | HeldEnd

  type World = {
    phase: str,
    outgoing: bool,
    taken: bool,
    pending: Adapter,
    request: str,
    holder: Adapter,
    claimant: Adapter,
    known: bool,
    link: str,
    audio: str,
    connected: Adapter,
    queued: bool,
    usb: bool,
    listing: Listing,
    cuts: int,
    ends: int,
    end: End,
    asked: bool,
    marked: bool,
    leaked: bool,
    strayed: bool,
    declined: bool,
    second: str,
    told: str,
    hold: bool,
    toldHold: str,
    overheard: bool,
    cut: bool,
    dial: Dial,
    sends: int,
    deaf: bool,
    beside: bool,
    phoneHasTheDial: bool,
    named: bool,
    stranger: bool,
    renamed: bool,
    unlisted: bool,
    said: Said,
    companion: Companion,
  }

  var s: World

  pure def rule(name: Rule): bool = not(LEFT_OUT.contains(name))

  pure def isOn(w: World): bool = not(Set("none", "ended").contains(w.phase))

  pure def talks(w: World): bool = w.isOn() and w.phase != "ringing"

  pure def isLost(w: World): bool = w.companion == LostTheCall

  pure def held(w: World): bool = w.phase == "active" and w.known and w.holder != NOBODY

  pure def isNobodys(w: World): bool = w.talks() and w.known and w.holder == NOBODY

  pure def isUnanswered(w: World): bool = w.phase == "ringing" and not(w.taken)

  pure def ourOwn(w: World): bool = w.taken or w.named

  pure def endTakes(w: World): bool = w.ourOwn() or rule("an_end_takes_every_call")

  pure def graceTakes(w: World): bool = and {
    not(w.isUnanswered()),
    w.ourOwn() or rule("grace_ends_every_call"),
    not(w.marked),
  }

  pure def seen(w: World): bool = w.usb and w.listing == NotDue

  pure def graceRuns(w: World): bool =
    not(w.usb) or (not(w.seen()) and rule("an_unread_link_is_down"))

  pure def isEndable(w: World): bool =
    if (w.isLost()) rule("the_companion_ends_a_lost_call")
    else if (w.graceRuns()) w.graceTakes()
    else if (w.known) w.endTakes()
    else w.seen() and not(w.unlisted)

  pure def closed(w: World): World = { ...w, connected: NOBODY, queued: false }

  pure def lost(w: World): World = { ...w.closed(), audio: "ended" }

  pure def ended(w: World): World = {
    ...w.lost(),
    phase: "ended",
    known: false,
    hold: false,
    toldHold: "no",
    pending: NOBODY,
    request: "none",
    ends: 0,
    end: NoEnd,
    asked: false,
  }

  pure def disowned(w: World): World = { ...w.closed(), holder: NOBODY, audio: "no audio yet" }

  pure def forgotten(w: World): World = {
    ...w.disowned(),
    known: false,
    pending: NOBODY,
    request: "none",
    ends: 0,
    end: NoEnd,
    asked: false,
  }

  pure def anotherTalks(w: World): bool = Set("dialing", "on").contains(w.second)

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
    toldHold: if (not(w.hold)) "no" else if (w.anotherTalks()) "explained" else "left",
  }

  pure def told(w: World): World = if (w.seen()) w.tellsAll() else w

  pure def secondIs(w: World, now: str): World =
    told({ ...w, second: now })

  pure def asker(d: Dial): Adapter = match d {
    | Waits(a) => a
    | Sent(a) => a
    | Lost(a) => a
    | _ => NOBODY
  }

  pure def names(d: Dial): bool =
    d.isSent() or (d.isUnknown() and not(rule("unknown_names_nothing")))

  pure def waits(d: Dial): bool = match d {
    | Waits(_) => true
    | _ => false
  }

  pure def isSent(d: Dial): bool = match d {
    | Sent(_) => true
    | _ => false
  }

  pure def isUnknown(d: Dial): bool = match d {
    | Lost(_) => true
    | _ => false
  }

  pure def withdrawn(d: Dial): Dial = if (d.waits()) NotAsked else d

  pure def unanswerable(d: Dial): Dial = match d {
    | Waits(_) => NotAsked
    | Sent(a) => Lost(a)
    | _ => d
  }

  pure def saysNow(w: World): World = {
    ...w,
    said: if (not(w.outgoing) or not(w.known)) w.said
      else if (not(w.named) and not(rule("an_unnamed_call_is_told"))) w.said
      else if (w.phase == "dialing" and rule("dialing_is_said_apart")) SaidDialing
      else if (w.isOn()) SaidActive
      else w.said,
  }

  pure def shows(w: World): World = {
    val a = if (w.named and w.dial.names()) w.dial.asker() else NOBODY
    {
      ...w.forgotten(),
      known: true,
      holder: a,
      dial: if (a != NOBODY) Showed(a) else w.dial,
      renamed: w.renamed or (a != NOBODY and w.dial.isUnknown()),
    }.saysNow()
  }

  action init = s' = {
    phase: "none",
    outgoing: false,
    taken: false,
    pending: NOBODY,
    request: "none",
    holder: NOBODY,
    claimant: "agent",
    known: false,
    link: "down",
    audio: "no audio yet",
    connected: NOBODY,
    queued: false,
    usb: true,
    listing: NotDue,
    cuts: 0,
    ends: 0,
    end: NoEnd,
    asked: false,
    marked: false,
    leaked: false,
    strayed: false,
    declined: false,
    second: "none",
    told: "none",
    hold: false,
    toldHold: "no",
    overheard: false,
    cut: false,
    dial: NotAsked,
    sends: 0,
    deaf: false,
    beside: false,
    phoneHasTheDial: false,
    named: false,
    stranger: false,
    renamed: false,
    unlisted: false,
    said: SaidNothing,
    companion: HasTheCall,
  }

  action rings: bool = all {
    s.phase == "none",
    s' = { ...s, phase: "ringing", dial: s.dial.withdrawn(), known: s.seen() },
  }

  action callGoesOutUnasked(toTheDialedNumber: bool): bool = all {
    s.phase == "none",
    val named = s.phoneHasTheDial and (toTheDialedNumber or not(rule("a_name_needs_the_number")))
    s' = {
      ...s,
      phase: "dialing",
      outgoing: true,
      named: named,
      stranger: named and not(toTheDialedNumber),
      dial: s.dial.withdrawn(),
    },
  }

  action callShows: bool = all {
    s.seen(),
    s.isOn(),
    not(s.known),
    not(s.isLost()),
    not(s.unlisted),
    s' = s.shows(),
  }

  def canDial(a: Adapter): bool = and {
    s.phase == "none",
    a == s.claimant,
    s.seen(),
    s.dial == NotAsked,
    s.sends == 0,
    not(s.anotherTalks()) or not(rule("one_call_at_a_time")),
  }

  pure def sentToThePhone(w: World, a: Adapter): World = {
    ...w,
    dial: Sent(a),
    sends: w.sends + 1,
    deaf: w.deaf or w.link == "down",
    beside: w.beside or w.anotherTalks(),
    phoneHasTheDial: true,
  }

  action dial(a: Adapter): bool = all {
    canDial(a),
    s' = if (rule("a_dial_waits_for_the_link")) { ...s, dial: Waits(a) } else s.sentToThePhone(a),
  }

  action linkIdleForTheDial: bool = all {
    s.dial.waits(),
    s' = { ...s, link: "silent" }.sentToThePhone(s.dial.asker()),
  }

  action dialWaitFails: bool = all {
    s.dial.waits(),
    s' = { ...s, dial: NotAsked },
  }

  action phonePlaces: bool = all {
    s.phoneHasTheDial,
    s.phase == "none",
    not(s.anotherTalks()) or not(rule("the_phone_dials_beside_no_call")),
    s' = {
      ...s,
      phoneHasTheDial: false,
      phase: "dialing",
      outgoing: true,
      named: true,
      beside: s.beside or s.anotherTalks(),
    },
  }

  action phoneDropsTheDial: bool = all {
    s.phoneHasTheDial,
    s' = { ...s, phoneHasTheDial: false },
  }

  action phoneRefusesTheDial: bool = all {
    s.phoneHasTheDial,
    s' = {
      ...s,
      phoneHasTheDial: false,
      dial: if (s.seen() and s.dial.isSent()) Refused else s.dial,
    },
  }

  action dialTimeIsUp: bool = all {
    s.dial.isSent(),
    s' = { ...s, dial: s.dial.unanswerable() },
  }

  action ownerDialsAgain: bool = all {
    not(rule("never_dials_again")),
    s.dial.isUnknown(),
    s.seen(),
    s' = s.sentToThePhone(s.dial.asker()),
  }

  action adapterSubscribesAgain: bool = all {
    s.claimant != NOBODY,
    s' = if (rule("a_dialed_call_is_listed")) { ...s, said: SaidNothing }.saysNow()
      else { ...s, said: SaidNothing },
  }

  action limitIsOver: bool = all {
    rule("a_dialed_call_has_limits"),
    s.outgoing,
    s.known,
    s.isOn(),
    s.audio != "ended",
    s' = s.lost(),
  }

  pure def withoutTheCompanion(w: World): World =
    { ...w, companion: LostTheCall, named: false, unlisted: false, cuts: w.cuts + 1 }

  action companionDies: bool = all {
    s.isOn(),
    not(s.isLost()),
    s.cuts < MAX_CUTS,
    s' = { ...s.withoutTheCompanion().withoutUsb(), cuts: s.cuts + 1 },
  }

  action androidTakesTheCall: bool = all {
    s.isOn(),
    not(s.isLost()),
    s.cuts < MAX_CUTS,
    val w = s.withoutTheCompanion()
    s' = if (s.seen()) w.forgotten() else w,
  }

  action androidGivesTheCallBack(whileItIsDisconnected: bool): bool = all {
    s.isLost(),
    s.isOn(),
    s' = {
      ...s,
      companion: HasTheCall,
      unlisted: whileItIsDisconnected and not(rule("a_call_that_ends_is_listed")),
      known: false,
      request: if (s.request == "none") "none" else "refused",
    },
  }

  action companionEndsALostCall: bool = all {
    rule("the_companion_ends_a_lost_call"),
    s.isLost(),
    s.isOn(),
    s' = s.ended(),
  }

  def canAnswer(a: Adapter): bool = and {
    s.phase == "ringing",
    s.known,
    s.holder == NOBODY,
    a == s.claimant,
    s.usb,
    s.pending == NOBODY,
    s.request == "none",
    not(s.anotherTalks()),
    not(s.dial.isSent()),
  }

  pure def sent(w: World, a: Adapter): World =
    { ...w, pending: NOBODY, holder: a, request: "sent" }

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
    s' = if (s.phase == "ringing" and not(s.isLost())) { ...s, request: "taken", taken: true }
      else { ...s, request: "refused" },
  }

  action phoneRefusesTheAnswer: bool = all {
    s.request == "sent",
    s' = { ...s, request: "refused" },
  }

  action resultArrives: bool = all {
    Set("taken", "refused").contains(s.request),
    s.listing == NotDue,
    val w = { ...s, request: "none" }
    s' = if (s.request == "taken" or not(rule("refusal_leaves_no_holder"))) w
      else w.disowned(),
  }

  action resultNeverComes: bool = all {
    s.request == "taken",
    s.listing == NotDue,
    s' = { ...s, request: "none" },
  }

  action adapterDies: bool = all {
    s.pending != NOBODY or s.dial.waits(),
    s' = if (s.dial.waits()) { ...s, dial: NotAsked } else { ...s, pending: NOBODY },
  }

  action becomesActive: bool = all {
    Set("ringing", "dialing").contains(s.phase),
    val w = { ...s, phase: "active", pending: NOBODY }
    s' = if (s.seen()) w.saysNow() else w,
  }

  action open(a: Adapter): bool = all {
    s.isOn(),
    s.known,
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
        { ...w.lost(), cut: s.cut or s.anotherTalks() }
      else w,
  }

  action secondCallBegins(by: str): bool = all {
    s.phase != "ended",
    s.second == "none",
    s' = { ...s, hold: s.phase == "active", pending: NOBODY, dial: s.dial.withdrawn() }.secondIs(by),
  }

  action secondCallIsPickedUp: bool = secondCallBegins("on")

  action secondCallIsDialed: bool = secondCallBegins("dialing")

  action dialedCallIsAnswered: bool = all {
    s.second == "dialing",
    s' = s.secondIs("on"),
  }

  action secondCallEnds: bool = all {
    s.anotherTalks(),
    s' = s.secondIs("over"),
  }

  action comesOffHold: bool = all {
    s.hold,
    not(s.anotherTalks()),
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
      overheard: s.overheard or (s.connected != NOBODY and s.anotherTalks()),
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
    s' = { ...s.lost(), cut: s.cut or s.anotherTalks() },
  }

  action unattendedIsOver: bool = all {
    or {
      s.held() and s.connected == NOBODY,
      s.isNobodys() and rule("a_call_that_nobody_holds_ends"),
    },
    s.audio != "ended",
    s' = s.lost(),
  }

  action linkStaysAway: bool = all {
    rule("lost_link_closes_the_audio"),
    not(s.seen()),
    s.holder != NOBODY,
    s.audio != "ended",
    s' = s.lost(),
  }

  action sendEnd(end: End): bool = all {
    s.isOn(),
    s.known,
    s.usb,
    s.endTakes(),
    s.ends == 0 or not(rule("ends_are_shared")),
    s' = {
      ...s,
      pending: NOBODY,
      ends: s.ends + 1,
      end: end,
      asked: not(rule("asks_again")),
    },
  }

  action ownerEnds: bool = all {
    s.audio == "ended",
    s.talks() or s.holder != NOBODY,
    not(s.asked),
    sendEnd(AnyEnd),
  }

  action adapterEnds: bool = all {
    s.claimant != NOBODY,
    s.ends <= 1,
    s.request == "none",
    sendEnd(AnyEnd),
  }

  action adapterEndsAHeldCall: bool = all {
    s.claimant != NOBODY,
    s.ends <= 1,
    s.request == "none" or not(rule("a_held_end_waits_for_the_answer")),
    or {
      s.phase != "ringing",
      s.holder != NOBODY and (s.listing == NotDue or not(rule("a_held_end_waits_for_the_list"))),
    },
    sendEnd(HeldEnd),
  }

  action adapterWithdrawsItsAnswer: bool = all {
    s.claimant != NOBODY,
    s.pending != NOBODY,
    s' = { ...s, pending: NOBODY },
  }

  action endWorks: bool = all {
    s.ends > 0,
    not(s.isLost()),
    s' = {
      ...s.ended(),
      declined: s.declined or (s.end == HeldEnd and s.isUnanswered() and s.request != "sent"),
    },
  }

  action endFails: bool = all {
    s.ends > 0,
    s' = { ...s, ends: s.ends - 1 },
  }

  action endHasNoEffect: bool = all {
    s.ends > 0,
    s' = { ...s, ends: s.ends - 1, marked: not(rule("grace_ends_what_an_end_left")) },
  }

  action otherPartyEnds: bool = all {
    s.isOn(),
    s' = s.ended(),
  }

  pure def withoutUsb(w: World): World = {
    ...w,
    usb: false,
    pending: NOBODY,
    listing: NotDue,
    cuts: w.cuts + 1,
    request: "none",
    dial: w.dial.unanswerable(),
    ends: 0,
    end: NoEnd,
    asked: false,
  }

  action usbDrops: bool = all {
    s.usb,
    s.cuts < MAX_CUTS,
    s' = s.withoutUsb(),
  }

  action ownerRestarts: bool = all {
    s.cuts < MAX_CUTS,
    s' = {
      ...s.withoutUsb().disowned(),
      known: false,
      dial: NotAsked,
      link: "down",
      told: "none",
      toldHold: "no",
      said: SaidNothing,
    },
  }

  action usbUp: bool = all {
    not(s.usb),
    s' = {
      ...s,
      usb: true,
      listing: if (not(s.isOn()) or s.isLost() or s.unlisted) Without else if (s.isUnanswered()) Ringing else On,
    },
  }

  action listArrives: bool = all {
    s.listing != NotDue,
    val w = { ...s, listing: NotDue }.tellsAll()
    s' = match s.listing {
      | Without => if (s.known) w.forgotten() else w
      | On => if (s.known) w.saysNow() else w.shows()
      | _ => if (s.request != "none" and rule("list_is_older_than_an_answer")) w
        else { ...w.disowned(), known: true }
    },
  }

  action graceIsOver: bool = all {
    s.graceRuns(),
    not(s.isLost()),
    s.isOn(),
    s.graceTakes(),
    s' = s.ended(),
  }

  action step: bool = {
    nondet a = ADAPTERS.oneOf()
    any {
      any {
        dial(a),
        linkIdleForTheDial,
        phonePlaces,
        callShows,
      },
      any {
        rings,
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
        callGoesOutUnasked(true),
        callGoesOutUnasked(false),
        dialWaitFails,
        phoneDropsTheDial,
        phoneRefusesTheDial,
        dialTimeIsUp,
        ownerDialsAgain,
        adapterSubscribesAgain,
        limitIsOver,
        companionDies,
        androidTakesTheCall,
        androidGivesTheCallBack(true),
        androidGivesTheCallBack(false),
        companionEndsALostCall,
        linkWaitFails,
        phoneRefusesTheAnswer,
        resultNeverComes,
        adapterDies,
        close,
        speak,
        reload(a),
        reload(NOBODY),
        linkUp,
        linkGoesSilent,
        linkDrops,
        secondCallIsPickedUp,
        secondCallIsDialed,
        dialedCallIsAnswered,
        secondCallEnds,
        comesOffHold,
        waitIsOver,
        unattendedIsOver,
        linkStaysAway,
        ownerEnds,
        adapterEnds,
        adapterEndsAHeldCall,
        adapterWithdrawsItsAnswer,
        endWorks,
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
  val aHeldEndDeclinesNothing: bool = not(s.declined)
  val everyCallCanBeEnded: bool = s.talks() implies s.isEndable()
  val noNameForAStranger: bool = not(s.stranger and s.holder != NOBODY)
  val unknownStaysUnknown: bool = not(s.renamed)
  val aSecondCallIsPrivate: bool = not(s.overheard)
  val aHeldCallOutlivesASecondOne: bool = not(s.cut)
  val oneEndAtATime: bool = s.ends <= 1
  val anAnswerHasItsHolder: bool = s.request != "none" implies s.holder != NOBODY
  val aReservationLeavesTheCallRinging: bool = s.pending != NOBODY implies and {
    s.phase == "ringing",
    s.seen(),
    not(s.anotherTalks()),
    s.holder == NOBODY,
    s.request == "none",
  }
  val noConnectionWithoutAudio: bool = s.audio == "ended" implies s.connected == NOBODY
  val oneDialForOneRequest: bool = s.sends <= 1
  val aDialHasTheLink: bool = not(s.deaf)
  val noDialIsSentBesideACall: bool = not(s.beside)
  val activeIsNotSaidEarly: bool = s.said == SaidActive implies s.phase != "dialing"
  val theAdapterKnowsEachOutgoingCall: bool =
    (s.outgoing and s.known and s.isOn()) implies s.said != SaidNothing

  temporal ownerAndPhoneGoOn = and {
    weakFair(phoneDecides, s),
    weakFair(resultArrives, s),
    weakFair(waitIsOver, s),
    weakFair(unattendedIsOver, s),
    weakFair(linkStaysAway, s),
    weakFair(ownerEnds, s),
    strongFair(endWorks, s),
    weakFair(secondCallEnds, s),
    weakFair(graceIsOver, s),
    weakFair(callShows, s),
    weakFair(limitIsOver, s),
    weakFair(companionEndsALostCall, s),
  }

  temporal noCallThatNothingEnds = ownerAndPhoneGoOn implies
    always((s.talks() and s.connected == NOBODY) implies
      eventually(s.connected != NOBODY or not(s.talks())))

  temporal noCallWithoutALink = ownerAndPhoneGoOn implies
    always((s.phase == "active" and s.link != "sounding") implies
      eventually(s.link == "sounding" or s.phase == "ended"))

  temporal noCallIsLeftOnHold = ownerAndPhoneGoOn implies
    always((s.phase == "active" and s.hold and not(s.anotherTalks())) implies
      eventually(not(s.hold) or s.phase == "ended"))

  temporal noRingWithoutAnEnd = ownerAndPhoneGoOn implies
    always(s.phase == "dialing" implies eventually(s.phase != "dialing"))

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
  val reachedRestartInACall: bool = s.isNobodys() and s.taken and s.cuts > 0
  val reachedCallThatNobodyAnswered: bool =
    s.isNobodys() and not(s.outgoing) and not(s.taken) and s.ends > 0
  val reachedOutgoingCallWithoutARequest: bool = s.isNobodys() and s.outgoing and not(s.named)
  val reachedRequestOnAnotherCall: bool = s.named and s.phoneHasTheDial and s.holder != NOBODY
  val reachedHeldCallBesideASecondOne: bool = held(s) and s.second == "on"
  val reachedHeldCallBesideADialedOne: bool = held(s) and s.toldHold == "explained" and s.second == "dialing"
  val reachedCallLeftOnHold: bool = held(s) and s.leftOnHold() and s.link == "sounding"
  val reachedSecondCallInABreak: bool = held(s) and s.second == "on" and s.told != "on"
  val reachedListDuringAnAnswer: bool = s.listing == Ringing and s.request == "taken"
  val reachedDialThatWaits: bool = s.dial.waits() and s.link == "down"
  val reachedDialedCallThatRings: bool = s.phase == "dialing" and s.holder != NOBODY and s.said == SaidDialing
  val reachedDialedConversation: bool =
    s.named and s.link == "sounding" and held(s) and s.connected != NOBODY
  val reachedRefusedDial: bool = s.dial == Refused
  val reachedUnknownDial: bool = s.dial.isUnknown() and s.phase == "none" and not(s.phoneHasTheDial)
  val reachedCallAfterAnUnknownDial: bool = s.dial.isUnknown() and s.named and s.isOn() and s.seen()
  val reachedDialedCallOfTheLastOwner: bool = s.isNobodys() and s.named and s.dial == NotAsked
  val reachedRingThatTheOwnerEnds: bool = s.phase == "dialing" and s.audio == "ended" and s.ends > 0
  val reachedCallThatTheCompanionLost: bool = s.isLost() and s.seen() and s.phase == "active"
  val reachedCallThatCameBack: bool = s.cuts > 0 and not(s.isLost()) and s.isNobodys() and s.outgoing and not(s.named)
  val reachedHeldEndOfARingingCall: bool = s.end == HeldEnd and s.phase == "ringing"
}

module call_as_coded {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set(),
  ).*
}

module call_with_one_break {
  import call(
    ADAPTERS = Set("agent"),
    MAX_CUTS = 1,
    LEFT_OUT = Set(),
  ).*
}
