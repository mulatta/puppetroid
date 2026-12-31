module wait_queue {
  type Party = str

  const PARTIES: Set[Party]
  const AGENT_OPS: Set[Party]
  const CLI_LEASES: Set[Party]
  const FIFO: bool
  const HOLD_ENDS_BEHIND: bool

  pure val NOBODY: Party = "nobody"
  pure val IDLE_STOP: Party = "idle stop"

  var holder: Party
  var held: bool
  var waiting: List[Party]
  var ahead: Party -> Set[Party]
  var owed: Set[Party]
  var overtaken: bool
  var overdue: bool

  def waits(p: Party): bool = waiting.indices().exists(i => waiting[i] == p)

  pure def without(l: List[Party], i: int): List[Party] =
    l.slice(0, i).concat(l.slice(i + 1, l.length()))

  pure def members(l: List[Party]): Set[Party] = l.foldl(Set(), (found, p) => found.union(Set(p)))

  pure def before(l: List[Party], p: Party): Set[Party] =
    l.foldl({ found: Set(), past: false }, (seen, q) =>
      if (seen.past or q == p) { ...seen, past: true }
      else { ...seen, found: seen.found.union(Set(q)) }
    ).found

  pure def firstOf(l: List[Party], among: Set[Party]): int =
    l.indices().fold(-1, (first, i) =>
      if (among.contains(l[i]) and (first == -1 or i < first)) i else first)

  pure def granted(l: List[Party], inHold: bool): int = {
    val lease = l.firstOf(CLI_LEASES)
    if (not(inHold)) l.firstOf(PARTIES)
    else if (lease != -1) lease
    else l.firstOf(AGENT_OPS)
  }

  pure def othersFirst(l: List[Party]): List[Party] =
    if (HOLD_ENDS_BEHIND)
      l.select(p => not(AGENT_OPS.contains(p))).concat(l.select(p => AGENT_OPS.contains(p)))
    else l

  action init = all {
    holder' = NOBODY,
    held' = false,
    waiting' = [],
    ahead' = PARTIES.mapBy(_ => Set()),
    owed' = Set(),
    overtaken' = false,
    overdue' = false,
  }

  action ask(p: Party): bool = all {
    not(waits(p)),
    holder != p or p == "reconcile",
    waiting' = waiting.append(p),
    ahead' = ahead.set(p, waiting.members()),
    holder' = holder,
    held' = held,
    owed' = owed,
    overtaken' = overtaken,
    overdue' = overdue,
  }

  action queueIs(l: List[Party], inHold: bool): bool = all {
    held' = inHold,
    waiting' = l,
    ahead' = ahead.keys().mapBy(p => if (l.members().contains(p)) l.before(p) else Set()),
  }

  action grantAt(i: int): bool = all {
    holder == NOBODY,
    waiting.indices().contains(i),
    FIFO implies i == granted(waiting, held),
    val p = waiting[i]
    val rest = waiting.without(i)
    val ends = held and not(AGENT_OPS.contains(p))
    all {
      holder' = p,
      queueIs(if (ends) othersFirst(rest) else rest, AGENT_OPS.contains(p)),
      owed' = (if (ends) rest.members().exclude(AGENT_OPS) else owed.exclude(Set(p))),
      overtaken' = (overtaken or (not(held) and ahead.get(p) != Set())),
      overdue' = (overdue or (AGENT_OPS.contains(p) and not(held) and owed != Set())),
    }
  }

  action grant: bool = {
    nondet i = 0.to(PARTIES.size() - 1).oneOf()
    grantAt(i)
  }

  action finish: bool = all {
    holder != NOBODY,
    holder' = NOBODY,
    held' = held,
    waiting' = waiting,
    ahead' = ahead,
    owed' = owed,
    overtaken' = overtaken,
    overdue' = overdue,
  }

  action holdEnds: bool = all {
    held,
    queueIs(othersFirst(waiting), false),
    owed' = waiting.members().exclude(AGENT_OPS),
    holder' = holder,
    overtaken' = overtaken,
    overdue' = overdue,
  }

  action withdraw(p: Party): bool = {
    nondet i = 0.to(PARTIES.size() - 1).oneOf()
    all {
      p != "reconcile",
      waiting.indices().contains(i),
      waiting[i] == p,
      queueIs(waiting.without(i), held),
      owed' = owed.exclude(Set(p)),
      holder' = holder,
      overtaken' = overtaken,
      overdue' = overdue,
    }
  }

  action coolDown: bool = all {
    holder == NOBODY,
    granted(waiting, held) == -1,
    holder' = IDLE_STOP,
    held' = held,
    waiting' = waiting,
    ahead' = ahead,
    owed' = owed,
    overtaken' = overtaken,
    overdue' = overdue,
  }

  action step: bool = {
    nondet p = PARTIES.oneOf()
    any {
      ask(p),
      grant,
      finish,
      holdEnds,
      withdraw(p),
      coolDown,
    }
  }

  val inOrder: bool = not(overtaken)
  val whoWaitedGoesBeforeTheAgent: bool = not(overdue)

  temporal holdersFinish = and {
    weakFair(grant, (holder, held, waiting, ahead, owed, overtaken, overdue)),
    weakFair(finish, (holder, held, waiting, ahead, owed, overtaken, overdue)),
    weakFair(holdEnds, (holder, held, waiting, ahead, owed, overtaken, overdue)),
  }

  temporal everyWaiterGetsTheTurn = holdersFinish implies PARTIES.forall(p =>
    always(waits(p) implies eventually(not(waits(p))))
  )

  val reachedFullQueue: bool = waiting.length() == PARTIES.size()
  val reachedRunAskedDuringRun: bool = holder == "reconcile" and waits("reconcile")
  val reachedRunThatWaitsForAHold: bool = holder == NOBODY and held and waits("reconcile")
  val reachedOpBehindWhoWaited: bool = owed != Set() and AGENT_OPS.exists(p => waits(p))
}

module wait_queue_as_coded {
  import wait_queue(
    PARTIES = Set("reconcile", "lease", "cli lease", "op", "next op"),
    AGENT_OPS = Set("op", "next op"),
    CLI_LEASES = Set("cli lease"),
    FIFO = true,
    HOLD_ENDS_BEHIND = true,
  ).*
}
