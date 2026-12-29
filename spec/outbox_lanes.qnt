module outbox_lanes {
  type Item = str
  type Chat = str

  const FILES: Set[Item]
  const REACH_THE_PHONE: Set[Item]
  const TEXTS: Set[Item]
  const CHAT: Item -> Chat
  const LIMIT: int
  const TEXTS_LEAVE_A_SLOT: bool
  const ENDED_FILE_GIVES_ITS_SLOT_UP: bool
  const TIMES_OUTLIVE_A_FULL_LIMIT: bool
  const TIMES_OUTLIVE_A_LINK: bool
  const NEW_FILES_GO_BEHIND: bool

  type World = {
    line: List[Item],
    state: Item -> str,
    counted: Set[Item],
    used: int,
    turn: Item,
    file: Item,
    text: Item,
    ready: List[Item],
    resting: List[Item],
    linked: bool,
  }

  var s: World

  pure val NOBODY: Item = "nobody"
  pure val ITEMS: Set[Item] = FILES.union(TEXTS)

  pure def has(l: List[Item], i: Item): bool = l.indices().exists(n => l[n] == i)
  pure def place(l: List[Item], i: Item): int =
    l.indices().fold(-1, (found, n) => if (l[n] == i) n else found)
  pure def without(l: List[Item], gone: Set[Item]): List[Item] =
    l.select(i => not(gone.contains(i)))
  pure def firstOf(l: List[Item]): Item = if (l == []) NOBODY else l[0]

  pure def earlier(w: World, i: Item, j: Item): bool =
    w.line.has(i) and w.line.place(i) < w.line.place(j)

  pure def is(w: World, i: Item, states: Set[str]): bool =
    ITEMS.contains(i) and states.contains(w.state.get(i))

  pure def canLeave(w: World, i: Item): bool = and {
    w.is(i, Set("queued")),
    ITEMS.forall(j => (w.earlier(j, i) and CHAT.get(j) == CHAT.get(i))
      implies not(w.is(j, Set("queued", "sending")))),
  }

  pure def count(w: World): int = w.used + w.counted.size()

  pure def slotsLeftToTheFile(w: World, t: Item): int =
    if (and {
      TEXTS_LEAVE_A_SLOT,
      w.earlier(w.turn, t),
      w.is(w.turn, if (ENDED_FILE_GIVES_ITS_SLOT_UP) Set("queued") else Set("queued", "ended")),
    }) 1 else 0

  pure def textMayGo(w: World, t: Item): bool =
    w.canLeave(t) and w.count() < LIMIT - w.slotsLeftToTheFile(t)

  pure def withTimes(w: World, ready: List[Item], resting: List[Item]): World =
    { ...w, ready: ready, resting: resting }

  pure def canGo(w: World): List[Item] = {
    val seen = w.ready.select(f => w.canLeave(f))
    val unseen = w.line.select(f => and {
      FILES.contains(f),
      w.canLeave(f),
      not(w.ready.has(f)),
      not(w.resting.has(f)),
    })
    if (NEW_FILES_GO_BEHIND) seen.concat(unseen) else unseen.concat(seen)
  }

  pure def swept(w: World): World = {
    val gone = ITEMS.filter(i => w.is(i, Set("ended")) and w.turn != i and w.file != i)
    { ...w,
      line: w.line.without(gone),
      state: ITEMS.mapBy(i => if (gone.contains(i)) "new" else w.state.get(i)),
      ready: w.ready.without(gone),
      resting: w.resting.without(gone),
    }
  }

  pure def claimed(w: World, i: Item): World =
    { ...w, state: w.state.set(i, "sending"), counted: w.counted.union(Set(i)) }

  pure def ended(w: World, i: Item): World = { ...w,
    state: w.state.set(i, "ended"),
    counted: w.counted.exclude(Set(i)),
    used: if (w.counted.contains(i)) w.used + 1 else w.used,
  }

  pure def queuedAgain(w: World, i: Item): World =
    { ...w, state: w.state.set(i, "queued"), counted: w.counted.exclude(Set(i)) }

  pure def tryIsOver(w: World): World = { ...w,
    turn: NOBODY,
    file: NOBODY,
    ready: w.ready.without(Set(w.file)),
    resting: w.resting.append(w.file),
  }.swept()

  action init = s' = {
    line: [],
    state: ITEMS.mapBy(_ => "new"),
    counted: Set(),
    used: 0,
    turn: NOBODY,
    file: NOBODY,
    text: NOBODY,
    ready: [],
    resting: [],
    linked: true,
  }

  action arrive(i: Item): bool = all {
    s.is(i, Set("new")),
    s' = { ...s, line: s.line.append(i), state: s.state.set(i, "queued") },
  }

  action expireOrDeny(i: Item): bool = all {
    s.is(i, Set("queued")),
    s' = { ...s, state: s.state.set(i, "ended") }.swept(),
  }

  action pickFile: bool = all {
    s.linked,
    s.file == NOBODY,
    val full = s.count() >= LIMIT
    val w = if (full and not(TIMES_OUTLIVE_A_FULL_LIMIT)) s.withTimes([], []) else s
    val chosen = w.canGo().firstOf()
    s' = { ...w,
      turn: chosen,
      file: if (full) NOBODY else chosen,
      ready: if (NEW_FILES_GO_BEHIND) w.canGo() else w.ready,
    }.swept(),
  }

  action tryFails: bool = all {
    s.file != NOBODY,
    not(s.is(s.file, Set("sending"))),
    s' = s.tryIsOver(),
  }

  action askForTheClaim(f: Item): bool = all {
    s.file == f,
    not(s.is(f, Set("sending"))),
    s' = if (s.canLeave(f) and s.count() < LIMIT) s.claimed(f) else s.tryIsOver(),
  }

  action fileSettles: bool = all {
    s.is(s.file, Set("sending")),
    s' = s.ended(s.file).tryIsOver(),
  }

  action fileGoesAgain: bool = all {
    s.is(s.file, Set("sending")),
    s' = s.queuedAgain(s.file).tryIsOver(),
  }

  action waitEnds: bool = all {
    s.resting != [],
    s' = s.withTimes(s.ready.append(s.resting[0]), s.resting.tail()),
  }

  action loseLink: bool = all {
    s.linked,
    val w = if (s.file == NOBODY or s.is(s.file, Set("sending"))) s else s.tryIsOver()
    s' = { ...w, linked: false },
  }

  action newLink: bool = all {
    not(s.linked),
    s.file == NOBODY,
    s.text == NOBODY,
    val w = if (TIMES_OUTLIVE_A_LINK) s else s.withTimes([], [])
    s' = { ...w, linked: true },
  }

  action claimText: bool = {
    val chosen = s.line.select(t => TEXTS.contains(t) and s.textMayGo(t)).firstOf()
    all {
      s.linked,
      s.text == NOBODY,
      chosen != NOBODY,
      s' = { ...s.claimed(chosen), text: chosen },
    }
  }

  action textSettles: bool = all {
    s.text != NOBODY,
    s' = { ...s.ended(s.text), text: NOBODY }.swept(),
  }

  action textGoesAgain: bool = all {
    s.text != NOBODY,
    s' = { ...s.queuedAgain(s.text), text: NOBODY },
  }

  action windowPasses(i: Item): bool = all {
    s.counted.contains(i),
    s' = { ...s, counted: s.counted.exclude(Set(i)) },
  }

  action windowPassesAnEndedSend: bool = all {
    s.used > 0,
    s' = { ...s, used: s.used - 1 },
  }

  action step: bool = {
    nondet i = ITEMS.oneOf()
    any {
      arrive(i),
      expireOrDeny(i),
      pickFile,
      tryFails,
      askForTheClaim(i),
      fileSettles,
      fileGoesAgain,
      waitEnds,
      loseLink,
      newLink,
      claimText,
      textSettles,
      textGoesAgain,
      windowPasses(i),
      windowPassesAnEndedSend,
    }
  }

  val limitIsKept: bool = s.count() <= LIMIT

  val orderWithinChat: bool = ITEMS.forall(i => ITEMS.forall(j => and {
    s.earlier(i, j),
    CHAT.get(i) == CHAT.get(j),
    s.is(i, Set("queued", "sending")),
  } implies not(s.is(j, Set("sending")))))

  val onlyAWaitingFileHoldsASlot: bool = TEXTS.forall(t =>
    (s.canLeave(t) and s.count() < LIMIT and not(s.textMayGo(t))) implies
      (s.is(s.turn, Set("queued")) and s.earlier(s.turn, t)))

  temporal fairness = and {
    strongFair(pickFile, s),
    weakFair(newLink, s),
    weakFair(tryFails, s),
    REACH_THE_PHONE.forall(f => strongFair(askForTheClaim(f), s)),
    weakFair(any { fileSettles, fileGoesAgain }, s),
    weakFair(waitEnds, s),
    strongFair(claimText, s),
    weakFair(any { textSettles, textGoesAgain }, s),
    strongFair(textSettles, s),
    ITEMS.forall(i => weakFair(windowPasses(i), s)),
    weakFair(windowPassesAnEndedSend, s),
  }

  temporal filesGetTheirClaim = fairness implies REACH_THE_PHONE.forall(f =>
    always(eventually(not(s.canLeave(f)))))

  temporal textsGetTheirClaim = fairness implies TEXTS.forall(t =>
    always(eventually(not(s.canLeave(t)))))
}

