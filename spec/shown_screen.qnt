module shown_screen {
  type Conversation = str
  type Shown = { name: int, version: int }
  type Call = { id: int, conversation: Conversation, write: bool, seen: int }

  const CONVERSATIONS: Set[Conversation]
  const NAME_GIVEN: bool
  const NAMES_NEVER_RETURN: bool
  const WAIT_NAMES_NONE: bool
  const MAX_VERSION: int
  const MAX_NAME: int
  const MAX_CALLS: int

  pure val NONE: int = -1

  var version: int
  var got: Conversation -> Set[Shown]
  var table: Set[Shown]
  var fresh: int
  var latest: int
  var calls: Set[Call]
  var wroteUnseen: bool

  pure def newId(running: Set[Call]): int =
    0.to(MAX_CALLS).filter(i => running.forall(c => c.id != i)).fold(MAX_CALLS, (least, i) => if (i < least) i else least)

  action init = all {
    version' = 0,
    got' = CONVERSATIONS.mapBy(_ => Set()),
    table' = Set(),
    fresh' = 0,
    latest' = NONE,
    calls' = Set(),
    wroteUnseen' = false,
  }

  action read(a: Conversation): bool = all {
    calls.size() < MAX_CALLS,
    calls' = calls.union(Set({ id: calls.newId(), conversation: a, write: false, seen: NONE })),
    version' = version,
    got' = got,
    table' = table,
    fresh' = fresh,
    latest' = latest,
    wroteUnseen' = wroteUnseen,
  }

  def mayName(a: Conversation): Set[int] =
    if (NAME_GIVEN)
      table.filter(k => got.get(a).exists(g => g.name == k.name)).map(k => k.version)
    else Set(latest).exclude(Set(NONE))

  action write(a: Conversation): bool = {
    nondet seen = mayName(a).oneOf()
    all {
      calls.size() < MAX_CALLS,
      calls' = calls.union(Set({ id: calls.newId(), conversation: a, write: true, seen: seen })),
      latest' = NONE,
      version' = version,
      got' = got,
      table' = table,
      fresh' = fresh,
      wroteUnseen' = wroteUnseen,
    }
  }

  action answer(c: Call, at: int, arrives: bool): bool = {
    val shown = { name: fresh, version: at }
    all {
      fresh < MAX_NAME,
      fresh' = fresh + 1,
      table' = table.filter(k => k.name != fresh).union(Set(shown)),
      latest' = at,
      got' = if (arrives) got.setBy(c.conversation, old => old.union(Set(shown))) else got,
      calls' = calls.exclude(Set(c)),
    }
  }

  action readRuns(c: Call, arrives: bool): bool = all {
    calls.contains(c),
    not(c.write),
    answer(c, version, arrives),
    version' = version,
    wroteUnseen' = wroteUnseen,
  }

  action writeRuns(c: Call, arrives: bool): bool = all {
    calls.contains(c),
    c.write,
    c.seen == version,
    version < MAX_VERSION,
    answer(c, version + 1, arrives),
    version' = version + 1,
    wroteUnseen' = (wroteUnseen or not(got.get(c.conversation).exists(k => k.version == version))),
  }

  action writeIsStale(c: Call): bool = all {
    calls.contains(c),
    c.write,
    c.seen != version,
    calls' = calls.exclude(Set(c)),
    version' = version,
    got' = got,
    table' = table,
    fresh' = fresh,
    latest' = latest,
    wroteUnseen' = wroteUnseen,
  }

  action waits: bool = all {
    latest' = if (WAIT_NAMES_NONE) latest else version,
    calls' = calls,
    version' = version,
    got' = got,
    table' = table,
    fresh' = fresh,
    wroteUnseen' = wroteUnseen,
  }

  action othersWrite: bool = all {
    version < MAX_VERSION,
    version' = version + 1,
    calls' = calls,
    got' = got,
    table' = table,
    fresh' = fresh,
    latest' = latest,
    wroteUnseen' = wroteUnseen,
  }

  action restart: bool = all {
    table' = Set(),
    latest' = NONE,
    fresh' = if (NAMES_NEVER_RETURN) fresh else 0,
    calls' = calls,
    version' = version,
    got' = got,
    wroteUnseen' = wroteUnseen,
  }

  action answers: bool = {
    nondet c = calls.oneOf()
    nondet arrives = Bool.oneOf()
    any {
      readRuns(c, arrives),
      writeRuns(c, arrives),
      writeIsStale(c),
    }
  }

  action asks: bool = {
    nondet a = CONVERSATIONS.oneOf()
    any {
      read(a),
      write(a),
    }
  }

  action step: bool = any {
    asks,
    answers,
    waits,
    othersWrite,
    restart,
  }

  val writesOnAGottenScreen: bool = not(wroteUnseen)

  val reachedWrite: bool = and {
    calls == Set(),
    CONVERSATIONS.exists(a => got.get(a).exists(k => k.version == version and k.version > 0)),
  }
  val reachedRetryBesideItsFirst: bool = calls.exists(c => calls.exists(d => and {
    c.id != d.id,
    c.write,
    d.write,
    c.conversation == d.conversation,
    c.seen == d.seen,
  }))
  val reachedRetryAfterALostAnswer: bool = calls.exists(c => and {
    c.write,
    c.seen < version,
    got.get(c.conversation).forall(k => k.version <= c.seen),
  })
  val reachedTwoConversationsOnOneScreen: bool =
    CONVERSATIONS.forall(a => got.get(a).exists(k => k.version == version))
  val reachedNameFromBeforeARestart: bool =
    CONVERSATIONS.exists(a => got.get(a).exists(k => table.forall(o => o.name != k.name)))
}

module shown_screen_as_coded {
  import shown_screen(
    CONVERSATIONS = Set("a1", "a2"),
    NAME_GIVEN = true,
    NAMES_NEVER_RETURN = true,
    WAIT_NAMES_NONE = true,
    MAX_VERSION = 3,
    MAX_NAME = 4,
    MAX_CALLS = 2,
  ).*
}
