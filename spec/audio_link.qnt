module audio_link {
  type Slot = str
  type Phase = str
  type Rule = str

  const MAX_BREAKS: int
  const LEFT_OUT: Set[Rule]

  pure val SLOTS: Set[Slot] = Set("a", "b")
  pure val NOBODY: Slot = "nobody"

  type Dial = NoDial | DialWaits | DialWaitsUndeclared

  type World = {
    calls: Slot -> Phase,
    appsMode: bool,
    asked: Slot,
    dial: Dial,
    dialed: Slot,
    deaf: bool,
    undeclared: bool,
    usb: bool,
    wanted: bool,
    host: str,
    bond: bool,
    read: str,
    link: bool,
    silent: bool,
    finding: bool,
    breaks: int,
    uninvited: bool,
    unheard: bool,
    cut: bool,
    disturbed: bool,
    hasty: bool,
  }

  var s: World

  pure def rule(name: Rule): bool = not(LEFT_OUT.contains(name))

  pure def someCall(w: World, phases: Set[Phase]): bool =
    SLOTS.exists(c => phases.contains(w.calls.get(c)))

  pure def noCall(w: World): bool = SLOTS.forall(c => w.calls.get(c) == "none")

  pure def quiet(w: World): bool = w.noCall() and w.asked == NOBODY and w.dial == NoDial

  pure def waits(w: World): bool =
    SLOTS.exists(c => c == w.asked and w.calls.get(c) == "ringing") and not(w.someCall(Set("loose")))

  pure def dialWaits(w: World): bool = w.dial != NoDial

  pure val WITHOUT_A_HOLDER: Set[Phase] = Set("loose", "app")

  pure def explainsAHold(w: World): bool = or {
    w.someCall(Set("loose")),
    rule("app_calls_are_reported") and w.someCall(Set("app")),
    not(rule("the_mode_explains_no_hold")) and w.appsMode,
  }

  pure def seesAnAppsCall(w: World): bool =
    rule("app_calls_are_reported") and (w.someCall(Set("app")) or w.appsMode)

  pure def mayBeUp(w: World): bool = and {
    w.usb,
    not(w.seesAnAppsCall()) or not(rule("an_apps_call_takes_it_down")),
  }

  pure def isFree(w: World): bool = w.mayBeUp() and w.bond and w.read == "yes"

  pure def wants(w: World): bool = and {
    w.isFree(),
    or {
      rule("up_between_calls"),
      w.waits(),
      w.dialWaits(),
      w.someCall(Set("adapter", "held", "placed")),
    },
  }

  pure def ready(w: World): bool = w.usb and w.host == "works" and w.bond

  pure def mayBeReady(w: World): bool = and {
    w.usb,
    w.bond,
    w.read == "yes",
    w.host == "works" or rule("an_answer_waits_for_the_host"),
  }

  pure def anAppsCallIsOnTheHost(w: World): bool =
    w.link and w.someCall(Set("app"))

  pure def heard(w: World): bool =
    w.link and w.host == "works" and w.someCall(Set("adapter"))

  pure def isConnected(w: World, c: Slot): bool =
    Set("adapter", "held", "loose").contains(w.calls.get(c))

  pure def isSettled(w: World, c: Slot): bool = or {
    not(w.isConnected(c)),
    w.heard(),
    w.someCall(Set("app")),
  }

  pure def countsAsHeard(w: World): bool = or {
    w.heard(),
    not(rule("a_hold_is_silence")) and w.link and w.host == "works" and w.someCall(Set("held")),
  }

  pure def moved(w: World, c: Slot, phase: Phase): World = {
    val calls = w.calls.set(c, phase)
    {
      ...w,
      calls: calls,
      dialed: if (phase == "none" and w.dialed == c) NOBODY else w.dialed,
      appsMode: if (Set("app", "loose", "adapter", "placed").contains(phase)) phase == "app"
        else w.appsMode and SLOTS.exists(k => Set("app", "held").contains(calls.get(k))),
    }
  }

  pure def placed(w: World, c: Slot): World = {
    ...w.moved(c, "placed"),
    dial: NoDial,
    dialed: c,
    deaf: w.deaf or not(w.link),
    undeclared: w.undeclared or w.dial == DialWaitsUndeclared,
  }

  pure def onHold(w: World): World =
    { ...w, calls: w.calls.keys().mapBy(c =>
      if (w.calls.get(c) == "adapter") "held" else w.calls.get(c)) }

  pure def answered(w: World, c: Slot): World = {
    ...w.moved(c, if (w.someCall(WITHOUT_A_HOLDER)) "held" else "adapter"),
    asked: NOBODY,
    unheard: w.unheard or not(w.link),
  }

  action init = s' = {
    calls: SLOTS.mapBy(_ => "none"),
    appsMode: false,
    asked: NOBODY,
    dial: NoDial,
    dialed: NOBODY,
    deaf: false,
    undeclared: false,
    usb: true,
    wanted: false,
    host: "works",
    bond: false,
    read: "never",
    link: false,
    silent: false,
    finding: false,
    breaks: 0,
    uninvited: false,
    unheard: false,
    cut: false,
    disturbed: false,
    hasty: false,
  }

  action breaks(broken: World): bool = all {
    s.breaks < MAX_BREAKS,
    s' = { ...broken, breaks: s.breaks + 1 },
  }

  action rings(c: Slot): bool = all {
    s.calls.get(c) == "none",
    s' = s.moved(c, "ringing"),
  }

  action callGoesOutUnasked(c: Slot): bool = all {
    s.calls.get(c) == "none",
    s' = s.onHold().moved(c, "loose"),
  }

  action callIsPickedUpUnasked(c: Slot): bool = all {
    s.calls.get(c) == "ringing",
    s' = s.onHold().moved(c, "loose"),
  }

  action anAppsCallBegins(c: Slot): bool = all {
    s.calls.get(c) == "none",
    s' = s.onHold().moved(c, "app"),
  }

  action callEnds(c: Slot): bool = all {
    s.calls.get(c) != "none",
    s' = s.moved(c, "none"),
  }

  action phoneResumes(c: Slot): bool = all {
    s.calls.get(c) == "held",
    not(s.someCall(WITHOUT_A_HOLDER)),
    s' = s.moved(c, "adapter"),
  }

  action adapterAsks(c: Slot): bool = all {
    s.usb,
    s.calls.get(c) == "ringing",
    s.asked == NOBODY,
    s.dial == NoDial,
    not(s.someCall(Set("adapter", "held", "loose", "placed"))),
    s' = if (rule("answer_waits")) { ...s, asked: c } else s.answered(c),
  }

  action adapterDials(c: Slot): bool = all {
    s.usb,
    s.quiet(),
    s' = if (rule("a_dial_waits")) { ...s, dial: DialWaits } else s.placed(c),
  }

  action ownerDials(c: Slot): bool = all {
    s.dialWaits(),
    s.noCall(),
    s.link,
    s.wanted,
    s' = s.placed(c),
  }

  action operatorTakesDialAway: bool = all {
    s.dial == DialWaits,
    s' = { ...s, dial: if (rule("a_reload_withdraws_a_dial")) NoDial else DialWaitsUndeclared },
  }

  action ownerRefusesTheDial: bool = all {
    s.dialWaits(),
    or { not(s.noCall()), not(s.mayBeReady()), not(s.mayBeUp()) },
    s' = {
      ...s,
      dial: NoDial,
      hasty: s.hasty or s.bond and s.read != "never" and s.noCall() and s.mayBeUp(),
    },
  }

  action placedCallIsAnswered(c: Slot): bool = all {
    s.calls.get(c) == "placed",
    s' = s.moved(c, if (s.someCall(WITHOUT_A_HOLDER)) "held" else "adapter"),
  }

  action ownerAnswers: bool = all {
    s.asked != NOBODY,
    s.link,
    s.wanted,
    s' = if (s.waits()) s.answered(s.asked) else { ...s, asked: NOBODY },
  }

  action ownerRefuses: bool = all {
    s.asked != NOBODY,
    or { not(s.waits()), not(s.mayBeReady()), not(s.mayBeUp()) },
    s' = {
      ...s,
      asked: NOBODY,
      hasty: s.hasty or s.bond and s.read != "never" and s.waits() and s.mayBeUp(),
    },
  }

  action theTimeIsUp: bool = all {
    s.asked != NOBODY or s.dialWaits(),
    s.host != "works" or s.silent,
    s' = { ...s, asked: NOBODY, dial: NoDial },
  }

  action ownerReadsTheBond: bool = all {
    s.usb,
    s.read != "yes",
    s' = { ...s, read: "yes" },
  }

  action aRunFails: bool = all {
    s.usb,
    s.read == "yes",
    breaks(if (rule("a_failed_run_keeps_the_bond")) s else { ...s, read: "forgotten" }),
  }

  action adapterWithdraws: bool = all {
    s.asked != NOBODY or s.dialWaits(),
    s' = { ...s, asked: NOBODY, dial: NoDial },
  }

  action adapterDeclines: bool = all {
    s.waits(),
    s' = { ...s.moved(s.asked, "none"), asked: NOBODY },
  }

  action wishExpires: bool = all {
    rule("the_wish_expires"),
    s.wanted,
    not(s.wants()),
    s.usb or rule("unknown_is_down"),
    s' = { ...s, wanted: false },
  }

  action ownerHangsForAWhile: bool = all {
    rule("the_wish_expires"),
    s.wanted,
    s.wants(),
    breaks({ ...s, wanted: false }),
  }

  action ownerNotices: bool = all {
    s.wanted != s.wants(),
    s.usb or rule("unknown_is_down"),
    s' = { ...s, wanted: s.wants() },
  }

  action ownerEnds(c: Slot): bool = all {
    s.usb,
    or {
      rule("a_loose_call_ends") and s.calls.get(c) == "loose",
      and {
        rule("silence_ends"),
        not(s.countsAsHeard()),
        Set("adapter", "held").contains(s.calls.get(c)),
        not(s.explainsAHold()) or not(rule("a_held_call_waits")),
      },
    },
    s' = {
      ...s.moved(c, "none"),
      cut: s.cut or s.calls.get(c) != "loose" and s.someCall(WITHOUT_A_HOLDER),
    },
  }

  action graceIsOver(c: Slot): bool = all {
    not(s.usb),
    Set("adapter", "held", "loose", "placed").contains(s.calls.get(c)),
    s' = s.moved(c, "none"),
  }

  action comesUp: bool = s' = {
    ...s,
    link: true,
    uninvited: s.uninvited or not(s.wanted),
  }

  action helperConnects: bool = all {
    s.wanted,
    s.host == "works",
    s.bond,
    not(s.link),
    not(s.silent),
    comesUp,
  }

  action phoneStaysSilent: bool = all {
    s.wanted,
    s.host == "works",
    s.bond,
    not(s.link),
    not(s.silent),
    breaks({ ...s, silent: true }),
  }

  action helperStartsAfresh: bool = all {
    rule("a_silent_phone_is_let_go"),
    s.wanted,
    s.host == "works",
    s.silent,
    s' = { ...s, silent: false },
  }

  action phoneOpensFirst: bool = all {
    s.wanted,
    s.host == "works",
    s.bond,
    not(s.link),
    s' = { ...s, silent: s.silent or not(rule("only_the_host_opens")) },
  }

  action phoneConnects: bool = all {
    not(rule("radio_is_off")),
    s.host == "works",
    s.bond,
    not(s.link),
    comesUp,
  }

  action helperLetsGo: bool = all {
    not(s.wanted),
    s.host == "works",
    s.link or s.silent,
    s' = { ...s, link: false, silent: false },
  }

  action aRunFindsAFault: bool = all {
    rule("a_run_looks_at_the_link"),
    s.usb,
    not(s.seesAnAppsCall()),
    not(s.ready()) or s.silent,
    s' = { ...s, finding: true },
  }

  action aRunFindsTheLink: bool = all {
    s.finding,
    s.link,
    s' = { ...s, finding: false },
  }

  action ownerPairs: bool = all {
    s.usb,
    s.host == "works",
    not(s.bond),
    s.quiet() or not(rule("a_pairing_waits_for_a_call")),
    s' = { ...s, bond: true, read: "yes", disturbed: s.disturbed or not(s.quiet()) },
  }

  action hostRepairsItself: bool = all {
    s.host != "works",
    s' = { ...s, host: "works", link: false, silent: false },
  }

  action usbReturns: bool = all {
    not(s.usb),
    s' = { ...s, usb: true },
  }

  action hostDies: bool = all {
    s.host == "works",
    breaks({ ...s, host: "dead", link: false, silent: false }),
  }

  action hostHangs: bool = all {
    s.host == "works",
    breaks({ ...s, host: "hung" }),
  }

  action linkDrops: bool = all {
    s.link,
    breaks({ ...s, link: false }),
  }

  action bondIsLost: bool = all {
    s.bond,
    breaks({ ...s, bond: false, link: false, silent: false }),
  }

  action usbBreaks: bool = all {
    s.usb,
    breaks({ ...s, usb: false, read: "never", asked: NOBODY, dial: NoDial }),
  }

  action ownerRestarts: bool = breaks({
    ...s,
    calls: SLOTS.mapBy(c =>
      if (Set("adapter", "held", "placed").contains(s.calls.get(c))) "loose" else s.calls.get(c)),
    asked: NOBODY,
    dial: NoDial,
    usb: false,
    read: "never",
    wanted: false,
    link: false,
    silent: false,
    finding: false,
  })

  action step: bool = {
    nondet c = SLOTS.oneOf()
    any {
      rings(c),
      callGoesOutUnasked(c),
      callIsPickedUpUnasked(c),
      anAppsCallBegins(c),
      callEnds(c),
      phoneResumes(c),
      adapterAsks(c),
      adapterDials(c),
      ownerDials(c),
      operatorTakesDialAway,
      ownerRefusesTheDial,
      placedCallIsAnswered(c),
      ownerAnswers,
      ownerRefuses,
      theTimeIsUp,
      ownerReadsTheBond,
      aRunFails,
      adapterWithdraws,
      adapterDeclines,
      ownerNotices,
      wishExpires,
      ownerHangsForAWhile,
      ownerEnds(c),
      graceIsOver(c),
      helperConnects,
      phoneOpensFirst,
      phoneConnects,
      helperLetsGo,
      phoneStaysSilent,
      helperStartsAfresh,
      aRunFindsAFault,
      aRunFindsTheLink,
      ownerPairs,
      hostRepairsItself,
      usbReturns,
      hostDies,
      hostHangs,
      linkDrops,
      bondIsLost,
      usbBreaks,
      ownerRestarts,
    }
  }

  val theLinkComesUpOnlyWhenWanted: bool = not(s.uninvited)
  val noAnswerWithoutTheLink: bool = not(s.unheard)
  val noDialWithoutTheLink: bool = not(s.deaf)
  val noDialThatTheDeviceDoesNotDeclare: bool = not(s.undeclared)
  val aHeldCallOutlivesAnotherCall: bool = not(s.cut)
  val noPairingStartsInACall: bool = not(s.disturbed)
  val noAnswerIsRefusedInHaste: bool = not(s.hasty)

  temporal anAppsCallLeavesTheHost = and {
    weakFair(wishExpires, s),
    weakFair(helperLetsGo, s),
    weakFair(hostRepairsItself, s),
  } implies always(s.anAppsCallIsOnTheHost() implies eventually(not(s.anAppsCallIsOnTheHost())))

  temporal anAnsweredCallHasAudioOrEnds = and {
    weakFair(usbReturns, s),
    strongFair(ownerEnds("a"), s),
    strongFair(ownerEnds("b"), s),
  } implies always(and {
    s.isConnected("a") implies eventually(s.isSettled("a")),
    s.isConnected("b") implies eventually(s.isSettled("b")),
  })

  temporal theHostIsReadyAgain = and {
    weakFair(usbReturns, s),
    weakFair(hostRepairsItself, s),
    strongFair(ownerPairs, s),
    always(eventually(s.quiet())),
  } implies always(eventually(s.ready()))

  temporal theLinkIsUpUnlessAnAppCalls = and {
    weakFair(ownerNotices, s),
    weakFair(helperConnects, s),
    weakFair(helperStartsAfresh, s),
  } implies always((s.isFree() and s.ready()) implies eventually(or {
    s.link,
    not(s.isFree()),
    not(s.ready()),
  }))

  temporal aFaultIsFound = and {
    weakFair(usbReturns, s),
    strongFair(aRunFindsAFault, s),
    always(eventually(s.quiet())),
  } implies always(
    (not(s.ready()) or s.silent) implies eventually(or {
      s.ready() and not(s.silent),
      s.finding,
    }))

  val reachedConversation: bool = s.heard()
  val reachedAnswerThatWaits: bool = s.waits() and not(s.link) and s.wanted
  val reachedAnswerThatWaitsForTheHost: bool = s.waits() and s.bond and s.host != "works"
  val reachedLinkWithoutACall: bool = s.link and s.quiet()
  val reachedAppOnAFreeLink: bool = s.anAppsCallIsOnTheHost() and not(s.someCall(Set("adapter", "held")))
  val reachedSilentPhone: bool = s.silent and s.waits()
  val reachedAppBesideAHeldCall: bool = s.link and s.someCall(Set("app")) and s.someCall(Set("held"))
  val reachedLooseCallBesideAHeldCall: bool = s.link and s.someCall(Set("loose")) and s.someCall(Set("held"))
  val reachedLooseCallOfTheLastOwner: bool = s.usb and s.someCall(Set("loose")) and s.breaks > 0
  val reachedCallThatGoesOn: bool = s.heard() and s.breaks > 1 and s.asked == NOBODY
  val reachedFindingWithoutACall: bool = s.finding and s.quiet()
  val reachedDialThatWaits: bool = s.dialWaits() and not(s.link) and s.wanted
  val reachedDialThatWaitsForTheHost: bool = s.dialWaits() and s.bond and s.host != "works"
  val reachedCallThatTheOwnerDialed: bool = s.link and s.someCall(Set("placed"))
  val reachedConversationAfterADial: bool =
    s.heard() and SLOTS.exists(c => c == s.dialed and s.calls.get(c) == "adapter")
}

module audio_link_designed {
  import audio_link(MAX_BREAKS = 3, LEFT_OUT = Set()).*
}
