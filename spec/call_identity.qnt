module call_identity {
  type Program = str
  type Client = str
  type Rule = str

  const PROGRAMS: Set[Program]
  const CLIENT: Program -> Client
  const KEYS: Program -> Set[int]
  const TAKERS: Set[Client]
  const DIALERS: Set[Client]
  const MAX_CHANGES: int
  const MAX_RUNS: int
  const LEFT_OUT: Set[Rule]

  type Phase = Free | Dialing | Ringing | Active | Over
  type End = NotOver | HungUp | TurnedAway | Left | OwnerLost
  type Way = Answered | Dialed | TookWithinItsClient | TookFromAnotherClient
  type Named = { client: Client, key: int, runs: int }
  type Hold = { by: Client, value: int, id: int, name: Named, maker: Program, way: Way }
  type Held = Unheld | HeldWith(Hold)
  type Origin = Incoming | DialedBy({ client: Client, key: int, program: Program })
  type Audio = Silent | Carries(int)
  type Use = { value: int, id: int, runs: int }
  type Sent = { client: Client, key: int }
  type Ask =
    | Answer(Named)
    | Take(Named)
    | GiveUp(Named)
    | EndWith(Use)
    | OpenWith(Use)
    | Decline(int)
  type Reply = Acts | Same | IsOver | Refused(str)

  type World = {
    runs: int,
    changes: int,
    phase: Phase,
    ended: End,
    held: Held,
    origin: Origin,
    audio: Audio,
    values: int,
    holds: int,
    spent: Set[Named],
    made: Set[Named],
    abandoned: Set[Named],
    enders: Set[{ program: Program, use: Use }],
    dials: Set[Sent],
    sent: Program -> Set[int],
    got: Program -> Set[Use],
    took: Set[Program],
    stale: bool,
    foreign: bool,
    declined: bool,
    twice: bool,
    stolen: bool,
    late: bool,
    revived: bool,
  }

  var s: World

  pure val NO_USE: Use = { value: 0, id: 0, runs: 0 }

  pure def rule(name: Rule): bool = not(LEFT_OUT.contains(name))

  pure def isLive(w: World): bool =
    w.phase == Dialing or w.phase == Ringing or w.phase == Active

  pure def holdOf(w: World): Set[Hold] = match w.held {
    | Unheld => Set()
    | HeldWith(hold) => Set(hold)
  }

  pure def changed(w: World): World = { ...w, changes: w.changes + 1 }

  pure def released(w: World): World = { ...w, held: Unheld, audio: Silent }

  pure def over(w: World, how: End): World =
    { ...w.released(), phase: Over, ended: how }.changed()

  pure def named(p: Program, key: int, runs: int): Named =
    { client: CLIENT.get(p), key: key, runs: runs }

  pure def isHeldBy(w: World, name: Named): bool = w.holdOf().exists(hold => hold.name == name)

  pure def isSpent(w: World, name: Named): bool =
    w.spent.contains(name) and rule("a_key_makes_one_hold")

  pure def isTakenFor(w: World, p: Program, use: Use): bool = w.holdOf().exists(hold => or {
    hold.value == use.value,
    hold.by == CLIENT.get(p) and not(rule("the_service_checks_the_hold")),
  })

  pure def runOf(ask: Ask): int = match ask {
    | Answer(name) => name.runs
    | Take(name) => name.runs
    | GiveUp(name) => name.runs
    | EndWith(use) => use.runs
    | OpenWith(use) => use.runs
    | Decline(runs) => runs
  }

  pure def ringing(w: World): Reply =
    if (w.phase != Ringing) Refused("not_ringing")
    else if (w.held != Unheld) Refused("held_by_another")
    else Acts

  pure def taking(w: World, p: Program): Reply =
    if (w.held == Unheld) Refused("not_held")
    else if (w.holdOf().exists(hold => hold.by != CLIENT.get(p)) and not(TAKERS.contains(CLIENT.get(p))))
      Refused("held_by_another")
    else if (w.phase != Active) Refused("not_active")
    else Acts

  pure def byKey(w: World, name: Named, held: Reply, unused: Reply): Reply =
    if (w.isHeldBy(name)) held
    else if (w.isSpent(name)) Refused("not_held")
    else unused

  pure def byHold(w: World, p: Program, use: Use): Reply =
    if (w.isTakenFor(p, use)) Acts else Refused("not_held")

  pure def whenOver(ask: Ask): Reply = match ask {
    | Answer(_) => Refused("ended")
    | Take(_) => Refused("ended")
    | OpenWith(_) => Refused("ended")
    | GiveUp(_) => IsOver
    | EndWith(_) => IsOver
    | Decline(_) => IsOver
  }

  pure def endsFirst(ask: Ask): bool = match ask {
    | GiveUp(_) => rule("the_end_of_a_call_is_judged_before_its_hold")
    | EndWith(_) => rule("the_end_of_a_call_is_judged_before_its_hold")
    | _ => true
  }

  pure def judged(w: World, p: Program, ask: Ask): Reply =
    if (runOf(ask) != w.runs and rule("a_request_names_its_run")) Refused("another_run")
    else if (w.phase == Free) Refused("not_found")
    else if (w.phase == Over and endsFirst(ask)) whenOver(ask)
    else match ask {
      | Answer(name) => w.byKey(name, Same, w.ringing())
      | Take(name) => w.byKey(name, Same, w.taking(p))
      | GiveUp(name) => w.byKey(name, Acts, Refused("not_held"))
      | EndWith(use) => w.byHold(p, use)
      | OpenWith(use) => w.byHold(p, use)
      | Decline(_) => w.ringing()
    }

  pure def holding(w: World, p: Program, name: Named, way: Way): World = {
    val hold = {
      by: CLIENT.get(p),
      value: w.values + 1,
      id: w.holds + 1,
      name: name,
      maker: p,
      way: way,
    }
    {
      ...w,
      held: HeldWith(hold),
      audio: if (rule("a_new_hold_closes_the_websocket")) Silent else w.audio,
      values: w.values + 1,
      holds: w.holds + 1,
      twice: w.twice or w.made.contains(name),
      revived: w.revived or w.abandoned.contains(name),
      late: w.late or name.runs != w.runs,
      spent: w.spent.union(Set(name)),
      made: w.made.union(Set(name)),
      got: w.got.setBy(p, had => had.union(Set({ value: hold.value, id: hold.id, runs: w.runs }))),
    }.changed()
  }

  pure def mayUse(w: World, p: Program): Set[Use] =
    if (rule("a_program_uses_its_own_hold")) w.got.get(p)
    else PROGRAMS.filter(q => CLIENT.get(q) == CLIENT.get(p)).map(q => w.got.get(q)).flatten()

  pure def isOld(w: World, use: Use): bool = w.holdOf().exists(hold => hold.id != use.id)

  pure def isForeign(w: World, p: Program): bool = w.holdOf().exists(hold => hold.maker != p)

  pure def dialKeyFor(w: World, c: Client): Set[int] = match w.origin {
    | Incoming => Set()
    | DialedBy(dial) =>
      if (dial.client == c or not(rule("the_dial_key_is_its_clients_alone"))) Set(dial.key)
      else Set()
  }

  pure def isDialedBy(w: World, p: Program): bool = match w.origin {
    | Incoming => false
    | DialedBy(dial) => dial.program == p
  }

  pure def looksOwn(w: World, p: Program): bool =
    if (rule("a_call_is_known_by_its_dial_key"))
      w.dialKeyFor(CLIENT.get(p)).intersect(w.sent.get(p)) != Set()
    else w.phase == Dialing and w.holdOf().exists(hold => hold.by == CLIENT.get(p))

  pure val START: World = {
    runs: 1,
    changes: 0,
    phase: Free,
    ended: NotOver,
    held: Unheld,
    origin: Incoming,
    audio: Silent,
    values: 0,
    holds: 0,
    spent: Set(),
    made: Set(),
    abandoned: Set(),
    enders: Set(),
    dials: Set(),
    sent: PROGRAMS.mapBy(_ => Set()),
    got: PROGRAMS.mapBy(_ => Set()),
    took: Set(),
    stale: false,
    foreign: false,
    declined: false,
    twice: false,
    stolen: false,
    late: false,
    revived: false,
  }

  action init = s' = START

  def canChange: bool = s.changes < MAX_CHANGES

  def mayName(p: Program, key: int, runs: int): bool =
    KEYS.get(p).contains(key) and runs >= 1 and runs <= s.runs

  action rings: bool = all {
    canChange,
    s.phase == Free,
    s' = { ...s, phase: Ringing }.changed(),
  }

  action answers(p: Program, key: int, runs: int): bool = all {
    canChange,
    mayName(p, key, runs),
    s.judged(p, Answer(named(p, key, runs))) == Acts,
    s' = s.holding(p, named(p, key, runs), Answered),
  }

  action phoneRefuses: bool = all {
    canChange,
    s.phase == Ringing,
    s.held != Unheld,
    s' = s.released().changed(),
  }

  action connects: bool = all {
    canChange,
    s.phase == Dialing or (s.phase == Ringing and s.held != Unheld),
    s' = { ...s, phase: Active }.changed(),
  }

  action connectsWithoutAHold: bool = all {
    canChange,
    s.phase == Ringing,
    s' = { ...s.released(), phase: Active }.changed(),
  }

  action takes(p: Program, key: int, runs: int): bool = all {
    canChange,
    mayName(p, key, runs),
    s.judged(p, Take(named(p, key, runs))) == Acts,
    s' = s.holding(
      p,
      named(p, key, runs),
      if (s.holdOf().exists(hold => hold.by == CLIENT.get(p))) TookWithinItsClient
      else TookFromAnotherClient
    ),
  }

  action ends(p: Program, use: Use): bool = {
    val hangsUp = s.judged(p, EndWith(use)) == Acts
    val declines = and {
      s.judged(p, EndWith(use)) == Refused("not_held"),
      s.phase == Ringing,
      s.held == Unheld,
      not(rule("an_end_declines_nothing")),
    }
    all {
      canChange,
      s.mayUse(p).contains(use),
      hangsUp or declines,
      s' = {
        ...s,
        stale: s.stale or s.isOld(use),
        foreign: s.foreign or s.isForeign(p),
        declined: s.declined or declines,
        late: s.late or use.runs != s.runs,
        enders: if (hangsUp) s.enders.union(Set({ program: p, use: use })) else s.enders,
      }.over(if (declines) TurnedAway else HungUp),
    }
  }

  action givesUp(p: Program, key: int, runs: int): bool = {
    val name = named(p, key, runs)
    val reply = s.judged(p, GiveUp(name))
    all {
      mayName(p, key, runs),
      reply == Acts or reply == IsOver or reply == Refused("not_held"),
      not(s.abandoned.contains(name)),
      if (reply == Acts) all {
        canChange,
        s' = { ...s, late: s.late or runs != s.runs }.over(HungUp),
      } else s' = {
        ...s,
        spent: if (rule("a_given_up_key_is_spent")) s.spent.union(Set(name)) else s.spent,
        abandoned: s.abandoned.union(Set(name)),
      },
    }
  }

  action opens(p: Program, use: Use): bool = all {
    s.mayUse(p).contains(use),
    s.audio != Carries(use.id),
    s.judged(p, OpenWith(use)) == Acts,
    s' = {
      ...s,
      audio: Carries(use.id),
      stale: s.stale or s.isOld(use),
      foreign: s.foreign or s.isForeign(p),
      late: s.late or use.runs != s.runs,
    },
  }

  action declines(p: Program, runs: int): bool = all {
    canChange,
    runs >= 1 and runs <= s.runs,
    s.judged(p, Decline(runs)) == Acts,
    s' = { ...s, late: s.late or runs != s.runs }.over(TurnedAway),
  }

  action otherPartyEnds: bool = all {
    canChange,
    s.isLive(),
    s' = s.over(Left),
  }

  action ownerIsLost: bool = all {
    canChange,
    s.phase == Ringing,
    s' = s.over(OwnerLost),
  }

  action ringsAgain: bool = all {
    canChange,
    s.ended == OwnerLost,
    s' = {
      ...s,
      phase: Ringing,
      ended: NotOver,
      held: Unheld,
      spent: if (rule("used_keys_outlive_the_call")) s.spent else Set(),
      enders: Set(),
    }.changed(),
  }

  action sendsDial(p: Program, key: int): bool = all {
    KEYS.get(p).contains(key),
    s.phase == Free,
    s.sent.get(p) == Set(),
    s' = { ...s, sent: s.sent.setBy(p, had => had.union(Set(key))) },
  }

  action dials(p: Program, key: int): bool = all {
    canChange,
    s.sent.get(p).contains(key),
    s.phase == Free,
    DIALERS.contains(CLIENT.get(p)),
    not(s.dials.contains({ client: CLIENT.get(p), key: key })),
    not(s.isSpent(named(p, key, s.runs))),
    s' = {
      ...s.holding(p, named(p, key, s.runs), Dialed),
      phase: Dialing,
      origin: DialedBy({ client: CLIENT.get(p), key: key, program: p }),
      dials: s.dials.union(Set({ client: CLIENT.get(p), key: key })),
    },
  }

  action takesForItsDial(p: Program): bool = all {
    s.isLive(),
    not(s.took.contains(p)),
    s.sent.get(p) != Set(),
    s.looksOwn(p),
    s' = {
      ...s,
      took: s.took.union(Set(p)),
      stolen: s.stolen or not(s.isDialedBy(p)),
    },
  }

  action restarts: bool = all {
    canChange,
    s.runs < MAX_RUNS,
    s' = {
      ...s,
      runs: s.runs + 1,
      phase: Free,
      ended: NotOver,
      held: Unheld,
      origin: Incoming,
      audio: Silent,
      values: if (rule("a_hold_is_new_in_every_run")) s.values else 0,
      spent: Set(),
      enders: Set(),
      took: Set(),
    }.changed(),
  }

  action step: bool = {
    nondet p = PROGRAMS.oneOf()
    nondet key = KEYS.get(p).oneOf()
    nondet runs = 1.to(MAX_RUNS).oneOf()
    nondet use = s.mayUse(p).union(Set(NO_USE)).oneOf()
    any {
      rings,
      answers(p, key, runs),
      phoneRefuses,
      connects,
      connectsWithoutAHold,
      takes(p, key, runs),
      ends(p, use),
      givesUp(p, key, runs),
      opens(p, use),
      declines(p, runs),
      otherPartyEnds,
      ownerIsLost,
      ringsAgain,
      sendsDial(p, key),
      dials(p, key),
      takesForItsDial(p),
      restarts,
    }
  }

  val anOldHoldEndsNothingAndCarriesNoAudio: bool = and {
    not(s.stale),
    match s.audio {
      | Silent => true
      | Carries(id) => s.holdOf().exists(hold => hold.id == id)
    },
  }
  val anEndDeclinesNothing: bool = not(s.declined)
  val aKeyMakesOneHold: bool = not(s.twice)
  val aRequestActsInItsRunAlone: bool = not(s.late)
  val aGivenUpKeyHoldsNothing: bool = not(s.revived)
  val anEndThatWorkedSaysSoAgain: bool =
    s.phase == Over implies s.enders.forall(e => s.judged(e.program, EndWith(e.use)) == IsOver)
  val aProgramUsesItsOwnHold: bool = not(s.foreign)
  val aDialIsItsProgramsAlone: bool = not(s.stolen)

  val reachedHoldByAnAnswer: bool = s.phase == Ringing and s.held != Unheld
  val reachedRelease: bool = s.phase == Ringing and s.held == Unheld and s.holds > 0
  val reachedTalk: bool = s.phase == Active and s.held != Unheld
  val reachedACallThatNobodyHolds: bool = s.phase == Active and s.held == Unheld
  val reachedTakeFromAnotherClient: bool =
    s.holdOf().exists(hold => hold.way == TookFromAnotherClient)
  val reachedTakeWithinAClient: bool =
    s.holdOf().exists(hold => hold.way == TookWithinItsClient)
  val reachedSecondHoldOfAProgram: bool =
    s.holdOf().exists(hold => s.got.get(hold.maker).size() > 1)
  val reachedOldHoldInHand: bool =
    PROGRAMS.exists(p => s.got.get(p).exists(use => s.isOld(use)))
  val reachedAudio: bool = s.audio != Silent
  val reachedHangUp: bool = s.ended == HungUp
  val reachedDecline: bool = s.ended == TurnedAway
  val reachedDialedCall: bool = s.phase == Dialing
  val reachedDialOfAnotherProgram: bool = s.origin != Incoming and PROGRAMS.exists(p =>
    s.sent.get(p) != Set() and not(s.isDialedBy(p)))
  val reachedOwnDial: bool = s.took != Set()
  val reachedUsedKeyOfACallThatMayRingAgain: bool = s.ended == OwnerLost and s.made != Set()
  val reachedRestart: bool = s.runs > 1
  val reachedHoldOfALaterRun: bool = s.runs > 1 and s.held != Unheld
  val reachedOldHoldOfAnEarlierRun: bool = s.runs > 1 and reachedOldHoldInHand
  val reachedKeyOfAnEarlierRun: bool = s.runs > 1 and s.made.exists(name => name.runs < s.runs)
  val reachedGivenUpKey: bool = s.isLive() and s.abandoned.exists(name => name.runs == s.runs)
  val reachedGivenUpHold: bool = s.ended == HungUp and s.enders == Set() and s.runs == 1
  val reachedEndThatWorked: bool = s.phase == Over and s.enders != Set()
}

module call_identity_as_written {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set(),
  ).*
}
