module shown_screen {
  type Conversation = str
  type Client = str
  type Shown = { name: int, client: Client, version: int }
  type Got = { name: int, version: int, rights: int }
  type Call = { conversation: Conversation, client: Client, write: bool, seen: int, rights: int }

  const CLIENT_OF: Conversation -> Client
  const WRITES_NAME_A_SCREEN: bool
  const TABLE_OF_ITS_CLIENT: bool
  const NAMES_NEVER_RETURN: bool
  const LOSS_EMPTIES_THE_TABLE: bool
  const CALL_KEEPS_ITS_TABLE: bool
  const MAX_VERSION: int
  const MAX_NAME: int
  const MAX_CALLS: int
  const MAX_RIGHTS: int

  pure val CONVERSATIONS = CLIENT_OF.keys()
  pure val CLIENTS = CONVERSATIONS.map(a => CLIENT_OF.get(a))
  pure val NONE: int = -1

  var version: int
  var rights: Client -> int
  var got: Conversation -> Set[Got]
  var table: Set[Shown]
  var fresh: int
  var calls: Set[Call]
  var wroteUnseen: bool
  var wroteAfterLoss: bool

  action init = all {
    version' = 0,
    rights' = CLIENTS.mapBy(_ => 0),
    got' = CONVERSATIONS.mapBy(_ => Set()),
    table' = Set(),
    fresh' = 0,
    calls' = Set(),
    wroteUnseen' = false,
    wroteAfterLoss' = false,
  }

  action unchanged: bool = all {
    version' = version,
    rights' = rights,
    got' = got,
    table' = table,
    fresh' = fresh,
    wroteUnseen' = wroteUnseen,
    wroteAfterLoss' = wroteAfterLoss,
  }

  def asked(a: Conversation, writes: bool, seen: int): Call = {
    conversation: a,
    client: CLIENT_OF.get(a),
    write: writes,
    seen: seen,
    rights: rights.get(CLIENT_OF.get(a)),
  }

  action ask(c: Call): bool = all {
    calls.size() < MAX_CALLS,
    not(calls.contains(c)),
    calls' = calls.union(Set(c)),
    unchanged,
  }

  action read(a: Conversation): bool = ask(asked(a, false, NONE))

  def heard(a: Conversation): Set[int] =
    CONVERSATIONS
      .filter(b => b == a or CLIENT_OF.get(b) != CLIENT_OF.get(a))
      .map(b => got.get(b).map(g => g.name)).flatten()

  def mayName(a: Conversation): Set[int] =
    val client = CLIENT_OF.get(a)
    val its = table.filter(k => k.client == client or not(TABLE_OF_ITS_CLIENT))
    if (WRITES_NAME_A_SCREEN)
      its.filter(k => heard(a).contains(k.name)).map(k => k.version)
    else its.map(k => k.version).filter(v => its.forall(k => k.version <= v))

  action write(a: Conversation): bool = {
    nondet seen = mayName(a).oneOf()
    ask(asked(a, true, seen))
  }

  action answer(c: Call, at: int, arrives: bool): bool = {
    val shown = { name: fresh, client: c.client, version: at }
    val its = not(CALL_KEEPS_ITS_TABLE) or c.rights == rights.get(c.client)
    all {
      fresh < MAX_NAME,
      fresh' = fresh + 1,
      table' = if (its) table.filter(k => k.name != fresh).union(Set(shown)) else table,
      got' =
        if (arrives)
          got.setBy(c.conversation, old => old.union(Set({ name: fresh, version: at, rights: c.rights })))
        else got,
      calls' = calls.exclude(Set(c)),
      rights' = rights,
    }
  }

  action readRuns(c: Call, arrives: bool): bool = all {
    calls.contains(c),
    not(c.write),
    answer(c, version, arrives),
    version' = version,
    wroteUnseen' = wroteUnseen,
    wroteAfterLoss' = wroteAfterLoss,
  }

