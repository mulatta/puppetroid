module outbox {
  type Client = str
  type Chat = str
  type Key = str
  type Text = str

  const CLIENTS: Set[Client]
  const FIRST_CLIENT: Chat -> Client
  const INTERJECTING: Set[Client]
  const KEYS: Set[Key]
  const TEXTS: Set[Text]
  const MAX_ITEMS: int
  const MAX_SESSION: int
  const SENDS_PER_WINDOW: int
  const CLOCK_STEPS_BACK: bool
  const STREAM: bool
  const CHECK_WITH_INSERT: bool
  const CLOCK_IN_CLAIM: bool
  const EXPIRY_STORED: bool
  const KEYS_STATED: bool
  const GONE_KEY_WAITS: bool
  const REST_FAILS: bool
  const LIFETIME_FROM_THE_SEND: bool

  type Row = {
    client: Client,
    key: Key,
    chat: Chat,
    text: Text,
    pred: int,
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
  }

  type ChatState = { granted: bool, client: Client, interjecting: Set[Client], target: int }

  type Sender = { phase: str, id: int, target: int, result: str, reason: str, past: Set[int], renewed: bool }

  type Request = { id: int, chat: Chat, session: int }

  type Ask = { client: Client, chat: Chat, key: Key, texts: List[Text] }

  type World = {
    rows: int -> Row,
    count: int,
    chats: Chat -> ChatState,
    held: Set[Chat],
    known: Set[Chat],
    canceled: Chat -> bool,
    session: int,
    linkUp: bool,
    socket: str,
    sender: Sender,
    onPhone: Set[Request],
    pending: Client -> Set[int],
    checked: Set[Ask],
  }

  var s: World

  pure val CHATS: Set[Chat] = FIRST_CLIENT.keys()
  pure val ASKS: Set[List[Text]] =
    TEXTS.map(t => [t]).union(tuples(TEXTS, TEXTS).map(pair => [pair._1, pair._2]))
  pure val NOBODY: Client = ""
  pure val NO_TARGET: int = -1
  pure val NO_PRED: int = -1
  pure val IDLE: Sender =
    { phase: "idle", id: -1, target: NO_TARGET, result: "", reason: "", past: Set(), renewed: false }

  pure def ids(w: World): Set[int] = 0.to(w.count - 1)

  pure def serves(w: World, c: Client, ch: Chat): bool = {
    val chat = w.chats.get(ch)
    chat.granted and (chat.client == c or chat.interjecting.contains(c))
  }

  pure def shownState(r: Row): str =
    if (not(EXPIRY_STORED) and r.state == "queued" and r.pastLifetime) "failed" else r.state

  pure def shownReason(w: World, r: Row): str =
    if (r.state == "queued" and w.chats.get(r.chat).target == NO_TARGET) "no_reply_target"
    else r.reason

  pure def settled(r: Row): bool = Set("executed", "failed", "unknown").contains(r.state)

  pure def windowCount(w: World): int =
    w.ids().filter(i => w.rows.get(i).inWindow).size()

  pure def eligible(w: World, i: int): bool = {
    val r = w.rows.get(i)
    val ch = w.chats.get(r.chat)
    and {
      r.state == "queued",
      w.serves(r.client, r.chat),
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
    val row = { ...w, rows: w.rows.put(i, { ...r, heard: "" }) }
    if (STREAM) { ...row, pending: w.pending.set(r.client, w.pending.get(r.client).union(Set(i))) }
    else row
  }

  pure def dropUnserved(w: World): World = {
    val unserved = w.ids().filter(i => {
      val r = w.rows.get(i)
      r.state == "queued" and not(w.serves(r.client, r.chat))
    })
    unserved.fold(w, (acc, i) => {
      val r = acc.rows.get(i)
      acc.moved(i, { ...r, state: "failed",
        reason: if (REST_FAILS and unserved.contains(r.pred)) "predecessor_not_executed"
          else "chat_not_allowed" })
    })
  }

  pure def past(w: World): Set[int] = w.ids().filter(i => w.rows.get(i).pastLifetime)

  pure def before(w: World, r: Row): str =
    if (r.pred == NO_PRED) "none" else w.rows.get(r.pred).state

  pure def predExecuted(w: World, r: Row): bool = Set("none", "executed").contains(w.before(r))

  pure def failRest(w: World): World =
    if (not(REST_FAILS)) w
    else range(0, w.count).foldl(w, (acc, i) => {
      val r = acc.rows.get(i)
      if (r.state == "queued" and Set("failed", "unknown").contains(acc.before(r)))
        acc.moved(i, { ...r, state: "failed", reason: "predecessor_not_executed" })
      else acc
    })

  pure def expire(w: World, ended: Set[int]): World = w.ids().fold(w, (acc, i) => {
    val r = acc.rows.get(i)
    if (r.state == "queued" and ended.contains(i))
      acc.moved(i, { ...r, state: "failed", reason: "expired" })
    else acc
  }).failRest()

  pure def expireAll(w: World): World = w.expire(w.past())

  pure def recover(w: World): World = w.ids().fold(w, (acc, i) => {
    val r = acc.rows.get(i)
    if (r.state == "sending") acc.moved(i, { ...r, state: "unknown", reason: "" }) else acc
  }).failRest()

  pure def answer(w: World, result: str, reason: str): World =
    { ...w, sender: { ...w.sender, phase: "result", result: result, reason: reason } }

  pure def aimed(w: World, ch: Chat, target: int): World =
    { ...w, chats: w.chats.set(ch, { ...w.chats.get(ch), target: target }) }

  action init = s' = {
    rows: Map(),
    count: 0,
    chats: CHATS.mapBy(ch => { granted: true, client: FIRST_CLIENT.get(ch), interjecting: INTERJECTING, target: NO_TARGET }),
    held: Set(),
    known: Set(),
    canceled: CHATS.mapBy(_ => false),
    session: 0,
    linkUp: true,
    socket: "up",
    sender: IDLE,
    onPhone: Set(),
    pending: CLIENTS.mapBy(_ => Set()),
    checked: Set(),
  }

  pure val CONFLICT: int = -2

  pure def answerTo(w: World, c: Client, ch: Chat, k: Key, ts: List[Text]): int = {
    val keyed = range(0, w.count).select(i => w.rows.get(i).client == c and w.rows.get(i).key == k)
    if (keyed.length() == 0) w.count
    else if (keyed.foldl([], (held, i) => held.append(w.rows.get(i).text)) == ts
        and w.rows.get(keyed[0]).chat == ch) keyed[0]
    else CONFLICT
  }

  action check(c: Client, ch: Chat, k: Key, ts: List[Text]): bool = all {
    not(CHECK_WITH_INSERT),
    s.serves(c, ch),
    s' = { ...s, checked: s.checked.union(Set({ client: c, chat: ch, key: k, texts: ts })) },
  }

  action post(c: Client, ch: Chat, k: Key, ts: List[Text]): bool = {
    val ask = { client: c, chat: ch, key: k, texts: ts }
    val w = { ...if (EXPIRY_STORED) s.expireAll() else s, checked: s.checked.exclude(Set(ask)) }
    all {
      ts.length() > 0,
      if (CHECK_WITH_INSERT) s.serves(c, ch) else s.checked.contains(ask),
      if (s.answerTo(c, ch, k, ts) != s.count) s' = w
      else all {
        s.count + ts.length() <= MAX_ITEMS,
        s' = ts.foldl(w, (acc, t) => { ...acc.moved(acc.count, {
          client: c, key: k, chat: ch, text: t,
          pred: if (acc.count == s.count) NO_PRED else acc.count - 1,
          state: "queued", reason: "",
          inWindow: false, pastLifetime: false, ran: 0, reachedPhone: false,
          toldFailed: false, toldExecuted: false, ranUnserved: false,
          heard: "",
        }), count: acc.count + 1 }),
      },
    }
  }

  action read(c: Client, i: int): bool = all {
    s.ids().contains(i),
    s.rows.get(i).client == c,
    val w = if (EXPIRY_STORED) s.expireAll() else s
    val r = w.rows.get(i)
    s' = w.setRow(i, { ...r,
      toldFailed: r.toldFailed or r.shownState() == "failed",
      toldExecuted: r.toldExecuted or r.shownState() == "executed",
    }),
  }

  action watch(c: Client): bool = {
    val w = s.expireAll()
    val waiting = w.pending.get(c)
    all {
      STREAM,
      waiting != Set(),
      s' = { ...w,
        rows: w.rows.keys().mapBy(j => {
          val r = w.rows.get(j)
          if (waiting.contains(j)) { ...r, heard: r.state,
            toldFailed: r.toldFailed or r.state == "failed",
            toldExecuted: r.toldExecuted or r.state == "executed",
          }
          else r
        }),
        pending: w.pending.set(c, Set()),
      },
    }
  }

  action lifetimeEnds(i: int): bool = all {
    s.ids().contains(i),
    not(s.rows.get(i).pastLifetime),
    not(LIFETIME_FROM_THE_SEND) or s.predExecuted(s.rows.get(i)),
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

  action readClock: bool = all {
    not(CLOCK_IN_CLAIM),
    s.socket != "down",
    s.sender.phase == "idle",
    s' = { ...s, sender: { ...IDLE, phase: "clocked", past: s.past() } },
  }

  action pick: bool = all {
    s.socket != "down",
    s.sender.phase == (if (CLOCK_IN_CLAIM) "idle" else "clocked"),
    val w = { ...s.expire(if (CLOCK_IN_CLAIM) s.past() else s.sender.past), sender: IDLE }
    val ready = w.ids().filter(i => w.eligible(i))
    if (ready == Set()) s' = w
    else {
      val i = ready.fold(MAX_ITEMS, (m, j) => if (j < m) j else m)
      val r = w.rows.get(i)
      s' = { ...w.moved(i, { ...r, state: "sending", inWindow: true }),
        sender: { ...IDLE, phase: "claimed", id: i } }
    },
  }

  action aim: bool = all {
    s.sender.phase == "claimed",
    val target = s.chats.get(s.rows.get(s.sender.id).chat).target
    s' = if (target == NO_TARGET) s.answer("failed", "no_reply_target")
      else { ...s, sender: { ...s.sender, phase: "aimed", target: target, renewed: false } },
  }

  action call: bool = all {
    s.sender.phase == "aimed",
    if (s.socket == "ended" or not(s.linkUp)) s' = s.answer("failed", "not_connected")
    else if (s.sender.target != s.session) s' = s.answer("failed", "session_ended")
    else if (not(s.known.contains(s.rows.get(s.sender.id).chat)))
      s' = s.answer("failed", if (GONE_KEY_WAITS) "unknown_key" else "refused")
    else {
      val i = s.sender.id
      val r = s.rows.get(i)
      s' = { ...s.setRow(i, { ...r, reachedPhone: true }),
        sender: { ...s.sender, phase: "waiting" },
        onPhone: s.onPhone.union(Set({ id: i, chat: r.chat, session: s.sender.target })) }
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
      else w.answer("failed", if (s.held.contains(q.chat)) "rejected" else "unknown_key"),
  }

  action timeout: bool = all {
    s.sender.phase == "waiting",
    s' = s.answer("unknown", ""),
  }

  action commit: bool = all {
    s.sender.phase == "result",
    val i = s.sender.id
    val r = s.rows.get(i)
    val requeue = s.sender.result == "failed" and
      Set("not_connected", "session_ended", "no_reply_target", "unknown_key").contains(s.sender.reason)
    val reason = if (s.sender.reason == "unknown_key") "no_reply_target" else s.sender.reason
    val row = if (requeue) { ...r, state: "queued", reason: reason, inWindow: false }
      else { ...r, state: s.sender.result, reason: s.sender.reason }
    val w = { ...s.moved(i, row), sender: IDLE }.failRest().dropUnserved()
    s' = if (s.sender.reason == "session_ended")
      { ...w, chats: CHATS.mapBy(ch => {
        val c = w.chats.get(ch)
        if (c.target == s.sender.target) { ...c, target: NO_TARGET } else c
      }) }
      else if (s.sender.reason == "unknown_key" and not(s.sender.renewed)) w.aimed(r.chat, NO_TARGET)
      else w,
  }

  action notify(ch: Chat): bool = all {
    s.linkUp,
    s.socket == "up",
    s' = { ...s.aimed(ch, s.session),
      held: s.held.union(Set(ch)),
      known: s.known.union(Set(ch)),
      canceled: s.canceled.set(ch, false),
      sender: { ...s.sender, renewed: s.sender.phase != "idle" } },
  }

  action dismiss(ch: Chat, cancels: bool): bool = all {
    s.held.contains(ch),
    s' = { ...s, held: s.held.exclude(Set(ch)), canceled: s.canceled.set(ch, cancels) },
  }

  action linkDown: bool = all {
    s.linkUp,
    val w = { ...s, linkUp: false }
    s' = if (s.sender.phase == "waiting") w.answer("unknown", "") else w,
  }

  action linkUpAgain(restarted: bool): bool = all {
    not(s.linkUp),
    not(restarted) or s.session < MAX_SESSION,
    val held = if (restarted) Set() else s.held
    val known = if (KEYS_STATED) held else if (restarted) Set() else s.known
    s' = if (restarted)
        { ...s, linkUp: true, held: held, known: known, session: s.session + 1, onPhone: Set() }
      else { ...s, linkUp: true, held: held, known: known },
  }

  pure def socketEnds(w: World): World = {
    val ended = { ...w, socket: "ended" }
    if (w.sender.phase == "waiting") ended.answer("unknown", "") else ended
  }

  action socketDrops: bool = all {
    s.socket == "up",
    s' = s.socketEnds(),
  }

  action ownerRestarts: bool = {
    val w = if (s.socket == "up") s.socketEnds() else s
    s' = { ...w, linkUp: false, known: Set() }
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
  action deny(ch: Chat): bool =
    s' = { ...s, chats: s.chats.set(ch, { ...s.chats.get(ch), granted: false }) }.dropUnserved()
  action giveChat(ch: Chat, c: Client): bool =
    s' = { ...s, chats: s.chats.set(ch, { ...s.chats.get(ch), client: c }) }.dropUnserved()
  action letInterject(ch: Chat, clients: Set[Client]): bool =
    s' = { ...s, chats: s.chats.set(ch, { ...s.chats.get(ch), interjecting: clients }) }.dropUnserved()

  action ask: bool = {
    nondet c = CLIENTS.oneOf()
    nondet ch = CHATS.oneOf()
    nondet k = KEYS.oneOf()
    nondet ts = ASKS.oneOf()
    any { check(c, ch, k, ts), post(c, ch, k, ts) }
  }

  action hear: bool = {
    nondet c = CLIENTS.oneOf()
    nondet i = 0.to(MAX_ITEMS - 1).oneOf()
    any { read(c, i), watch(c) }
  }

  action send: bool = any {
    ask,
    { nondet i = 0.to(MAX_ITEMS - 1).oneOf() windowSlides(i) },
    pick,
    aim,
    call,
    all { s.onPhone != Set(), nondet q = s.onPhone.oneOf() phoneActs(q) },
    commit,
    { nondet ch = CHATS.oneOf() notify(ch) },
  }

  action flow: bool = any {
    send,
    hear,
    readClock,
    senderStops,
    reconnect,
  }

  action clock: bool = {
    nondet i = 0.to(MAX_ITEMS - 1).oneOf()
    any { lifetimeEnds(i), clockStepsBack(i) }
  }

  action operate: bool = {
    nondet ch = CHATS.oneOf()
    nondet c = CLIENTS.union(Set(NOBODY)).oneOf()
    nondet interjecting = INTERJECTING.powerset().oneOf()
    any { allow(ch), deny(ch), giveChat(ch, c), letInterject(ch, interjecting) }
  }

  action disturb: bool = any {
    clock,
    timeout,
    { nondet ch = CHATS.oneOf() nondet cancels = Bool.oneOf() dismiss(ch, cancels) },
    linkDown,
    { nondet restarted = Bool.oneOf() linkUpAgain(restarted) },
    socketDrops,
    ownerRestarts,
    crash,
    operate,
  }

  action anyStep: bool = any { flow, disturb }

  action sendAmongLosses: bool = any {
    send,
    clock,
    timeout,
    linkDown,
    linkUpAgain(false),
    operate,
  }

  action step: bool = {
    nondet calm = Bool.oneOf()
    if (calm) flow else anyStep
  }

  val oncePerClientKey: bool = s.ids().forall(i => s.ids().forall(j =>
    (i != j and s.rows.get(i).pred == NO_PRED and s.rows.get(j).pred == NO_PRED) implies
      not(s.rows.get(i).client == s.rows.get(j).client and s.rows.get(i).key == s.rows.get(j).key)
  ))

  val itemHoldsItsRequest: bool =
    CLIENTS.forall(c => CHATS.forall(ch => KEYS.forall(k => ASKS.forall(ts => {
      val i = s.answerTo(c, ch, k, ts)
      s.ids().contains(i) implies ts.indices().forall(n => {
        val r = s.rows.get(i + n)
        and {
          r.client == c, r.key == k, r.chat == ch, r.text == ts[n],
          r.pred == (if (n == 0) NO_PRED else i + n - 1),
        }
      })
    }))))

  val restFailsAfterAFailure: bool = s.ids().forall(i => {
    val r = s.rows.get(i)
    Set("failed", "unknown").contains(s.before(r)) implies r.state == "failed"
  })

  val lostChatNamesTheFirstPieceThatWaits: bool = CHATS.forall(ch => {
    val w = { ...s, chats: s.chats.set(ch, { ...s.chats.get(ch), granted: false }) }.dropUnserved()
    s.ids().forall(i => {
      val r = s.rows.get(i)
      (r.state == "queued" and r.chat == ch) implies and {
        w.rows.get(i).state == "failed",
        w.rows.get(i).reason ==
          (if (s.before(r) == "queued") "predecessor_not_executed" else "chat_not_allowed"),
      }
    })
  })

  val noPieceWithoutTheOneBefore: bool = s.ids().forall(i => {
    val r = s.rows.get(i)
    if (r.pred == NO_PRED) true else r.reachedPhone implies s.rows.get(r.pred).ran == 1
  })

  val noPieceExpiresBeforeItsTurn: bool = s.ids().forall(i => {
    val r = s.rows.get(i)
    (r.state == "failed" and r.reason == "expired") implies s.predExecuted(r)
  })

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
    not(s.pending.get(r.client).contains(i)) implies r.heard == r.state
  })

  val failedHasReason: bool = s.ids().forall(i =>
    s.rows.get(i).state == "failed" implies s.rows.get(i).reason != ""
  )

  val unknownOnlyIfReachedPhone: bool = s.ids().forall(i =>
    s.rows.get(i).state == "unknown" implies s.rows.get(i).reachedPhone
  )

  val ranOnlyForServedChat: bool = s.ids().forall(i => not(s.rows.get(i).ranUnserved))

  val noQueuedItemThatCannotGo: bool = s.ids().forall(i => {
    val r = s.rows.get(i)
    (r.state == "queued" and not(r.pastLifetime)) implies s.serves(r.client, r.chat)
  })

  val orderWithinChat: bool = s.ids().forall(j => 0.to(j - 1).forall(i => {
    val earlier = s.rows.get(i)
    val later = s.rows.get(j)
    and {
      earlier.chat == later.chat,
      Set("queued", "sending").contains(earlier.state),
    } implies and { Set("queued", "failed").contains(later.state), not(later.reachedPhone) }
  }))

  val windowIsKept: bool = s.windowCount() <= SENDS_PER_WINDOW

  val replyStaysInItsSession: bool = s.onPhone.forall(q => q.session == s.session)

  val noRejectedReply: bool = s.ids().forall(i => s.rows.get(i).reason != "rejected")

  val noSessionEndedFailure: bool = s.ids().forall(i =>
    s.rows.get(i).state == "failed" implies s.rows.get(i).reason != "session_ended"
  )

  val noReplyRefusedForAKeyTheCompanionHolds: bool = and {
    s.sender.phase == "result",
    s.sender.reason == "refused",
  } implies not(s.held.contains(s.rows.get(s.sender.id).chat))

  val heldKeyIsATarget: bool = s.held.forall(ch => s.chats.get(ch).target == s.session)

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
    restFailsAfterAFailure,
    lostChatNamesTheFirstPieceThatWaits,
    noPieceWithoutTheOneBefore,
    noPieceExpiresBeforeItsTurn,
    handedAtMostOnce,
    outcomeMatchesPhone,
    toldTruth,
    streamIsCurrent,
    failedHasReason,
    unknownOnlyIfReachedPhone,
    ranOnlyForServedChat,
    orderWithinChat,
    windowIsKept,
    replyStaysInItsSession,
    noReplyRefusedForAKeyTheCompanionHolds,
    heldKeyIsATarget,
  }

  temporal fairness = and {
    strongFair(pick, s),
    weakFair(aim, s),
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
    INTERJECTING = Set("c2"),
    FIRST_CLIENT = Map("x1" -> "c1", "x2" -> "c2"),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1", "t2"),
    MAX_ITEMS = 3,
    MAX_SESSION = 2,
    SENDS_PER_WINDOW = 1,
    CLOCK_STEPS_BACK = true,
    STREAM = true,
    CHECK_WITH_INSERT = true,
    CLOCK_IN_CLAIM = true,
    EXPIRY_STORED = true,
    KEYS_STATED = true,
    GONE_KEY_WAITS = true,
    REST_FAILS = true,
    LIFETIME_FROM_THE_SEND = true,
  ).*
}

