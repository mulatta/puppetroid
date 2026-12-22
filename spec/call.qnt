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
    asked: bool,
    marked: bool,
    leaked: bool,
    strayed: bool,
    intruded: bool,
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
    { ...w.lost(), phase: "ended", request: "none", ends: 0, asked: false }

  pure def disowned(w: World): World =
    { ...w.closed(), holder: NOBODY, counted: false, unsure: false, audio: "no audio yet" }

  pure def isAPersons(w: World): bool = not(w.taken) and not(w.unsure)

  action init = s' = {
    phase: "ringing",
    taken: false,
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
    asked: false,
    marked: false,
    leaked: false,
    strayed: false,
    intruded: false,
  }

  action answer(a: Adapter): bool = all {
    s.phase == "ringing",
    Set(NOBODY, a).contains(s.holder),
    a == s.claimant,
    s.usb,
    s.request == "none",
    s' = { ...s, holder: a, request: "sent", heard: true },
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
    s.request != "none",
    s' = if (rule("answer_outlives_its_adapter")) s else { ...s, heard: false },
  }

  action becomesActive: bool = all {
    s.phase == "ringing",
    s' = { ...s, phase: "active" },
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
    s' = if (s.held()) { ...s.lost(), link: "down" } else { ...s, link: "down" },
  }

  action chunk: bool = all {
    s.held(),
    s.link == "sounding",
    s.audio != "ended",
    s' = {
      ...s,
      audio: "carrying",
      queued: false,
      leaked: s.leaked or not(Set(NOBODY, s.holder).contains(s.connected)),
      strayed: s.strayed or (s.queued and s.connected != s.claimant),
      intruded: s.intruded or (s.connected != NOBODY and s.isAPersons()),
    },
  }

  action waitIsOver: bool = all {
    s.held(),
    s.link != "sounding",
    s.audio == "no audio yet" or (s.audio == "carrying" and rule("silence_is_a_loss")),
    s' = s.lost(),
  }

  action unattendedIsOver: bool = all {
    s.held(),
    s.connected == NOBODY,
    s.audio != "ended",
    s' = s.lost(),
  }

  action sendEnd(byOwner: bool): bool = all {
    s.phase != "ended",
    s.usb,
    s.ends == 0 or not(rule("ends_are_shared")),
    s' = {
      ...s,
      ends: s.ends + 1,
      asked: not(rule("asks_again")),
      intruded: s.intruded or (byOwner and s.isAPersons()),
    },
  }

  action ownerEnds: bool = all {
    s.held(),
    s.audio == "ended",
    not(s.asked),
    sendEnd(true),
  }

  action adapterEnds: bool = all {
    s.claimant != NOBODY,
    s.ends <= 1,
    sendEnd(false),
  }

  action endWorks: bool = all {
    s.ends > 0,
    s' = s.ended(),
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
      listing: "none",
      cuts: s.cuts + 1,
      request: "none",
      counted: s.counted or not(waits),
      ends: 0,
      asked: false,
    },
  }

  action ownerRestarts: bool = all {
    s.cuts < MAX_CUTS,
    s' = {
      ...s.disowned(),
      usb: false,
      listing: "none",
      cuts: s.cuts + 1,
      request: "none",
      link: "down",
      ends: 0,
      asked: false,
    },
  }

  action usbUp: bool = all {
    not(s.usb),
    s' = { ...s, usb: true, listing: if (s.taken) "taken" else "not taken" },
  }

  action listArrives: bool = all {
    s.listing != "none",
    val w = { ...s, listing: "none" }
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
      answer(a),
      phoneDecides,
      resultArrives,
      resultNeverComes,
      adapterDies,
      becomesActive,
      open(a),
      close,
      speak,
      reload(a),
      reload(NOBODY),
      linkUp,
      linkSounds,
      linkGoesSilent,
      linkDrops,
      chunk,
      waitIsOver,
      unattendedIsOver,
      ownerEnds,
      adapterEnds,
      endWorks,
      endFails,
      endHasNoEffect,
      otherPartyEnds,
      usbDrops,
      ownerRestarts,
      usbUp,
      listArrives,
      graceIsOver,
    }
  }

  val onlyTheHolderHears: bool = not(s.leaked)
  val onlyTheClaimantSpeaks: bool = not(s.strayed)
  val aPersonsCallIsLeftAlone: bool = not(s.intruded)
  val oneEndAtATime: bool = s.ends <= 1
  val anAnswerHasItsHolder: bool = s.request != "none" implies s.holder != NOBODY
  val noConnectionWithoutAudio: bool = s.audio == "ended" implies s.connected == NOBODY

  temporal ownerAndPhoneGoOn = and {
    weakFair(phoneDecides, s),
    weakFair(resultArrives, s),
    weakFair(waitIsOver, s),
    weakFair(unattendedIsOver, s),
    weakFair(ownerEnds, s),
    strongFair(endWorks, s),
    weakFair(listArrives, s),
    weakFair(graceIsOver, s),
  }

  val answered: bool = s.phase == "active" and s.taken

  temporal noCallWithoutALink = ownerAndPhoneGoOn implies
    always((answered and s.link != "sounding") implies
      eventually(s.link == "sounding" or s.phase == "ended"))

  temporal noCallWithoutAnAdapter = ownerAndPhoneGoOn implies
    always((answered and s.connected == NOBODY) implies
      eventually(s.connected != NOBODY or s.phase == "ended"))

  val reachedConversation: bool =
    s.link == "sounding" and held(s) and s.connected != NOBODY
  val reachedEndOverASecondLink: bool = and {
    s.phase == "active",
    s.audio == "ended",
    s.cuts > 0,
    s.ends > 0,
  }
  val reachedRestartInACall: bool = held(s) and s.holder == NOBODY
  val reachedListDuringAnAnswer: bool = s.listing == "not taken" and s.request == "taken"
}

module call_as_coded {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set(),
  ).*
}
