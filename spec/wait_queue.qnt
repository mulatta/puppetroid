module wait_queue {
  type Party = str

  const PARTIES: Set[Party]
  const FIFO: bool

  pure val NOBODY: Party = "nobody"
  pure val IDLE_STOP: Party = "idle stop"

  var holder: Party
  var waiting: List[Party]
  var ahead: Party -> Set[Party]
  var overtaken: bool

  def waits(p: Party): bool = waiting.indices().exists(i => waiting[i] == p)

  pure def without(l: List[Party], i: int): List[Party] =
    l.slice(0, i).concat(l.slice(i + 1, l.length()))

  action init = all {
    holder' = NOBODY,
    waiting' = [],
    ahead' = PARTIES.mapBy(_ => Set()),
    overtaken' = false,
  }

  action ask(p: Party): bool = all {
    not(waits(p)),
    holder != p or p == "reconcile",
    waiting' = waiting.append(p),
    ahead' = ahead.set(p, waiting.foldl(Set(), (before, q) => before.union(Set(q)))),
    holder' = holder,
    overtaken' = overtaken,
  }

  action grantAt(i: int): bool = all {
    holder == NOBODY,
    waiting.indices().contains(i),
    FIFO implies i == 0,
    holder' = waiting[i],
    waiting' = waiting.without(i),
    ahead' = ahead.keys().mapBy(p =>
      if (p == waiting[i]) Set() else ahead.get(p).exclude(Set(waiting[i]))
    ),
    overtaken' = (overtaken or ahead.get(waiting[i]) != Set()),
  }

  action grant: bool = {
    nondet i = 0.to(PARTIES.size() - 1).oneOf()
    grantAt(i)
  }

  action finish: bool = all {
    holder != NOBODY,
    holder' = NOBODY,
    waiting' = waiting,
    ahead' = ahead,
    overtaken' = overtaken,
  }

  action withdraw(p: Party): bool = {
    nondet i = 0.to(PARTIES.size() - 1).oneOf()
    all {
      p != "reconcile",
      waiting.indices().contains(i),
      waiting[i] == p,
      waiting' = waiting.without(i),
      ahead' = ahead.keys().mapBy(q => if (q == p) Set() else ahead.get(q).exclude(Set(p))),
      holder' = holder,
      overtaken' = overtaken,
    }
  }

  action coolDown: bool = all {
    holder == NOBODY,
    waiting == [],
    holder' = IDLE_STOP,
    waiting' = waiting,
    ahead' = ahead,
    overtaken' = overtaken,
  }

  action step: bool = {
    nondet p = PARTIES.oneOf()
    any {
      ask(p),
      grant,
      finish,
      withdraw(p),
      coolDown,
    }
  }

  val inOrder: bool = not(overtaken)

  temporal holdersFinish = and {
    weakFair(grant, (holder, waiting, ahead, overtaken)),
    weakFair(finish, (holder, waiting, ahead, overtaken)),
  }

  temporal everyWaiterGetsTheTurn = holdersFinish implies PARTIES.forall(p =>
    always(waits(p) implies eventually(not(waits(p))))
  )

  val reachedFullQueue: bool = waiting.length() == PARTIES.size()
  val reachedRunAskedDuringRun: bool = holder == "reconcile" and waits("reconcile")
}

module wait_queue_as_coded {
  import wait_queue(
    PARTIES = Set("reconcile", "lease", "other lease", "op", "action"),
    FIFO = true,
  ).*
}
