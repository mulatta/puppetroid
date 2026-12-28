module call_order {
  type Rule = str
  type Id = str

  const IDS: Set[Id]
  const MAX_CHANGES: int
  const MAX_RUNS: int
  const LEFT_OUT: Set[Rule]

  type Fact = { runs: int, rev: int, seq: int, began: int, on: bool }
  type Shown = { id: Id, fact: Fact }
  type Told =
    | Nothing
    | OneCall(Shown)
    | NoSuchCall(Shown)
    | Calls({ at: Fact, has: Set[Shown] })

  type World = {
    runs: int,
    rev: int,
    seq: int,
    began: int,
    calls: Id -> Fact,
    known: Id -> Fact,
    ended: Id -> Fact,
    event: Told,
    reply: Told,
    since: int,
    newest: Id -> Fact,
    newestEnd: Id -> int,
  }

  var s: World

  pure def rule(name: Rule): bool = not(LEFT_OUT.contains(name))

  pure val NONE: Fact = { runs: 1, rev: 0, seq: 0, began: 0, on: false }

  pure def isLater(a: Fact, b: Fact): bool =
    a.runs > b.runs or (a.runs == b.runs and a.rev > b.rev)

  pure def shownRun(runs: int): int =
    if (not(rule("the_run_is_kept"))) 1
    else if (not(rule("a_run_is_used_once")) and runs > 2) 1
    else runs

  pure def shown(fact: Fact): Fact = { ...fact, runs: shownRun(fact.runs) }

  pure def now(w: World): Fact =
    shown({ runs: w.runs, rev: w.rev, seq: w.seq, began: w.began, on: false })

  pure def called(w: World, id: Id): Shown = { id: id, fact: shown(w.calls.get(id)) }

  pure def listed(w: World): Told =
    Calls({ at: w.now(), has: IDS.filter(id => w.calls.get(id).on).map(id => w.called(id)) })

  pure def changed(w: World, id: Id, on: bool): World = {
    ...w,
    rev: w.rev + 1,
    seq: w.seq + 1,
    calls: w.calls.set(
      id,
      { runs: w.runs, rev: w.rev + 1, seq: w.seq + 1, began: w.began, on: on }
    ),
  }

  pure def kept(mine: Fact, told: Fact): Fact =
    if (not(rule("keep_the_larger")) or isLater(told, mine)) told else mine

  pure def lacked(mine: Fact, at: Fact): Fact =
    if (rule("an_absence_has_a_revision")) kept(mine, at) else at

  pure def sees(w: World, at: Fact): World = {
    val start = { ...at, rev: 0, seq: at.began, on: false }
    val drops = rule("a_larger_run_drops_every_call")
    {
      ...w,
      known: IDS.mapBy(id => {
        val mine = w.known.get(id)
        if (drops and isLater(start, mine)) start else mine
      }),
      ended: IDS.mapBy(id => {
        val mine = w.ended.get(id)
        if (drops and at.runs > mine.runs) { ...NONE, runs: at.runs } else mine
      }),
      since: if (at.began > w.since) at.began else w.since,
      newest: IDS.mapBy(id => {
        val last = w.newest.get(id)
        if (at.began > last.seq) start else last
      }),
      newestEnd: IDS.mapBy(id => {
        val last = w.newestEnd.get(id)
        if (at.began > last) 0 else last
      }),
    }
  }

  pure def learnsCall(w: World, id: Id, fact: Fact): World = {
    val mine = w.known.get(id)
    val end = w.ended.get(id)
    val keepsTheEnd = and {
      not(fact.on),
      isLater(fact, end),
      rule("an_end_outlives_a_list") or isLater(fact, mine),
    }
    {
      ...w,
      known: w.known.set(id, kept(mine, fact)),
      ended: if (keepsTheEnd) w.ended.set(id, fact) else w.ended,
      newest: w.newest.setBy(id, last => if (fact.seq > last.seq) fact else last),
      newestEnd: w.newestEnd.setBy(id, last =>
        if (not(fact.on) and fact.seq >= w.since and fact.seq > last) fact.seq else last),
    }
  }

  pure def heard(w: World, id: Id, at: Fact): World =
    { ...w, newest: w.newest.setBy(id, last => if (at.seq > last.seq) at else last) }

  pure def learnsAbsence(w: World, id: Id, at: Fact): World =
    { ...w, known: w.known.setBy(id, mine => lacked(mine, at)) }.heard(id, at)

  pure def forgets(w: World, id: Id, at: Fact): World = {
    ...w,
    known: w.known.setBy(id, mine =>
      if (mine.on and not(isLater(mine, at))) { ...NONE, runs: mine.runs, began: mine.began }
      else mine),
  }.heard(id, at)

  pure def learnsList(w: World, at: Fact, has: Set[Shown]): World =
    IDS.fold(w, (u, id) => {
      val entries = has.filter(one => one.id == id)
      if (entries != Set()) entries.fold(u, (v, one) => v.learnsCall(id, one.fact))
      else if (rule("a_list_is_kept")) u.learnsAbsence(id, at)
      else u.forgets(id, at)
    })

  pure def learnsNoSuchCall(w: World, one: Shown): World =
    IDS.fold(w, (u, id) =>
      if (id == one.id) u.learnsAbsence(id, one.fact)
      else if (rule("a_not_found_denies_one_call")) u
      else { ...u, known: u.known.setBy(id, mine => lacked(mine, one.fact)) })

  pure def learns(w: World, told: Told): World = match told {
    | Nothing => w
    | OneCall(one) => w.sees(one.fact).learnsCall(one.id, one.fact)
    | NoSuchCall(one) => w.sees(one.fact).learnsNoSuchCall(one)
    | Calls(list) => w.sees(list.at).learnsList(list.at, list.has)
  }

  pure val START: World = {
    runs: 1,
    rev: 0,
    seq: 0,
    began: 0,
    calls: IDS.mapBy(_ => NONE),
    known: IDS.mapBy(_ => NONE),
    ended: IDS.mapBy(_ => NONE),
    event: Nothing,
    reply: Nothing,
    since: 0,
    newest: IDS.mapBy(_ => NONE),
    newestEnd: IDS.mapBy(_ => 0),
  }

  action init = s' = START

  def canChange: bool = s.seq < MAX_CHANGES

  def isOn(id: Id): bool = s.calls.get(id).on

  def isKnown(id: Id): bool = s.calls.get(id).rev > 0

  action callShows(id: Id): bool = all {
    canChange,
    not(isKnown(id)),
    s' = s.changed(id, true),
  }

  action callChanges(id: Id): bool = all {
    canChange,
    isOn(id),
    s' = s.changed(id, true),
  }

  action listChanges(id: Id): bool = all {
    canChange,
    isOn(id),
    s' = if (rule("a_change_takes_a_revision")) s.changed(id, true)
      else {
        ...s,
        seq: s.seq + 1,
        calls: s.calls.setBy(id, call => { ...call, seq: s.seq + 1 }),
      },
  }

  action callEnds(id: Id): bool = all {
    canChange,
    isOn(id),
    s' = s.changed(id, false),
  }

  action callComesBack(id: Id): bool = all {
    canChange,
    isKnown(id),
    not(isOn(id)),
    s' = if (rule("one_counter_for_all_calls")) s.changed(id, true)
      else {
        ...s,
        seq: s.seq + 1,
        calls: s.calls.set(
          id,
          { runs: s.runs, rev: 1, seq: s.seq + 1, began: s.began, on: true }
        ),
      },
  }

  action restarts: bool = all {
    canChange,
    s.runs < MAX_RUNS,
    s' = {
      ...s,
      runs: s.runs + 1,
      rev: 0,
      seq: s.seq + 1,
      began: s.seq + 1,
      calls: IDS.mapBy(_ => { ...NONE, runs: s.runs + 1, began: s.seq + 1 }),
    },
  }

  action eventLeaves(id: Id): bool = all {
    s.event == Nothing,
    isKnown(id),
    s' = { ...s, event: OneCall(s.called(id)) },
  }

  action streamBegins: bool = all {
    s.event == Nothing,
    s' = { ...s, event: s.listed() },
  }

  action replyLeaves(id: Id): bool = all {
    s.reply == Nothing,
    isKnown(id),
    s' = { ...s, reply: OneCall(s.called(id)) },
  }

  action notFoundLeaves(id: Id): bool = all {
    s.reply == Nothing,
    not(isOn(id)),
    s' = { ...s, reply: NoSuchCall({ id: id, fact: s.now() }) },
  }

  action listLeaves: bool = all {
    s.reply == Nothing,
    s' = { ...s, reply: s.listed() },
  }

  action eventArrives: bool = all {
    s.event != Nothing,
    s' = { ...s, event: Nothing }.learns(s.event),
  }

  action replyArrives: bool = all {
    s.reply != Nothing,
    s' = { ...s, reply: Nothing }.learns(s.reply),
  }

  action step: bool = {
    nondet id = IDS.oneOf()
    any {
      callShows(id),
      callChanges(id),
      listChanges(id),
      callEnds(id),
      callComesBack(id),
      restarts,
      eventLeaves(id),
      streamBegins,
      replyLeaves(id),
      notFoundLeaves(id),
      listLeaves,
      eventArrives,
      replyArrives,
    }
  }

  pure def saidOf(told: Told, id: Id): Set[Fact] = match told {
    | Nothing => Set()
    | OneCall(one) => if (one.id == id) Set(one.fact) else Set()
    | NoSuchCall(one) => if (one.id == id) Set(one.fact) else Set()
    | Calls(list) => {
        val entries = list.has.filter(one => one.id == id).map(one => one.fact)
        if (entries != Set()) entries else Set(list.at)
      }
  }

  def travelling(id: Id): Set[Fact] = saidOf(s.event, id).union(saidOf(s.reply, id))

  val theNewestIsKept: bool = IDS.forall(id => {
    val mine = s.known.get(id)
    val last = s.newest.get(id)
    mine.on == last.on and (mine.on implies mine.seq == last.seq)
  })
  val theNewestEndIsKept: bool = IDS.forall(id => s.ended.get(id).seq == s.newestEnd.get(id))
  val aLaterPairIsALaterChange: bool = IDS.forall(id => {
    val mine = s.known.get(id)
    travelling(id).forall(told => and {
      isLater(told, mine) implies told.seq > mine.seq,
      isLater(mine, told) implies mine.seq > told.seq,
    })
  })

  val lists: Set[Told] = Set(s.event, s.reply).filter(told => match told {
    | Calls(_) => true
    | _ => false
  })
  def isLackedByAList(id: Id): bool = lists.exists(told => match told {
    | Calls(list) => not(list.has.exists(one => one.id == id))
    | _ => false
  })

  val reachedCall: bool = IDS.exists(id => isOn(id) and s.calls.get(id).rev == 1 and s.runs == 1)
  val reachedTwoCalls: bool = IDS.forall(id => isOn(id))
  val reachedEnd: bool = IDS.exists(id => isKnown(id) and not(isOn(id)))
  val reachedCallBackAfterAKnownEnd: bool = IDS.exists(id => and {
    isOn(id),
    s.ended.get(id).rev > 0,
    s.ended.get(id).runs == s.runs,
  })
  val reachedRestart: bool = s.runs > 1
  val reachedCallOfALaterRun: bool = s.runs > 1 and IDS.exists(id => isOn(id))
  val reachedLateFact: bool =
    IDS.exists(id => travelling(id).exists(told => told.seq < s.known.get(id).seq))
  val reachedLateFactOfAnEarlierRun: bool =
    IDS.exists(id => travelling(id).exists(told => told.runs < s.known.get(id).runs))
  val reachedNewerFact: bool =
    IDS.exists(id => travelling(id).exists(told => told.seq > s.known.get(id).seq))
  val reachedListThatLacksAKnownCall: bool =
    IDS.exists(id => s.known.get(id).on and isLackedByAList(id))
  val reachedListThatLacksACallNeverSeen: bool =
    IDS.exists(id => isKnown(id) and s.newest.get(id).seq == s.since and isLackedByAList(id))
  val reachedLateCallAfterAList: bool = IDS.exists(id => and {
    not(s.known.get(id).on),
    s.known.get(id).rev > 0,
    travelling(id).exists(told => told.on and not(isLater(told, s.known.get(id)))),
  })
  val reachedEndUnderAList: bool = IDS.exists(id => and {
    s.ended.get(id).rev > 0,
    isLater(s.known.get(id), s.ended.get(id)),
    not(s.known.get(id).on),
  })
  val reachedNotFound: bool = Set(s.event, s.reply).exists(told => match told {
    | NoSuchCall(_) => true
    | _ => false
  })
}

module call_order_as_written {
  import call_order(IDS = Set("c", "d"), MAX_CHANGES = 6, MAX_RUNS = 2, LEFT_OUT = Set()).*
}
