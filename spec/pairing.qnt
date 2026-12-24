module pairing {
  type Passkey = int
  type Rule = str

  const MAX_BREAKS: int
  const LEFT_OUT: Set[Rule]

  pure val NONE: Passkey = 0
  pure val PASSKEYS: Set[Passkey] = 1.to(5)

  type Dialog = { open: bool, passkey: Passkey, name: Passkey }

  type World = {
    bond: str,
    kept: bool,
    used: str,
    stale: bool,
    window: bool,
    asker: str,
    asked: Passkey,
    dialog: Dialog,
    told: Passkey,
    answer: Passkey,
    yes: bool,
    helper: bool,
    bluez: str,
    breaks: int,
  }

  var s: World

  pure def rule(name: Rule): bool = not(LEFT_OUT.contains(name))

  pure val NO_DIALOG: Dialog = { open: false, passkey: NONE, name: NONE }

  pure def shows(n: Passkey): Dialog = { open: true, passkey: n, name: NONE }

  pure def unused(w: World): Set[Passkey] =
    PASSKEYS.exclude(Set(w.asked, w.dialog.passkey, w.told, w.answer))

  pure def agrees(w: World): bool = or {
    w.told == w.dialog.passkey,
    w.told == w.dialog.name and not(rule("the_name_is_no_passkey")),
    not(rule("passkeys_are_compared")),
  }

  pure def bonded(w: World): bool =
    w.bond == "phone" and (w.kept or not(rule("both_ends_are_compared")))

  pure def withoutQuestion(w: World): World = { ...w, asker: "nobody", asked: NONE }

  pure def withoutHelper(w: World): World =
    { ...w.withoutQuestion(), helper: false, used: "nobody", told: NONE, answer: NONE }

  action init = s' = {
    bond: "none",
    kept: false,
    used: "nobody",
    stale: false,
    window: false,
    asker: "nobody",
    asked: NONE,
    dialog: NO_DIALOG,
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
    not(s.bonded()),
    not(s.window),
    s.helper,
    s.bluez == "works",
    s' = { ...s, bond: "none", kept: false, used: "nobody", window: true, dialog: NO_DIALOG, told: NONE },
  }

  action phoneDropsItsOldBond: bool = all {
    canAsk,
    s.stale,
    s' = { ...s, stale: false },
  }

  action phoneAsks: bool = {
    nondet n = s.unused().oneOf()
    all {
      canAsk,
      not(s.stale),
      s' = { ...s, asker: "phone", asked: n, told: n, dialog: shows(n) },
    }
  }

  action strangerAsks: bool = {
    nondet n = s.unused().oneOf()
    all {
      canAsk,
      breaks({ ...s, asker: "stranger", asked: n, told: n }),
    }
  }

  action strangerShows(n: Passkey, passkey: Passkey, name: Passkey): bool = all {
    canAsk,
    breaks({
      ...s,
      asker: "stranger",
      asked: n,
      told: n,
      dialog: { open: true, passkey: passkey, name: name },
    }),
  }

  action strangerStandsBetween: bool = {
    nondet n = s.unused().oneOf()
    nondet passkey = s.unused().union(Set(NONE)).exclude(Set(n)).oneOf()
    nondet name = Set(NONE, n).oneOf()
    strangerShows(n, passkey, name)
  }

  action strangerBondsUnasked: bool = all {
    s.window,
    s.bluez == "works",
    s.bond == "none",
    breaks({
      ...s,
      bond: "stranger",
      used: if (s.helper and not(rule("only_the_confirmed_one_counts"))) "stranger" else s.used,
    }),
  }

  action helperRemovesAStranger: bool = all {
    rule("only_the_confirmed_one_counts"),
    s.helper,
    s.bluez == "works",
    s.bond == "stranger",
    s.used != "stranger",
    s' = { ...s, bond: "none" },
  }

  action phoneGivesUp: bool = all {
    s.asker == "phone",
    s.bluez == "works",
    breaks({ ...s.withoutQuestion(), dialog: NO_DIALOG, window: false }),
  }

  action ownerCompares: bool = all {
    s.told != NONE,
    s.dialog.open,
    s.answer == NONE,
    s' = {
      ...s,
      answer: s.told,
      yes: s.agrees(),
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
      else if (s.yes) { ...w.withoutQuestion(), bond: s.asker, kept: s.asker == "phone", used: s.asker, window: false, dialog: NO_DIALOG }
      else { ...w.withoutQuestion(), window: false, dialog: NO_DIALOG },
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
    s' = { ...s.withoutQuestion(), window: false, dialog: NO_DIALOG },
  }

  action helperDies: bool = all {
    s.helper,
    breaks(s.withoutHelper()),
  }

  action helperStarts: bool = all {
    not(s.helper),
    s.bluez == "works",
    s' = {
      ...s,
      helper: true,
      window: false,
      used: if (s.bond == "phone" or s.bond == "stranger" and not(rule("the_owner_knows_the_phone"))) s.bond
        else "nobody",
    },
  }

  action bluezHangs: bool = all {
    s.bluez == "works",
    breaks({ ...s, bluez: "hung" }),
  }

  action bluezStartsAgain: bool = all {
    s.bluez == "hung",
    s' = { ...s.withoutHelper(), bluez: "works", window: false, dialog: NO_DIALOG },
  }

  action bondIsLost: bool = all {
    s.bond == "phone",
    breaks({ ...s, bond: "none", kept: false, used: "nobody", stale: s.kept }),
  }

  action phoneLosesItsBond: bool = all {
    s.bond == "phone",
    s.kept,
    breaks({ ...s, kept: false }),
  }

  action step: bool = any {
    ownerPairs,
    phoneDropsItsOldBond,
    phoneAsks,
    strangerAsks,
    strangerStandsBetween,
    strangerBondsUnasked,
    helperRemovesAStranger,
    phoneGivesUp,
    ownerCompares,
    answerArrives,
    bluezClosesTheWindow,
    helperDies,
    helperStarts,
    bluezHangs,
    bluezStartsAgain,
    bondIsLost,
    phoneLosesItsBond,
  }

  val noStrangerGetsTheLink: bool = s.used != "stranger"

  temporal noStrangerStaysBonded = and {
    weakFair(helperRemovesAStranger, s),
    weakFair(helperStarts, s),
    weakFair(bluezStartsAgain, s),
  } implies always(s.bond == "stranger" implies eventually(s.bond != "stranger"))

  temporal theWindowCloses = and {
    weakFair(bluezClosesTheWindow, s),
    weakFair(bluezStartsAgain, s),
  } implies always(s.window implies eventually(not(s.window)))

  temporal aMissingBondIsMade = and {
    strongFair(ownerPairs, s),
    strongFair(phoneDropsItsOldBond, s),
    strongFair(phoneAsks, s),
    strongFair(ownerCompares, s),
    weakFair(answerArrives, s),
    strongFair(phoneIsBonded, s),
    weakFair(helperRemovesAStranger, s),
    weakFair(bluezClosesTheWindow, s),
    weakFair(helperStarts, s),
    weakFair(bluezStartsAgain, s),
  } implies always(eventually(s.bond == "phone" and s.kept))

  val reachedLateAnswer: bool = s.answer != NONE and s.yes and s.asker == "stranger"
  val reachedDifferentPasskeys: bool = s.told != NONE and s.dialog.passkey != NONE and s.told != s.dialog.passkey
  val reachedNameWithThePasskey: bool = s.told != NONE and s.told == s.dialog.name
  val reachedStrangerWithABond: bool = s.bond == "stranger" and s.helper
  val reachedWindowWithoutAHelper: bool = s.window and not(s.helper)
  val reachedBondOfTheHostAlone: bool = s.bond == "phone" and not(s.kept)
  val reachedSecondBond: bool = s.bond == "phone" and s.breaks > 1
}

module pairing_designed {
  import pairing(MAX_BREAKS = 3, LEFT_OUT = Set()).*
}
