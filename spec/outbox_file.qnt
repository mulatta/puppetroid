module outbox_file {
  type Key = str
  type Content = str
  type Chat = str
  type Kind = str
  type App = str

  const KEYS: Set[Key]
  const FILES: Set[Content]
  const TEXTS: Set[Content]
  const CHATS: Set[Chat]
  const MAX_ROWS: int
  const MAX_BODIES: int
  const CLAIM_AFTER_UPLOAD: bool
  const CLAIM_STORED: bool
  const UNKNOWN_IS_FINAL: bool
  const BODY_BEFORE_ROW: bool
  const BODY_PER_REQUEST: bool
  const CHECK_AGAIN_AT_CLAIM: bool
  const APPS: Set[App]
  const EVIDENCE: Set[str]
  const OLDER_FILE_MATCHES: bool
  const IN_USE_FROM_SILENCE: bool
  const TOLD_BEFORE_STORED: bool

  type Row = {
    key: Key,
    chat: Chat,
    content: Content,
    body: int,
    state: str,
    reason: str,
    claimed: bool,
    app: App,
    fetched: bool,
    arrived: int,
    toldFailed: bool,
    toldExecuted: bool,
    toldInUse: bool,
  }

  type Request = { key: Key, chat: Chat, content: Content, body: int }

  type Upload = { phase: str, id: int }

  type Sender = { phase: str, id: int, result: str }

  type World = {
    rows: int -> Row,
    count: int,
    bodies: int,
    disk: Set[int],
    requests: Set[Request],
    served: Set[Chat],
    up: bool,
    upload: Upload,
    senders: Kind -> Sender,
    phoneFiles: Set[int],
    shares: Set[int],
  }

  var s: World

  pure val NOTHING: int = -1
  pure val KINDS: Set[Kind] = Set("text", "file")
  pure val NO_APP: App = "none"
  pure val IN_USE: str = "screen_in_use"
  pure val NO_UPLOAD: Upload = { phase: "idle", id: NOTHING }
  pure val NO_SENDER: Sender = { phase: "idle", id: NOTHING, result: "" }
  pure val NO_SENDERS: Kind -> Sender = Map("text" -> NO_SENDER, "file" -> NO_SENDER)

  pure def ids(w: World): Set[int] = 0.to(w.count - 1)
  pure def isFile(r: Row): bool = FILES.contains(r.content)
  pure def kind(r: Row): Kind = if (r.isFile()) "file" else "text"
  pure def settled(r: Row): bool = Set("executed", "failed", "unknown").contains(r.state)
  pure def withRow(w: World, i: int, r: Row): World = { ...w, rows: w.rows.set(i, r) }
  pure def moved(w: World, i: int, state: str): World =
    w.withRow(i, { ...w.rows.get(i), state: state })
  pure def endedInUse(w: World, i: int): World =
    w.withRow(i, { ...w.rows.get(i), state: "failed", reason: IN_USE })
  pure def withSender(w: World, k: Kind, sender: Sender): World =
    { ...w, senders: w.senders.set(k, sender) }
  pure def senderOf(w: World, i: int): Sender = w.senders.get(w.rows.get(i).kind())
  pure def held(w: World, i: int): bool = w.senderOf(i).id == i

  pure def nameOf(content: Content, n: int): int =
    if (BODY_PER_REQUEST) n else FILES.filter(f => f == content).size() - 1

  pure def first(w: World, i: int): bool = and {
    w.rows.get(i).state == "queued",
    w.ids().forall(j => (j < i and w.rows.get(j).chat == w.rows.get(i).chat)
      implies w.rows.get(j).settled()),
  }

  pure def sendable(w: World, i: int): bool =
    w.first(i) and w.served.contains(w.rows.get(i).chat)

  pure def rowOf(w: World, k: Key): Set[int] = w.ids().filter(i => w.rows.get(i).key == k)

  pure def named(w: World): Set[int] =
    w.ids().filter(i => w.rows.get(i).isFile() and not(w.rows.get(i).settled()))
      .map(i => w.rows.get(i).body)

  action init = s' = {
    rows: Map(),
    count: 0,
    bodies: 0,
    disk: Set(),
    requests: Set(),
    served: CHATS,
    up: true,
    upload: NO_UPLOAD,
    senders: NO_SENDERS,
    phoneFiles: Set(),
    shares: Set(),
  }

  action storeBody(k: Key, ch: Chat, c: Content): bool = all {
    s.up,
    s.bodies < MAX_BODIES,
    val body = nameOf(c, s.bodies)
    s' = { ...s,
      bodies: s.bodies + 1,
      disk: if (FILES.contains(c) and BODY_BEFORE_ROW) s.disk.union(Set(body)) else s.disk,
      requests: s.requests.union(Set({ key: k, chat: ch, content: c, body: body })),
    },
  }

  action insertRow(q: Request): bool = all {
    s.up,
    s.requests.contains(q),
    val w = { ...s, requests: s.requests.exclude(Set(q)) }
    if (s.rowOf(q.key) != Set() or not(s.served.contains(q.chat)))
      s' = { ...w, disk: if (BODY_PER_REQUEST) w.disk.exclude(Set(q.body)) else w.disk }
    else all {
      s.count < MAX_ROWS,
      s' = { ...w,
        rows: w.rows.put(w.count, {
          key: q.key, chat: q.chat, content: q.content, body: q.body, state: "queued", reason: "",
          claimed: false, app: NO_APP, fetched: false, arrived: 0,
          toldFailed: false, toldExecuted: false, toldInUse: false,
        }),
        count: w.count + 1,
      },
    },
  }

  action writeLateBody(i: int): bool = all {
    not(BODY_BEFORE_ROW),
    s.up,
    s.ids().contains(i),
    s.rows.get(i).isFile(),
    s.rows.get(i).state == "queued",
    s' = { ...s, disk: s.disk.union(Set(s.rows.get(i).body)) },
  }

  action beginUpload(i: int): bool = all {
    s.up,
    s.upload.phase == "idle",
    s.ids().contains(i),
    s.sendable(i),
    s.rows.get(i).isFile(),
    val w = { ...s, upload: { phase: "running", id: i } }
    s' = if (CLAIM_AFTER_UPLOAD) w
      else w.withRow(i, { ...w.rows.get(i), state: "sending" }),
  }

  action uploadArrives: bool = all {
    s.upload.phase == "running",
    s' = { ...s,
      upload: { ...s.upload, phase: "whole" },
      phoneFiles: s.phoneFiles.union(Set(s.upload.id)),
    },
  }

  action uploadFails: bool = all {
    s.upload.phase != "idle",
    not(s.held(s.upload.id)),
    val w = { ...s,
      upload: NO_UPLOAD,
      phoneFiles: s.phoneFiles.exclude(Set(s.upload.id)),
    }
    s' = if (CLAIM_AFTER_UPLOAD) w else w.moved(s.upload.id, "queued"),
  }

  action claim(i: int): bool = all {
    s.up,
    s.ids().contains(i),
    val r = s.rows.get(i)
    all {
      s.senderOf(i).phase == "idle",
      r.isFile() implies (s.upload == { phase: "whole", id: i }),
      if (r.isFile() and not(CLAIM_AFTER_UPLOAD)) r.state == "sending"
      else if (r.isFile() and not(CHECK_AGAIN_AT_CLAIM)) true
      else s.sendable(i),
      val w = s.withSender(r.kind(), { phase: "claimed", id: i, result: "" })
      s' = if (CLAIM_STORED) w.withRow(i, { ...r, state: "sending", claimed: true })
        else w.withRow(i, { ...r, claimed: true }),
    },
  }

  action dropUpload: bool = all {
    s.upload.phase == "whole",
    not(s.held(s.upload.id)),
    CLAIM_AFTER_UPLOAD,
    not(s.sendable(s.upload.id)),
    s' = { ...s,
      upload: NO_UPLOAD,
      phoneFiles: s.phoneFiles.exclude(Set(s.upload.id)),
    },
  }

  action leaseRefused: bool = all {
    s.up,
    s.upload.phase == "whole",
    not(s.held(s.upload.id)),
    s' = { ...s, upload: { ...s.upload, phase: "refused" } },
  }

  action endInUse: bool = all {
    s.up,
    s.upload.phase == "refused",
    val i = s.upload.id
    val w = { ...s, upload: NO_UPLOAD, phoneFiles: s.phoneFiles.exclude(Set(i)) }
    s' = if (s.rows.get(i).state == "queued") w.endedInUse(i) else w,
  }

  action askPhone(k: Kind): bool = {
    val sender = s.senders.get(k)
    all {
      sender.phase == "claimed",
      s' = { ...s.withSender(k, { ...sender, phase: "waiting" }),
        shares: s.shares.union(Set(sender.id)) },
    }
  }

  action refusedBefore(k: Kind): bool = {
    val sender = s.senders.get(k)
    all {
      sender.phase == "claimed",
      s' = s.withSender(k, { ...sender, phase: "result", result: "nothing went" }),
    }
  }

  action phoneActs(i: int, app: App): bool = all {
    s.shares.contains(i),
    val r = s.rows.get(i)
    val runs = r.isFile() implies s.phoneFiles.contains(i)
    val reached =
      if (not(runs)) r
      else if (r.isFile()) { ...r, app: app, fetched: false }
      else { ...r, arrived: r.arrived + 1 }
    val w = { ...s.withRow(i, reached), shares: s.shares.exclude(Set(i)) }
    val sender = s.senderOf(i)
    s' = if (sender.phase == "waiting" and sender.id == i)
        w.withSender(r.kind(), { ...sender,
          phase: if (runs and r.isFile()) "looking" else "result",
          result: if (runs) "arrived" else "nothing went" })
      else w,
  }

  pure def withFetched(r: Row): Row =
    { ...r, fetched: true, arrived: if (r.app == "posts") r.arrived + 1 else r.arrived }

  action appFetches(i: int): bool = all {
    s.ids().contains(i),
    s.phoneFiles.contains(i),
    val r = s.rows.get(i)
    all {
      Set("posts", "asks", "keeps").contains(r.app),
      not(r.fetched),
      s' = s.withRow(i, r.withFetched()),
    },
  }

  action personAnswers(i: int): bool = all {
    s.ids().contains(i),
    val r = s.rows.get(i)
    all {
      r.app == "asks",
      val posting = { ...r, app: "posts" }
      s' = s.withRow(i, if (r.fetched) posting.withFetched() else posting),
    },
  }

  pure def matches(r: Row): bool =
    not(Set(NO_APP, "asks").contains(r.app)) and (r.arrived > 0 or OLDER_FILE_MATCHES)

  val canBeSeen: bool = {
    val sender = s.senders.get("file")
    val r = s.rows.get(sender.id)
    and {
      sender.phase == "looking",
      EVIDENCE.contains("fetched") implies r.fetched,
      EVIDENCE.contains("matches") implies r.matches(),
    }
  }

  action seen: bool = all {
    canBeSeen,
    s' = s.withSender("file", { ...s.senders.get("file"), phase: "result", result: "arrived" }),
  }

  action notSeen(k: Kind): bool = {
    val sender = s.senders.get(k)
    all {
      Set("waiting", "looking").contains(sender.phase),
      s' = s.withSender(k, { ...sender, phase: "result", result: "nobody knows" }),
    }
  }

  action commit(k: Kind): bool = {
    val sender = s.senders.get(k)
    val i = sender.id
    val state =
      if (sender.result == "arrived") "executed"
      else if (sender.result == "nothing went" or not(UNKNOWN_IS_FINAL)) "queued"
      else "unknown"
    all {
      sender.phase == "result",
      val inUse = IN_USE_FROM_SILENCE and sender.result == "nobody knows"
      val w = (if (inUse) s.endedInUse(i) else s.moved(i, state)).withSender(k, NO_SENDER)
      s' = if (s.upload.id != i) w
        else { ...w, upload: NO_UPLOAD, phoneFiles: w.phoneFiles.exclude(Set(i)) },
    }
  }

  action removeBody(body: int): bool = all {
    s.up,
    s.disk.contains(body),
    s.ids().exists(i => s.rows.get(i).body == body and s.rows.get(i).isFile()
      and s.rows.get(i).settled()),
    not(s.named().contains(body)),
    s' = { ...s, disk: s.disk.exclude(Set(body)) },
  }

  action giveUp(i: int): bool = all {
    s.up,
    s.ids().contains(i),
    s.rows.get(i).state == "queued",
    not(s.held(i)),
    s' = s.moved(i, "failed"),
  }

  action deny(ch: Chat): bool = all {
    s.served.contains(ch),
    val w = { ...s, served: s.served.exclude(Set(ch)) }
    s' = w.ids().fold(w, (acc, i) =>
      if (acc.rows.get(i).chat == ch and acc.rows.get(i).state == "queued") acc.moved(i, "failed")
      else acc),
  }

  action allow(ch: Chat): bool = all {
    not(s.served.contains(ch)),
    s' = { ...s, served: s.served.union(Set(ch)) },
  }

  action crash: bool = all {
    s.up,
    s' = { ...s, up: false, upload: NO_UPLOAD, senders: NO_SENDERS, phoneFiles: Set(), requests: Set() },
  }

  action start: bool = all {
    not(s.up),
    val w = s.ids().fold(s, (acc, i) =>
      if (acc.rows.get(i).state == "sending")
        acc.moved(i, if (UNKNOWN_IS_FINAL) "unknown" else "queued")
      else acc)
    s' = { ...w, up: true, disk: w.disk.intersect(w.named()) },
  }

  action read(i: int): bool = all {
    s.up,
    s.ids().contains(i),
    val r = s.rows.get(i)
    val early = TOLD_BEFORE_STORED and s.upload == { phase: "refused", id: i }
    s' = s.withRow(i, { ...r,
      toldFailed: r.toldFailed or r.state == "failed" or early,
      toldExecuted: r.toldExecuted or r.state == "executed",
      toldInUse: r.toldInUse or r.reason == IN_USE or early,
    }),
  }

  action step: bool = {
    nondet k = KEYS.oneOf()
    nondet ch = CHATS.oneOf()
    nondet c = FILES.union(TEXTS).oneOf()
    nondet kind = KINDS.oneOf()
    nondet i = 0.to(MAX_ROWS - 1).oneOf()
    nondet body = 0.to(MAX_BODIES - 1).oneOf()
    nondet app = APPS.oneOf()
    any {
      storeBody(k, ch, c),
      all { s.requests != Set(), nondet q = s.requests.oneOf() insertRow(q) },
      writeLateBody(i),
      beginUpload(i),
      uploadArrives,
      uploadFails,
      claim(i),
      dropUpload,
      leaseRefused,
      endInUse,
      askPhone(kind),
      refusedBefore(kind),
      phoneActs(i, app),
      appFetches(i),
      personAnswers(i),
      seen,
      notSeen(kind),
      commit(kind),
      removeBody(body),
      giveUp(i),
      deny(ch),
      allow(ch),
      crash,
      start,
      read(i),
    }
  }

  val arrivesAtMostOnce: bool = s.ids().forall(i => s.rows.get(i).arrived <= 1)

  val aKeyArrivesAtMostOnce: bool = KEYS.forall(k => s.rowOf(k).size() <= 1)

  val stateIsTrue: bool = s.ids().forall(i => {
    val r = s.rows.get(i)
    and {
      r.state == "executed" implies r.arrived == 1,
      Set("failed", "queued").contains(r.state) and not(s.held(i)) implies
        and { r.arrived == 0, not(s.shares.contains(i) and (r.isFile() implies s.phoneFiles.contains(i))) },
      r.toldFailed implies r.arrived == 0,
      r.toldExecuted implies r.arrived == 1,
    }
  })

  val inUseIsFinal: bool = s.ids().forall(i =>
    s.rows.get(i).reason == IN_USE implies s.rows.get(i).state == "failed")

  val toldInUseIsNeverShared: bool = s.ids().forall(i => {
    val r = s.rows.get(i)
    r.toldInUse implies and { r.app == NO_APP, r.arrived == 0, not(s.shares.contains(i)) }
  })

  val unknownOnlyFromTheShareOn: bool = s.ids().forall(i =>
    s.rows.get(i).state == "unknown" implies s.rows.get(i).claimed)

  val waitingFileIsOnDisk: bool = s.ids().forall(i => {
    val r = s.rows.get(i)
    (r.isFile() and Set("queued", "sending").contains(r.state)) implies s.disk.contains(r.body)
  })

  val orderWithinChat: bool = s.ids().forall(j => s.ids().forall(i => {
    val earlier = s.rows.get(i)
    val later = s.rows.get(j)
    (i < j and earlier.chat == later.chat and not(earlier.settled())) implies
      (later.arrived == 0 and later.state != "sending")
  }))

  val phoneHoldsOnlyTheUpload: bool = s.phoneFiles.subseteq(Set(s.upload.id))

  val safety: bool = and {
    arrivesAtMostOnce,
    aKeyArrivesAtMostOnce,
    stateIsTrue,
    inUseIsFinal,
    toldInUseIsNeverShared,
    unknownOnlyFromTheShareOn,
    waitingFileIsOnDisk,
    orderWithinChat,
    phoneHoldsOnlyTheUpload,
  }

  temporal fairness = and {
    weakFair(start, s),
    KINDS.forall(k => weakFair(commit(k), s)),
    KINDS.forall(k => weakFair(notSeen(k), s)),
    KINDS.forall(k => weakFair(askPhone(k), s)),
    0.to(MAX_ROWS - 1).forall(i => strongFair(giveUp(i), s)),
    0.to(MAX_BODIES - 1).forall(b => strongFair(removeBody(b), s)),
  }

  temporal rowsSettle = fairness implies 0.to(MAX_ROWS - 1).forall(i =>
    always(s.ids().contains(i) implies eventually(s.ids().contains(i) and s.rows.get(i).settled())))

  temporal bodiesGo = fairness implies 0.to(MAX_BODIES - 1).forall(b =>
    always((s.disk.contains(b) and not(s.requests.exists(q => q.body == b)))
      implies eventually(not(s.disk.contains(b)))))

}

module outbox_file_designed {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).*
}

module outbox_file_new_files {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores", "keeps"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = false,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).*
}

module outbox_file_settles {
  import outbox_file(
    KEYS = Set("k1"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 1,
    MAX_BODIES = 2,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).*
}

module outbox_file_two_chats {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1", "x2"),
    MAX_ROWS = 2,
    MAX_BODIES = 2,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).*
}