  action writeRuns(c: Call, arrives: bool): bool = {
    val current = got.get(c.conversation).filter(g => g.version == version)
    all {
      calls.contains(c),
      c.write,
      c.seen == version,
      c.rights == rights.get(c.client),
      version < MAX_VERSION,
      answer(c, version + 1, arrives),
      version' = version + 1,
      wroteUnseen' = (wroteUnseen or current == Set()),
      wroteAfterLoss' = (wroteAfterLoss or (current != Set() and current.forall(g => g.rights < c.rights))),
    }
  }

  action isRefused(c: Call): bool = all {
    calls.contains(c),
    c.write,
    c.seen != version or c.rights != rights.get(c.client),
    calls' = calls.exclude(Set(c)),
    unchanged,
  }

  action othersWrite: bool = all {
    version < MAX_VERSION,
    version' = version + 1,
    calls' = calls,
    rights' = rights,
    got' = got,
    table' = table,
    fresh' = fresh,
    wroteUnseen' = wroteUnseen,
    wroteAfterLoss' = wroteAfterLoss,
  }

  action loses(client: Client): bool = all {
    rights.get(client) < MAX_RIGHTS,
    rights' = rights.setBy(client, n => n + 1),
    table' = if (LOSS_EMPTIES_THE_TABLE) table.filter(k => k.client != client) else table,
    calls' = calls,
    version' = version,
    got' = got,
    fresh' = fresh,
    wroteUnseen' = wroteUnseen,
    wroteAfterLoss' = wroteAfterLoss,
  }

  action drops(k: Shown): bool = all {
    table' = table.exclude(Set(k)),
    calls' = calls,
    version' = version,
    rights' = rights,
    got' = got,
    fresh' = fresh,
    wroteUnseen' = wroteUnseen,
    wroteAfterLoss' = wroteAfterLoss,
  }

  action restart: bool = all {
    table' = Set(),
    calls' = Set(),
    fresh' = if (NAMES_NEVER_RETURN) fresh else 0,
    version' = version,
    rights' = rights,
    got' = got,
    wroteUnseen' = wroteUnseen,
    wroteAfterLoss' = wroteAfterLoss,
  }

  action answers: bool = {
    nondet c = calls.oneOf()
    nondet arrives = Bool.oneOf()
    any {
      readRuns(c, arrives),
      writeRuns(c, arrives),
      isRefused(c),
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
    othersWrite,
    {
      nondet client = CLIENTS.oneOf()
      loses(client)
    },
    {
      nondet k = table.oneOf()
      drops(k)
    },
    restart,
  }

  val writesOnAGottenScreen: bool = not(wroteUnseen)
  val writesOnNoScreenFromBeforeALoss: bool = not(wroteAfterLoss)

  val reachedWrite: bool =
    CONVERSATIONS.exists(a => got.get(a).exists(k => k.version == version and k.version > 0))
  val reachedRetryAfterALostAnswer: bool = calls.exists(c => and {
    c.write,
    c.seen < version,
    got.get(c.conversation).forall(k => k.version <= c.seen),
  })
  val reachedTwoClientsOnOneScreen: bool =
    CONVERSATIONS.forall(a => got.get(a).exists(k => k.version == version))
  val reachedNameThatTheTableLacks: bool =
    CONVERSATIONS.exists(a => got.get(a).exists(k => table.forall(o => o.name != k.name)))
  val reachedCallFromBeforeALoss: bool = calls.exists(c => c.rights < rights.get(c.client))
}

module shown_screen_as_coded {
  import shown_screen(
    CLIENT_OF = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    WRITES_NAME_A_SCREEN = true,
    TABLE_OF_ITS_CLIENT = true,
    NAMES_NEVER_RETURN = true,
    LOSS_EMPTIES_THE_TABLE = true,
    CALL_KEEPS_ITS_TABLE = true,
    MAX_VERSION = 2,
    MAX_NAME = 3,
    MAX_CALLS = 2,
    MAX_RIGHTS = 1,
  ).*
}