module outbox_tlc {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1"),
    CLIENTS = Set("c1"),
    INTERJECTING = Set(),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1"),
    MAX_ITEMS = 2,
    MAX_SESSION = 1,
    SENDS_PER_WINDOW = 1,
    CLOCK_STEPS_BACK = true,
    STREAM = false,
    CHECK_WITH_INSERT = true,
    CLOCK_IN_CLAIM = true,
    EXPIRY_STORED = true,
    KEYS_STATED = true,
    GONE_KEY_WAITS = true,
    REST_FAILS = true,
    LIFETIME_FROM_THE_SEND = true,
  ).*
}

module outbox_two_clients {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1"),
    CLIENTS = Set("c1", "c2"),
    INTERJECTING = Set("c2"),
    KEYS = Set("k1"),
    TEXTS = Set("t1"),
    MAX_ITEMS = 4,
    MAX_SESSION = 0,
    SENDS_PER_WINDOW = 1,
    CLOCK_STEPS_BACK = false,
    STREAM = false,
    CHECK_WITH_INSERT = true,
    CLOCK_IN_CLAIM = true,
    EXPIRY_STORED = true,
    KEYS_STATED = true,
    GONE_KEY_WAITS = true,
    REST_FAILS = true,
    LIFETIME_FROM_THE_SEND = true,
  ).*
}

module outbox_settles {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1"),
    CLIENTS = Set("c1"),
    INTERJECTING = Set(),
    KEYS = Set("k1"),
    TEXTS = Set("t1"),
    MAX_ITEMS = 2,
    MAX_SESSION = 1,
    SENDS_PER_WINDOW = 1,
    CLOCK_STEPS_BACK = false,
    STREAM = false,
    CHECK_WITH_INSERT = true,
    CLOCK_IN_CLAIM = true,
    EXPIRY_STORED = true,
    KEYS_STATED = true,
    GONE_KEY_WAITS = true,
    REST_FAILS = true,
    LIFETIME_FROM_THE_SEND = true,
  ).*
}