module outbox_lanes_one_send {
  import outbox_lanes(
    FILES = Set("broken", "file"),
    REACH_THE_PHONE = Set("file"),
    TEXTS = Set("text", "behind"),
    CHAT = Map("broken" -> "x1", "behind" -> "x1", "file" -> "x2", "text" -> "x3"),
    LIMIT = 1,
    TEXTS_LEAVE_A_SLOT = true,
    ENDED_FILE_GIVES_ITS_SLOT_UP = true,
    TIMES_OUTLIVE_A_FULL_LIMIT = true,
    TIMES_OUTLIVE_A_LINK = true,
    NEW_FILES_GO_BEHIND = true,
  ).*
}

module outbox_lanes_two_sends {
  import outbox_lanes(
    FILES = Set("broken", "file"),
    REACH_THE_PHONE = Set("file"),
    TEXTS = Set("text", "behind"),
    CHAT = Map("broken" -> "x1", "behind" -> "x1", "file" -> "x2", "text" -> "x3"),
    LIMIT = 2,
    TEXTS_LEAVE_A_SLOT = true,
    ENDED_FILE_GIVES_ITS_SLOT_UP = true,
    TIMES_OUTLIVE_A_FULL_LIMIT = true,
    TIMES_OUTLIVE_A_LINK = true,
    NEW_FILES_GO_BEHIND = true,
  ).*
}
