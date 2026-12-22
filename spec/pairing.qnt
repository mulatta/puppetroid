module pairing {
  type Passkey = int
  type Rule = str

  const MAX_BREAKS: int
  const LEFT_OUT: Set[Rule]

  pure val NONE: Passkey = 0
  pure val PASSKEYS: Set[Passkey] = 1.to(5)

  type World = {
    bond: str,
    window: bool,
    asker: str,
    asked: Passkey,
    dialog: Passkey,
    told: Passkey,
    answer: Passkey,
    yes: bool,
    helper: bool,
    bluez: str,
    breaks: int,
  }

  var s: World

  pure def rule(name: Rule): bool = not(LEFT_OUT.contains(name))

  pure def unused(w: World): Set[Passkey] =
    PASSKEYS.exclude(Set(w.asked, w.dialog, w.told, w.answer))

  pure def withoutQuestion(w: World): World = { ...w, asker: "nobody", asked: NONE }

  pure def withoutHelper(w: World): World =
    { ...w.withoutQuestion(), helper: false, told: NONE, answer: NONE }

  action init = s' = {
    bond: "none",
    window: false,
    asker: "nobody",
    asked: NONE,
    dialog: NONE,
    told: NONE,
    answer: NONE,
    yes: false,
    helper: true,
    bluez: "works",
    breaks: 0,
  }

  action breaks(broken: World): bool = all {
    s.breaks < MAX_BREAKS,
    s' = { ...broken, breaks: s.breaks + 1 },
  }

  action canAsk: bool = all {
    s.window,
    s.helper,
    s.bluez == "works",
    s.asker == "nobody",
  }

  action ownerPairs: bool = all {
    s.bond == "none",
    not(s.window),
    s.helper,
    s.bluez == "works",
    s' = { ...s, window: true, dialog: NONE, told: NONE },
  }

  action phoneAsks: bool = {
    nondet n = s.unused().oneOf()
    all {
      canAsk,
      s' = { ...s, asker: "phone", asked: n, told: n, dialog: n },
    }
  }

  action strangerAsks: bool = {
    nondet n = s.unused().oneOf()
    all {
      canAsk,
      breaks({ ...s, asker: "stranger", asked: n, told: n }),
    }
  }

  action strangerStandsBetween: bool = {
    nondet n = s.unused().oneOf()
    nondet shown = s.unused().exclude(Set(n)).oneOf()
    all {
      canAsk,
      breaks({ ...s, asker: "stranger", asked: n, told: n, dialog: shown }),
    }
  }

  action phoneGivesUp: bool = all {
    s.asker == "phone",
    s.bluez == "works",
    breaks({ ...s.withoutQuestion(), dialog: NONE, window: false }),
  }

  action ownerCompares: bool = all {
    s.told != NONE,
    s.dialog != NONE,
    s.answer == NONE,
    s' = {
      ...s,
      answer: s.told,
      yes: s.told == s.dialog or not(rule("passkeys_are_compared")),
      told: NONE,
    },
  }

  action answerArrives: bool = all {
    s.answer != NONE,
    s.helper,
    s.bluez == "works",
    val named = s.asker != "nobody" and (s.asked == s.answer or not(rule("answer_names_its_passkey")))
    val w = { ...s, answer: NONE }
    s' = if (not(named)) w
      else if (s.yes) { ...w.withoutQuestion(), bond: s.asker, window: false, dialog: NONE }
      else { ...w.withoutQuestion(), window: false, dialog: NONE },
  }

  action phoneIsBonded: bool = all {
    s.asker == "phone",
    s.asked == s.answer,
    s.yes,
    answerArrives,
  }

  action bluezClosesTheWindow: bool = all {
    rule("bluez_closes_the_window"),
    s.window,
    s.bluez == "works",
    s' = { ...s.withoutQuestion(), window: false, dialog: NONE },
  }

  action helperDies: bool = all {
    s.helper,
    breaks(s.withoutHelper()),
  }

  action helperStarts: bool = all {
    not(s.helper),
    s.bluez == "works",
    s' = { ...s, helper: true, window: false },
  }

  action bluezHangs: bool = all {
    s.bluez == "works",
    breaks({ ...s, bluez: "hung" }),
  }

  action bluezStartsAgain: bool = all {
    s.bluez == "hung",
    s' = { ...s.withoutHelper(), bluez: "works", window: false, dialog: NONE },
  }

  action bondIsLost: bool = all {
    s.bond == "phone",
    breaks({ ...s, bond: "none" }),
  }

  action step: bool = any {
    ownerPairs,
    phoneAsks,
    strangerAsks,
    strangerStandsBetween,
    phoneGivesUp,
    ownerCompares,
    answerArrives,
    bluezClosesTheWindow,
    helperDies,
    helperStarts,
    bluezHangs,
    bluezStartsAgain,
    bondIsLost,
  }

  val noStrangerIsBonded: bool = not(s.bond == "stranger")

  temporal theWindowCloses = and {
    weakFair(bluezClosesTheWindow, s),
    weakFair(bluezStartsAgain, s),
  } implies always(s.window implies eventually(not(s.window)))

  temporal aMissingBondIsMade = and {
    weakFair(ownerPairs, s),
    strongFair(phoneAsks, s),
    strongFair(ownerCompares, s),
    weakFair(answerArrives, s),
    strongFair(phoneIsBonded, s),
    weakFair(bluezClosesTheWindow, s),
    weakFair(helperStarts, s),
    weakFair(bluezStartsAgain, s),
  } implies always(eventually(s.bond == "phone"))

  val reachedLateAnswer: bool = s.answer != NONE and s.yes and s.asker == "stranger"
  val reachedDifferentPasskeys: bool = s.told != NONE and s.dialog != NONE and s.told != s.dialog
  val reachedWindowWithoutAHelper: bool = s.window and not(s.helper)
  val reachedSecondBond: bool = s.bond == "phone" and s.breaks > 1
}

module pairing_designed {
  import pairing(MAX_BREAKS = 3, LEFT_OUT = Set()).*
}
