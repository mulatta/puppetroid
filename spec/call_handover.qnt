module call_handover {
  type Program = str
  type Key = str
  type Rule = str

  const PROGRAMS: Set[Program]
  const KEY: Program -> Key
  const DIALER: Program
  const MAX_CHANGES: int
  const LEFT_OUT: Set[Rule]

  type Phase = Free | Ringing | Live | Over
  type Hold = { id: int, key: Key }
  type Held = Unheld | HeldWith(Hold)
  type Dial = NoDial | DialOf(Key)
  type Fact = { rev: int, held: Held, dial: Dial, over: bool }
  type Told =
    | Nothing
    | Shows(Fact)
    | SaysHeld({ fact: Fact, of: int })
    | SaysDialed(Held)
  type Owed = NoReply | HeldFor({ fact: Fact, of: int }) | DialReply

  type World = {
    rev: int,
    phase: Phase,
    held: Held,
    dial: Dial,
    dialed: int,
    holds: int,
    used: Set[Key],
    sockets: Set[int],
    owed: Program -> Owed,
    greeting: Program -> Owed,
    event: Program -> Told,
    reply: Program -> Told,
    hello: Program -> Told,
    knows: Program -> Fact,
    trusted: Program -> Set[int],
    way: Program -> Set[int],
    spoke: Set[int],
    heard: Set[int],
    made: Set[Hold],
    ending: Set[int],
    waiting: Set[int],
    foreign: bool,
    spokeLate: bool,
    heardLate: bool,
    endedLate: bool,
  }

  var s: World

  pure def rule(name: Rule): bool = not(LEFT_OUT.contains(name))

  pure val A_DECLINE = 0

  pure val NOTHING_KNOWN: Fact = { rev: 0, held: Unheld, dial: NoDial, over: false }

  pure def ids(held: Held): Set[int] = match held {
    | Unheld => Set()
    | HeldWith(hold) => Set(hold.id)
  }

  pure def idsOf(held: Held, key: Key): Set[int] = match held {
    | Unheld => Set()
    | HeldWith(hold) => if (hold.key == key) Set(hold.id) else Set()
  }

  pure def fact(w: World): Fact =
    { rev: w.rev, held: w.held, dial: w.dial, over: w.phase == Over }

  pure def changed(w: World): World = { ...w, rev: w.rev + 1 }

  pure def isHolding(w: World, id: int): bool = w.phase != Over and ids(w.held).contains(id)

  pure def holding(w: World, p: Program): World = {
    val hold = { id: w.holds + 1, key: KEY.get(p) }
    {
      ...w,
      held: HeldWith(hold),
      holds: hold.id,
      used: w.used.union(Set(hold.key)),
      made: w.made.union(Set(hold)),
    }.changed()
  }

  pure def said(w: World, id: int): Owed = HeldFor({ fact: w.fact(), of: id })

  pure def written(w: World, owed: Owed): Told = match owed {
    | NoReply => Nothing
    | HeldFor(held) =>
      if (rule("an_answer_shows_its_moment")) SaysHeld(held)
      else SaysHeld({ fact: w.fact(), of: held.of })
    | DialReply => SaysDialed(if (w.isHolding(w.dialed)) w.held else Unheld)
  }

  pure def shownTo(told: Fact, key: Key): Set[int] = idsOf(told.held, key)

  pure def owns(w: World, p: Program): Set[int] = {
    val told = w.knows.get(p)
    val byTheDial =
      if (not(rule("a_dial_key_is_no_hold")) and told.dial == DialOf(KEY.get(p))) ids(told.held)
      else Set()
    val byAStatus =
      if (rule("a_hold_is_read_from_the_newest_fact")) Set() else w.trusted.get(p)
    val byADial = if (rule("the_hold_of_a_dial_is_a_way_in")) Set() else w.way.get(p)
    shownTo(told, KEY.get(p)).union(byTheDial).union(byAStatus).union(byADial)
  }

  pure def tries(w: World, p: Program): Set[int] =
    if (w.knows.get(p).rev == 0) w.way.get(p) else Set()

  pure def isForeign(w: World, p: Program, id: int): bool =
    w.made.exists(hold => hold.id == id and hold.key != KEY.get(p))

  pure def kept(mine: Fact, told: Fact): Fact = if (told.rev > mine.rev) told else mine

  pure def learns(w: World, p: Program, told: Told): World = match told {
    | Nothing => w
    | Shows(seen) => { ...w, knows: w.knows.setBy(p, mine => kept(mine, seen)) }
    | SaysHeld(held) => {
        ...w,
        knows: w.knows.setBy(p, mine => kept(mine, held.fact)),
        trusted: w.trusted.setBy(p, had => had.union(Set(held.of))),
      }
    | SaysDialed(held) => { ...w, way: w.way.set(p, ids(held)) }
  }

  pure val START: World = {
    rev: 0,
    phase: Free,
    held: Unheld,
    dial: NoDial,
    dialed: 0,
    holds: 0,
    used: Set(),
    sockets: Set(),
    owed: PROGRAMS.mapBy(_ => NoReply),
    greeting: PROGRAMS.mapBy(_ => NoReply),
    event: PROGRAMS.mapBy(_ => Nothing),
    reply: PROGRAMS.mapBy(_ => Nothing),
    hello: PROGRAMS.mapBy(_ => Nothing),
    knows: PROGRAMS.mapBy(_ => NOTHING_KNOWN),
    trusted: PROGRAMS.mapBy(_ => Set()),
    way: PROGRAMS.mapBy(_ => Set()),
    spoke: Set(),
    heard: Set(),
    made: Set(),
    ending: Set(),
    waiting: Set(),
    foreign: false,
    spokeLate: false,
    heardLate: false,
    endedLate: false,
  }

  action init = s' = START

  def canChange: bool = s.rev < MAX_CHANGES

  def isFree(p: Program): bool = and {
    not(s.used.contains(KEY.get(p))),
    s.owed.get(p) == NoReply,
    s.greeting.get(p) == NoReply,
  }

  action rings: bool = all {
    canChange,
    s.phase == Free,
    s' = { ...s, phase: Ringing }.changed(),
  }

  action dials: bool = all {
    canChange,
    s.phase == Free,
    isFree(DIALER),
    s' = {
      ...s.holding(DIALER),
      phase: Live,
      dial: DialOf(KEY.get(DIALER)),
      dialed: s.holds + 1,
      owed: s.owed.set(DIALER, DialReply),
    },
  }

  action answers(p: Program): bool = all {
    canChange,
    s.phase == Ringing,
    s.held == Unheld,
    not(isEnding),
    isFree(p),
    val held = s.holding(p)
    s' = { ...held, owed: held.owed.set(p, held.said(held.holds)) },
  }

  action connects: bool = all {
    canChange,
    s.phase == Ringing,
    s.held != Unheld,
    s' = { ...s, phase: Live }.changed(),
  }

  action releases: bool = all {
    canChange,
    s.phase == Ringing,
    s.held != Unheld,
    s' = { ...s, held: Unheld }.changed(),
  }

  def isEnding: bool = {
    val ends = if (rule("an_end_is_not_taken_back")) s.ending else s.waiting
    ends.exists(id => rule("an_end_is_the_calls") or s.isHolding(id))
  }

  action takesOver(p: Program): bool = all {
    canChange,
    s.phase == Live,
    s.held != Unheld,
    not(isEnding),
    isFree(p),
    val taken = s.holding(p)
    s' = {
      ...taken,
      sockets: taken.sockets.union(Set(taken.holds)),
      greeting: taken.greeting.set(p, taken.said(taken.holds)),
    },
  }

  action opens(p: Program, id: int): bool = all {
    s.owns(p).union(s.tries(p)).contains(id),
    s.isHolding(id),
    not(s.sockets.contains(id)),
    s.greeting.get(p) == NoReply,
    s' = {
      ...s,
      sockets: s.sockets.union(Set(id)),
      greeting: s.greeting.set(p, s.said(id)),
      foreign: s.foreign or s.isForeign(p, id),
    },
  }

  action closes(id: int): bool = all {
    s.sockets.contains(id),
    not(s.isHolding(id)),
    s' = { ...s, sockets: s.sockets.exclude(Set(id)) },
  }

  def passes(id: int): bool = and {
    s.sockets.contains(id),
    s.phase == Live,
    s.isHolding(id) or not(rule("audio_follows_the_hold")),
  }

  action speaks(id: int): bool = all {
    passes(id),
    not(s.spoke.contains(id)) or not(s.isHolding(id)),
    s' = {
      ...s,
      spoke: s.spoke.union(Set(id)),
      spokeLate: s.spokeLate or not(s.isHolding(id)),
    },
  }

  action hears(id: int): bool = all {
    passes(id),
    not(s.heard.contains(id)) or not(s.isHolding(id)),
    s' = {
      ...s,
      heard: s.heard.union(Set(id)),
      heardLate: s.heardLate or not(s.isHolding(id)),
    },
  }

  action ends(p: Program, id: int): bool = all {
    s.phase == Ringing or s.phase == Live,
    s.owns(p).contains(id),
    s.isHolding(id),
    not(s.ending.contains(id)),
    s' = {
      ...s,
      ending: s.ending.union(Set(id)),
      waiting: s.waiting.union(Set(id)),
      foreign: s.foreign or s.isForeign(p, id),
    },
  }

  action declines: bool = all {
    s.phase == Ringing,
    s.held == Unheld,
    not(s.ending.contains(A_DECLINE)),
    s' = {
      ...s,
      ending: s.ending.union(Set(A_DECLINE)),
      waiting: s.waiting.union(Set(A_DECLINE)),
    },
  }

  action endIsRefused(id: int): bool = all {
    s.waiting.contains(id),
    s' = {
      ...s,
      ending: s.ending.exclude(Set(id)),
      waiting: s.waiting.exclude(Set(id)),
    },
  }

  action endStands(id: int): bool = all {
    s.waiting.contains(id),
    s' = { ...s, waiting: s.waiting.exclude(Set(id)) },
  }

  action endWorks(id: int): bool = all {
    canChange,
    s.ending.contains(id),
    s.phase == Ringing or s.phase == Live,
    s' = {
      ...s,
      phase: Over,
      held: Unheld,
      endedLate: s.endedLate or (s.held != Unheld and not(s.isHolding(id))),
    }.changed(),
  }

  action otherPartyEnds: bool = all {
    canChange,
    s.phase == Ringing or s.phase == Live,
    s' = { ...s, phase: Over, held: Unheld }.changed(),
  }

  action writes(p: Program): bool = all {
    s.reply.get(p) == Nothing,
    s.owed.get(p) != NoReply,
    s' = {
      ...s,
      owed: s.owed.set(p, NoReply),
      reply: s.reply.set(p, s.written(s.owed.get(p))),
    },
  }

  action greets(p: Program): bool = all {
    s.hello.get(p) == Nothing,
    s.greeting.get(p) != NoReply,
    s' = {
      ...s,
      greeting: s.greeting.set(p, NoReply),
      hello: s.hello.set(p, s.written(s.greeting.get(p))),
    },
  }

  action eventLeaves(p: Program): bool = all {
    s.event.get(p) == Nothing,
    s.rev > s.knows.get(p).rev,
    s' = { ...s, event: s.event.set(p, Shows(s.fact())) },
  }

  action eventArrives(p: Program): bool = all {
    s.event.get(p) != Nothing,
    s' = { ...s, event: s.event.set(p, Nothing) }.learns(p, s.event.get(p)),
  }

  action replyArrives(p: Program): bool = all {
    s.reply.get(p) != Nothing,
    s' = { ...s, reply: s.reply.set(p, Nothing) }.learns(p, s.reply.get(p)),
  }

  action helloArrives(p: Program): bool = all {
    s.hello.get(p) != Nothing,
    s' = { ...s, hello: s.hello.set(p, Nothing) }.learns(p, s.hello.get(p)),
  }

  action step: bool = {
    nondet p = PROGRAMS.oneOf()
    nondet id = A_DECLINE.to(MAX_CHANGES).oneOf()
    any {
      rings,
      dials,
      answers(p),
      connects,
      releases,
      takesOver(p),
      opens(p, id),
      closes(id),
      speaks(id),
      hears(id),
      ends(p, id),
      declines,
      endIsRefused(id),
      endStands(id),
      endWorks(id),
      otherPartyEnds,
      writes(p),
      greets(p),
      eventLeaves(p),
      eventArrives(p),
      replyArrives(p),
      helloArrives(p),
    }
  }

  val aHoldIsReadFromTheNewestFact: bool = PROGRAMS.forall(p =>
    s.owns(p).subseteq(shownTo(s.knows.get(p), KEY.get(p))))
  val aProgramUsesItsOwnHold: bool = not(s.foreign)
  val noAudioPassesAnEarlierHold: bool = not(s.spokeLate) and not(s.heardLate)
  val anEndEndsNoCallOfAnotherHold: bool = not(s.endedLate)
  pure def showsItsHold(told: Told): bool = match told {
    | SaysHeld(held) => ids(held.fact.held) == Set(held.of)
    | _ => true
  }

  val whatSaysHeldShowsItsHold: bool =
    PROGRAMS.forall(p => showsItsHold(s.reply.get(p)) and showsItsHold(s.hello.get(p)))

  def isLate(p: Program, told: Told): bool = match told {
    | Shows(seen) => seen.rev < s.knows.get(p).rev
    | SaysHeld(held) => held.fact.rev < s.knows.get(p).rev
    | _ => false
  }

  val reachedTake: bool = s.phase == Live and s.holds == 2
  val reachedOldSocket: bool = s.sockets.exists(id => not(s.isHolding(id))) and s.phase == Live
  val reachedTwoSockets: bool = s.sockets.size() == 2
  val reachedAudio: bool = s.spoke != Set() and s.heard != Set()
  val reachedLateHeld: bool = PROGRAMS.exists(p => isLate(p, s.hello.get(p)))
  val reachedLateReply: bool = PROGRAMS.exists(p => isLate(p, s.reply.get(p)))
  val reachedLateEvent: bool = PROGRAMS.exists(p => isLate(p, s.event.get(p)))
  val reachedDialReplyAfterTheTake: bool =
    s.reply.get(DIALER) == SaysDialed(Unheld) and s.dial != NoDial and s.phase == Live
  val reachedOldDialReplyAfterTheTake: bool = and {
    s.holds == 2,
    s.reply.get(DIALER) != Nothing,
    s.reply.get(DIALER) != SaysDialed(Unheld),
    s.dial != NoDial,
    s.knows.get(DIALER).rev == s.rev,
  }
  val reachedDialOfOneHeldByAnother: bool = and {
    s.knows.get(DIALER).dial == DialOf(KEY.get(DIALER)),
    ids(s.knows.get(DIALER).held) != Set(),
    shownTo(s.knows.get(DIALER), KEY.get(DIALER)) == Set(),
  }
  val reachedRelease: bool = s.phase == Ringing and s.held == Unheld and s.holds > 0
  val reachedWayIn: bool = PROGRAMS.exists(p => s.tries(p) != Set())
  val reachedEndByItsHolder: bool = s.phase == Over and s.ending != Set()
  val reachedEndThatStands: bool = s.phase == Live and s.ending != Set() and s.waiting == Set()
  val reachedDeclineThatStands: bool =
    s.phase == Ringing and s.ending.contains(A_DECLINE) and s.waiting == Set()
  val reachedEndThatOutlivesItsHold: bool =
    s.phase == Ringing and s.held == Unheld and s.holds > 0 and s.ending != Set()
  val reachedAnswerAfterARefusedEnd: bool =
    s.phase == Ringing and s.holds == 2 and s.ending == Set()
  val reachedTakeAfterARefusedEnd: bool = s.phase == Live and s.holds == 2 and s.ending == Set()
}

module call_handover_as_written {
  import call_handover(
    PROGRAMS = Set("a", "b"),
    KEY = Map("a" -> "k", "b" -> "j"),
    DIALER = "a",
    MAX_CHANGES = 4,
    LEFT_OUT = Set(),
  ).*
}
