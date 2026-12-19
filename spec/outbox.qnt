module outbox {
  type Client = str
  type Chat = str
  type Key = str
  type Text = str

  const CLIENTS: Set[Client]
  const FIRST_CLIENT: Chat -> Client
  const KEYS: Set[Key]
  const TEXTS: Set[Text]
  const MAX_ITEMS: int
  const MAX_SESSION: int
  const SENDS_PER_WINDOW: int
  const CLOCK_STEPS_BACK: bool
  const KEEP_TARGET_ON_REMOVED: bool
  const UNKNOWN_ON_ENDED_SOCKET: bool
  const STREAM: bool

  type Row = {
    client: Client,
    key: Key,
    chat: Chat,
    text: Text,
    state: str,
    reason: str,
    inWindow: bool,
    pastLifetime: bool,
    ran: int,
    reachedPhone: bool,
    toldFailed: bool,
    toldExecuted: bool,
    ranUnserved: bool,
    heard: str,
    skipped: bool,
  }

  type ChatState = { granted: bool, client: Client, target: int }

  type Sender = { phase: str, id: int, target: int, result: str, reason: str }

  type Request = { id: int, chat: Chat, session: int }

  type World = {
    rows: int -> Row,
    count: int,
    chats: Chat -> ChatState,
    shown: Chat -> bool,
    canceled: Chat -> bool,
    session: int,
    linkUp: bool,
    socket: str,
    sender: Sender,
    onPhone: Set[Request],
    pending: Client -> Set[int],
  }

  var s: World

  pure val CHATS: Set[Chat] = FIRST_CLIENT.keys()
  pure val NOBODY: Client = ""
  pure val NO_TARGET: int = -1
  pure val IDLE: Sender = { phase: "idle", id: -1, target: NO_TARGET, result: "", reason: "" }

  pure def ids(w: World): Set[int] = 0.to(w.count - 1)

  pure def serves(w: World, c: Client, ch: Chat): bool =
    w.chats.get(ch).granted and w.chats.get(ch).client == c

  pure def shownState(r: Row): str =
    if (r.state == "queued" and r.pastLifetime) "failed" else r.state

  pure def shownReason(w: World, r: Row): str =
    if (r.state == "queued" and r.pastLifetime) "expired"
    else if (r.state == "queued" and w.chats.get(r.chat).target == NO_TARGET) "no_reply_target"
    else r.reason

  pure def settled(r: Row): bool = Set("executed", "failed", "unknown").contains(r.state)

  pure def windowCount(w: World): int =
    w.ids().filter(i => w.rows.get(i).inWindow).size()

  pure def eligible(w: World, i: int): bool = {
    val r = w.rows.get(i)
    val ch = w.chats.get(r.chat)
    and {
      r.state == "queued",
      ch.granted,
      ch.client == r.client,
      ch.target != NO_TARGET,
      w.ids().forall(j => not(and {
        j < i,
        w.rows.get(j).chat == r.chat,
        w.rows.get(j).client == r.client,
        Set("queued", "sending").contains(w.rows.get(j).state),
      })),
      w.windowCount() < SENDS_PER_WINDOW,
    }
  }

  pure def setRow(w: World, i: int, r: Row): World = { ...w, rows: w.rows.set(i, r) }

  pure def moved(w: World, i: int, r: Row): World = {
    val row = { ...w, rows: w.rows.put(i, { ...r, heard: "", skipped: false }) }
    if (STREAM) { ...row, pending: w.pending.set(r.client, w.pending.get(r.client).union(Set(i))) }
    else row
  }

  pure def expireAll(w: World): World = w.ids().fold(w, (acc, i) => {
    val r = acc.rows.get(i)
    if (r.state == "queued" and r.pastLifetime)
      acc.moved(i, { ...r, state: "failed", reason: "expired" })
    else acc
  })

  pure def recover(w: World): World = w.ids().fold(w, (acc, i) => {
    val r = acc.rows.get(i)
    if (r.state == "sending") acc.moved(i, { ...r, state: "unknown", reason: "" }) else acc
  })

  pure def answer(w: World, result: str, reason: str): World =
    { ...w, sender: { ...w.sender, phase: "result", result: result, reason: reason } }

  action init = s' = {
    rows: Map(),
    count: 0,
    chats: CHATS.mapBy(ch => { granted: true, client: FIRST_CLIENT.get(ch), target: NO_TARGET }),
    shown: CHATS.mapBy(_ => false),
    canceled: CHATS.mapBy(_ => false),
    session: 0,
    linkUp: true,
    socket: "up",
    sender: IDLE,
    onPhone: Set(),
    pending: CLIENTS.mapBy(_ => Set()),
  }

  pure val CONFLICT: int = -2

  pure def answerTo(w: World, c: Client, ch: Chat, k: Key, t: Text): int = {
    val keyed = w.ids().filter(i => w.rows.get(i).client == c and w.rows.get(i).key == k)
    if (keyed == Set()) w.count
    else keyed.fold(CONFLICT, (found, i) =>
      if (w.rows.get(i).chat == ch and w.rows.get(i).text == t) i else found)
  }

  action post(c: Client, ch: Chat, k: Key, t: Text): bool = all {
    s.serves(c, ch),
    if (s.answerTo(c, ch, k, t) != s.count) s' = s
    else all {
      s.count < MAX_ITEMS,
      s' = { ...s.moved(s.count, {
        client: c, key: k, chat: ch, text: t, state: "queued", reason: "",
        inWindow: false, pastLifetime: false, ran: 0, reachedPhone: false,
        toldFailed: false, toldExecuted: false, ranUnserved: false,
        heard: "", skipped: false,
      }), count: s.count + 1 },
    },
  }

  action read(c: Client, i: int): bool = all {
    s.ids().contains(i),
    s.rows.get(i).client == c,
    s.serves(c, s.rows.get(i).chat),
    val r = s.rows.get(i)
    s' = s.setRow(i, { ...r,
      toldFailed: r.toldFailed or r.shownState() == "failed",
      toldExecuted: r.toldExecuted or r.shownState() == "executed",
    }),
  }

  action watch(c: Client): bool = {
    val w = s.expireAll()
    val waiting = w.pending.get(c)
    val visible = waiting.filter(i => w.serves(c, w.rows.get(i).chat))
    all {
      STREAM,
      visible != Set(),
      s' = { ...w,
        rows: w.rows.keys().mapBy(j => {
          val r = w.rows.get(j)
          if (visible.contains(j)) { ...r, heard: r.state, skipped: false,
            toldFailed: r.toldFailed or r.state == "failed",
            toldExecuted: r.toldExecuted or r.state == "executed",
          }
          else if (waiting.contains(j)) { ...r, skipped: true }
          else r
        }),
        pending: w.pending.set(c, Set()),
      },
    }
  }

  action lifetimeEnds(i: int): bool = all {
    s.ids().contains(i),
    not(s.rows.get(i).pastLifetime),
    s' = s.setRow(i, { ...s.rows.get(i), pastLifetime: true }),
  }

  action clockStepsBack(i: int): bool = all {
    CLOCK_STEPS_BACK,
    s.ids().contains(i),
    s.rows.get(i).pastLifetime,
    s' = s.setRow(i, { ...s.rows.get(i), pastLifetime: false }),
  }

  action windowSlides(i: int): bool = all {
    s.ids().contains(i),
    s.rows.get(i).inWindow,
    s' = s.setRow(i, { ...s.rows.get(i), inWindow: false }),
  }

  action pick: bool = all {
    s.socket != "down",
    s.sender.phase == "idle",
    val w = s.expireAll()
    val ready = w.ids().filter(i => w.eligible(i))
    if (ready == Set()) s' = w
    else {
      val i = ready.fold(MAX_ITEMS, (m, j) => if (j < m) j else m)
      val r = w.rows.get(i)
      s' = { ...w.moved(i, { ...r, state: "sending", inWindow: true }),
        sender: { ...IDLE, phase: "claimed", id: i, target: w.chats.get(r.chat).target } }
    },
  }

  action call: bool = all {
    s.sender.phase == "claimed",
    if (s.socket == "ended")
      s' = if (UNKNOWN_ON_ENDED_SOCKET) s.answer("unknown", "")
        else s.answer("failed", "not_connected")
    else if (not(s.linkUp)) s' = s.answer("failed", "not_connected")
    else if (s.sender.target != s.session) s' = s.answer("failed", "session_ended")
    else {
      val i = s.sender.id
      val r = s.rows.get(i)
      s' = { ...s.setRow(i, { ...r, reachedPhone: true }),
        sender: { ...s.sender, phase: "waiting" },
        onPhone: s.onPhone.union(Set({ id: i, chat: r.chat, session: s.session })) }
    },
  }

  action phoneActs(q: Request): bool = all {
    s.onPhone.contains(q),
    q.session == s.session,
    val r = s.rows.get(q.id)
    val runs = not(s.canceled.get(q.chat))
    val w = { ...s.setRow(q.id, { ...r,
        ran: if (runs) r.ran + 1 else r.ran,
        ranUnserved: r.ranUnserved or (runs and not(s.serves(r.client, r.chat))),
      }),
      onPhone: s.onPhone.exclude(Set(q)) }
    val back = and { s.linkUp, s.socket == "up", s.sender.phase == "waiting", s.sender.id == q.id }
    s' = if (not(back)) w
      else if (runs) w.answer("executed", "")
      else w.answer("failed", "rejected"),
  }

  action timeout: bool = all {
    s.sender.phase == "waiting",
    s' = s.answer("unknown", ""),
  }

  action commit: bool = all {
    s.sender.phase == "result",
    val i = s.sender.id
    val r = s.rows.get(i)
    val requeue = s.sender.result == "failed" and s.sender.reason == "not_connected"
    val row = if (requeue) { ...r, state: "queued", reason: "not_connected", inWindow: false }
      else { ...r, state: s.sender.result, reason: s.sender.reason }
    val w = { ...s.moved(i, row), sender: IDLE }
    s' = if (s.sender.reason == "session_ended")
      { ...w, chats: CHATS.mapBy(ch => {
        val c = w.chats.get(ch)
        if (c.target == s.sender.target) { ...c, target: NO_TARGET } else c
      }) }
      else w,
  }

  action notify(ch: Chat): bool = all {
    s.linkUp,
    s.socket == "up",
    s' = { ...s, shown: s.shown.set(ch, true), canceled: s.canceled.set(ch, false),
      chats: s.chats.set(ch, { ...s.chats.get(ch), target: s.session }) },
  }

  action dismiss(ch: Chat, cancels: bool): bool = all {
    s.shown.get(ch),
    val w = { ...s, shown: s.shown.set(ch, false), canceled: s.canceled.set(ch, cancels) }
    s' = if (KEEP_TARGET_ON_REMOVED or not(s.linkUp and s.socket == "up")) w
      else { ...w, chats: s.chats.set(ch, { ...s.chats.get(ch), target: NO_TARGET }) },
  }

  action linkDown: bool = all {
    s.linkUp,
    val w = { ...s, linkUp: false }
    s' = if (s.sender.phase == "waiting") w.answer("unknown", "") else w,
  }

  action linkUpAgain(restarted: bool): bool = all {
    not(s.linkUp),
    not(restarted) or s.session < MAX_SESSION,
    s' = if (restarted) { ...s, linkUp: true, session: s.session + 1, onPhone: Set() }
      else { ...s, linkUp: true },
  }

  action socketDrops: bool = all {
    s.socket == "up",
    val w = { ...s, socket: "ended" }
    s' = if (s.sender.phase == "waiting") w.answer("unknown", "") else w,
  }

  action senderStops: bool = all {
    s.socket == "ended",
    s.sender.phase == "idle",
    s' = { ...s, socket: "down" },
  }

  action reconnect: bool = all {
    s.socket == "down",
    s' = { ...s.recover(), socket: "up" },
  }

  action crash: bool = s' = { ...s, socket: "down", sender: IDLE }

  action allow(ch: Chat): bool = s' = { ...s, chats: s.chats.set(ch, { ...s.chats.get(ch), granted: true }) }
  action deny(ch: Chat): bool = s' = { ...s, chats: s.chats.set(ch, { ...s.chats.get(ch), granted: false }) }
  action giveChat(ch: Chat, c: Client): bool =
    s' = { ...s, chats: s.chats.set(ch, { ...s.chats.get(ch), client: c }) }

  action flow(c: Client, ch: Chat, k: Key, t: Text, i: int): bool = any {
    post(c, ch, k, t),
    read(c, i),
    watch(c),
    windowSlides(i),
    pick,
    call,
    all { s.onPhone != Set(), nondet q = s.onPhone.oneOf() phoneActs(q) },
    commit,
    notify(ch),
    senderStops,
    reconnect,
  }

  action disturb(c: Client, ch: Chat, i: int, restarted: bool): bool = any {
    lifetimeEnds(i),
    clockStepsBack(i),
    timeout,
    dismiss(ch, restarted),
    linkDown,
    linkUpAgain(restarted),
    socketDrops,
    crash,
    allow(ch),
    deny(ch),
    giveChat(ch, c),
    giveChat(ch, NOBODY),
  }

  action step: bool = {
    nondet c = CLIENTS.oneOf()
    nondet ch = CHATS.oneOf()
    nondet k = KEYS.oneOf()
    nondet t = TEXTS.oneOf()
    nondet i = 0.to(MAX_ITEMS - 1).oneOf()
    nondet restarted = Bool.oneOf()
    nondet calm = Bool.oneOf()
    if (calm) flow(c, ch, k, t, i) else any { flow(c, ch, k, t, i), disturb(c, ch, i, restarted) }
  }

  val oncePerClientKey: bool = s.ids().forall(i => s.ids().forall(j =>
    (i != j) implies not(s.rows.get(i).client == s.rows.get(j).client and s.rows.get(i).key == s.rows.get(j).key)
  ))

  val itemHoldsItsRequest: bool =
    CLIENTS.forall(c => CHATS.forall(ch => KEYS.forall(k => TEXTS.forall(t => {
      val i = s.answerTo(c, ch, k, t)
      s.ids().contains(i) implies {
        val r = s.rows.get(i)
        and { r.client == c, r.key == k, r.chat == ch, r.text == t }
      }
    }))))

  val handedAtMostOnce: bool = s.ids().forall(i => s.rows.get(i).ran <= 1)

  val outcomeMatchesPhone: bool = s.ids().forall(i => {
    val r = s.rows.get(i)
    and {
      r.state == "executed" implies r.ran == 1,
      r.state == "failed" implies (r.ran == 0 and s.onPhone.forall(q => q.id != i)),
      r.state == "queued" implies (r.ran == 0 and s.onPhone.forall(q => q.id != i)),
    }
  })

  val toldTruth: bool = s.ids().forall(i => {
    val r = s.rows.get(i)
    and {
      r.toldFailed implies r.ran == 0,
      r.toldExecuted implies r.ran == 1,
    }
  })

  val streamIsCurrent: bool = s.ids().forall(i => {
    val r = s.rows.get(i)
    (not(s.pending.get(r.client).contains(i)) and not(r.skipped)) implies r.heard == r.state
  })

  val failedHasReason: bool = s.ids().forall(i =>
    s.rows.get(i).state == "failed" implies s.rows.get(i).reason != ""
  )

  val unknownOnlyIfReachedPhone: bool = s.ids().forall(i =>
    s.rows.get(i).state == "unknown" implies s.rows.get(i).reachedPhone
  )

  val ranOnlyForServedChat: bool = s.ids().forall(i => not(s.rows.get(i).ranUnserved))

  val clientCanReadItsItems: bool = s.ids().forall(i =>
    s.serves(s.rows.get(i).client, s.rows.get(i).chat)
  )

  val noQueuedItemThatCannotGo: bool = s.ids().forall(i => {
    val r = s.rows.get(i)
    (r.state == "queued" and not(r.pastLifetime)) implies s.serves(r.client, r.chat)
  })

  val noRejectedReply: bool = s.ids().forall(i => s.rows.get(i).reason != "rejected")

  val atMostOneRejectedPerChat: bool = CHATS.forall(ch =>
    s.ids().filter(i => s.rows.get(i).chat == ch and s.rows.get(i).reason == "rejected").size() <= 1
  )

  val noSessionEndedFailure: bool = s.ids().forall(i => s.rows.get(i).reason != "session_ended")

  val rateLimitIsPerClient: bool = s.ids().forall(i => {
    val r = s.rows.get(i)
    val w = s.expireAll()
    val othersOnly = s.ids().forall(j => s.rows.get(j).inWindow implies s.rows.get(j).client != r.client)
    not(and {
      s.socket == "up",
      r.state == "queued",
      not(r.pastLifetime),
      s.windowCount() >= SENDS_PER_WINDOW,
      othersOnly,
      { ...w, rows: w.rows.keys().mapBy(j => { ...w.rows.get(j), inWindow: false }) }.eligible(i),
    })
  })

  val safety: bool = and {
    oncePerClientKey,
    itemHoldsItsRequest,
    handedAtMostOnce,
    outcomeMatchesPhone,
    toldTruth,
    streamIsCurrent,
    failedHasReason,
    unknownOnlyIfReachedPhone,
    ranOnlyForServedChat,
  }

  temporal fairness = and {
    strongFair(pick, s),
    weakFair(call, s),
    weakFair(commit, s),
    weakFair(senderStops, s),
    weakFair(reconnect, s),
    weakFair(timeout, s),
    0.to(MAX_ITEMS - 1).forall(i => weakFair(lifetimeEnds(i), s)),
    0.to(MAX_ITEMS - 1).forall(i => weakFair(windowSlides(i), s)),
  }

  temporal itemsSettle = fairness implies 0.to(MAX_ITEMS - 1).forall(i =>
    always((s.ids().contains(i) and not(settled(s.rows.get(i)))) implies
      eventually(s.ids().contains(i) and settled(s.rows.get(i))))
  )
}

module outbox_code {
  import outbox(
    CLIENTS = Set("c1", "c2"),
    FIRST_CLIENT = Map("x1" -> "c1", "x2" -> "c2"),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1", "t2"),
    MAX_ITEMS = 3,
    MAX_SESSION = 2,
    SENDS_PER_WINDOW = 1,
    CLOCK_STEPS_BACK = true,
    KEEP_TARGET_ON_REMOVED = true,
    UNKNOWN_ON_ENDED_SOCKET = true,
    STREAM = true,
  ).*
}

module outbox_tlc {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1"),
    CLIENTS = Set("c1"),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1"),
    MAX_ITEMS = 2,
    MAX_SESSION = 1,
    SENDS_PER_WINDOW = 1,
    CLOCK_STEPS_BACK = false,
    KEEP_TARGET_ON_REMOVED = true,
    UNKNOWN_ON_ENDED_SOCKET = true,
    STREAM = false,
  ).*
}
