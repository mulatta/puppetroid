module write_turn {
  type Device = str
  type Adapter = str
  type Holder = str

  const DEVICES: Set[Device]
  const ADAPTER_DEVICE: Adapter -> Device
  const OPERATORS: Set[Holder]
  const TAKERS: Set[Adapter]
  const TURN_OPS: Set[str]
  const WAIT_FOR_OPS: bool
  const PERSIST_RETURNING: bool
  const CONFIRM_STOP: bool
  const STOP_AFTER_POPUP: bool
  const COUNT_UNPLUG: bool
  const VERSION_BEFORE_READ: bool
  const TAKE_WAITS_FOR_STOP: bool
  const NOBODY_PASSES_A_TAKE: bool

  pure val ADAPTERS: Set[Adapter] = ADAPTER_DEVICE.keys()
  pure val HOLDERS: Set[Holder] = ADAPTERS.union(OPERATORS)

  type AfterLease = ToIdle | ToHandoff

  type Hold = NoHold | HeldBy(Adapter) | TakenBy(Adapter)

  type Turn =
    | Idle
    | Reconciling
    | Leased(Holder)
    | Draining({ adapter: Holder, then: AfterLease })
    | Shell
    | Acting
    | Reading
    | Seen
    | Taking
    | Handoff
    | Returning

  type DeviceState = {
    turn: Turn,
    hold: Hold,
    knownStopped: bool,
    takerPassed: bool,
    asking: Set[Adapter],
    refusedUnused: bool,
    grantedUsed: bool,
    connected: bool,
    awaited: Set[Holder],
    onPhone: int,
    unconfirmed: bool,
    restoreOp: bool,
    owesRestore: bool,
    reconcileOp: bool,
    operatorAttached: bool,
    owesReconcile: bool,
    shellOp: bool,
    actOp: bool,
    popupTap: bool,
    outside: int,
    readCurrent: bool,
    wroteSinceRead: bool,
    seenOp: bool,
    seenOverWrite: bool,
    warm: bool,
  }

  var devices: Device -> DeviceState

  pure val START: DeviceState = {
    turn: Idle,
    hold: NoHold,
    knownStopped: false,
    takerPassed: false,
    asking: Set(),
    refusedUnused: false,
    grantedUsed: false,
    connected: true,
    awaited: Set(),
    onPhone: 0,
    unconfirmed: false,
    restoreOp: false,
    owesRestore: false,
    reconcileOp: false,
    operatorAttached: false,
    owesReconcile: false,
    shellOp: false,
    actOp: false,
    popupTap: false,
    outside: 0,
    readCurrent: false,
    wroteSinceRead: false,
    seenOp: false,
    seenOverWrite: false,
    warm: false,
  }

  pure def holder(t: Turn): Set[Holder] = match t {
    | Leased(a) => Set(a)
    | Draining(x) => Set(x.adapter)
    | _ => Set()
  }

  pure def heldByAnother(s: DeviceState, a: Holder): bool = match s.hold {
    | HeldBy(b) => a != b
    | TakenBy(b) => a != b
    | NoHold => false
  }

  pure def taken(s: DeviceState): bool = match s.hold {
    | TakenBy(_) => true
    | _ => false
  }

  pure def holdOf(s: DeviceState, a: Adapter): Hold = if (taken(s)) s.hold else HeldBy(a)

  pure def usedByAnother(s: DeviceState, a: Holder): bool = match s.turn {
    | Leased(b) => a != b
    | _ => heldByAnother(s, a)
  }

  pure def refuse(s: DeviceState, who: Set[Adapter]): DeviceState = {
    ...s,
    asking: s.asking.exclude(who),
    refusedUnused: s.refusedUnused or who.exists(a => not(usedByAnother(s, a))),
  }

  pure def nowUsed(s: DeviceState): DeviceState =
    refuse(s, s.asking.filter(a => usedByAnother(s, a)))

  pure def writerCount(s: DeviceState): int =
    s.onPhone
      + (if (s.restoreOp) 1 else 0)
      + (if (s.reconcileOp) 1 else 0)
      + (if (s.operatorAttached) 1 else 0)
      + (if (s.shellOp) 1 else 0)
      + (if (s.actOp) 1 else 0)
      + (if (s.seenOp) 1 else 0)
      + s.outside

  pure def canWrite(s: DeviceState): bool = s.connected and not(s.unconfirmed)

  pure def counted(s: DeviceState): DeviceState =
    { ...s, readCurrent: false, wroteSinceRead: true }

  pure def uncounted(s: DeviceState): DeviceState = { ...s, wroteSinceRead: true }

  pure def canHoldTurn(s: DeviceState, a: Adapter): bool =
    s.turn == Idle and s.canWrite() and not(heldByAnother(s, a))

  pure def canReadStart(s: DeviceState, a: Adapter): bool = canHoldTurn(s, a)
  pure def applyReadStart(s: DeviceState, a: Adapter): DeviceState = nowUsed({
    ...s,
    turn: Reading,
    hold: holdOf(s, a),
    readCurrent: true,
    wroteSinceRead: writerCount(s) > 0,
    warm: false,
  })

  pure def canReadEnd(s: DeviceState): bool = s.turn == Reading
  pure def applyReadEnd(s: DeviceState, keep: bool, early: bool): DeviceState =
    { ...s, turn: Idle, readCurrent: s.readCurrent or not(early), warm: keep and s.canWrite() }

  pure def canSeenStart(s: DeviceState, a: Adapter): bool =
    canHoldTurn(s, a) and s.readCurrent
  pure def applySeenStart(s: DeviceState, a: Adapter, popup: bool): DeviceState =
    counted(nowUsed({
      ...s,
      turn: Seen,
      hold: holdOf(s, a),
      seenOp: true,
      popupTap: popup,
      seenOverWrite: s.seenOverWrite or s.wroteSinceRead,
      warm: false,
    }))

  pure def canSeenEnd(s: DeviceState): bool = s.seenOp
  pure def applySeenEnd(s: DeviceState, keep: bool, look: bool): DeviceState = {
    val ended = {
      ...s,
      turn: if (s.turn == Seen) Idle else s.turn,
      seenOp: false,
      popupTap: false,
      warm: keep and s.canWrite(),
    }
    if (look and s.canWrite()) { ...ended, readCurrent: true, wroteSinceRead: writerCount(ended) > 0 }
    else ended
  }

  pure def applySeenUnknown(s: DeviceState, confirm: bool): DeviceState =
    if (confirm) applySeenEnd(s, false, false)
    else applySeenEnd({ ...s, onPhone: s.onPhone + 1 }, true, s.popupTap)

  pure def opRuns(s: DeviceState): bool = s.turn == Reading or s.turn == Seen

  pure def canHoldEnd(s: DeviceState): bool = s.hold != NoHold
  pure def canHoldRest(s: DeviceState): bool = canHoldEnd(s) and not(opRuns(s))
  pure def applyHoldEnd(s: DeviceState): DeviceState = { ...s, hold: NoHold }

  pure def free(s: DeviceState): bool = s.turn == Idle and s.hold == NoHold and s.canWrite()

  pure def canCoolDown(s: DeviceState): bool = s.turn == Idle and s.warm
  pure def applyCoolDown(s: DeviceState): DeviceState = { ...s, warm: false }

  pure def stopWarm(s: DeviceState): DeviceState =
    { ...s, warm: false, unconfirmed: s.unconfirmed or s.warm }

  pure def leaving(s: DeviceState, a: Holder, after: AfterLease, wait: bool): DeviceState =
    if (wait) {
      { ...s, turn: Draining({ adapter: a, then: after }), owesRestore: after == ToIdle }
    }
    else { ...s, turn: if (after == ToIdle) Idle else Handoff }

  pure def canReconcileStart(s: DeviceState): bool = free(s)
  pure def applyReconcileStart(s: DeviceState): DeviceState =
    counted({ ...s, turn: Reconciling, reconcileOp: true, warm: false })

  pure def canReturnRun(s: DeviceState): bool =
    s.turn == Returning and s.canWrite() and not(s.reconcileOp)
  pure def applyReturnRun(s: DeviceState): DeviceState = counted({ ...s, reconcileOp: true })

  pure def canReconcileEnd(s: DeviceState): bool = s.reconcileOp
  pure def applyReconcileEnd(s: DeviceState): DeviceState =
    if (s.turn == Returning) { ...s, turn: Idle, reconcileOp: false, owesReconcile: false }
    else if (s.turn == Reconciling) { ...s, turn: Idle, reconcileOp: false }
    else { ...s, reconcileOp: false }

  pure def mayLease(h: Holder, d: Device): bool =
    if (ADAPTERS.contains(h)) ADAPTER_DEVICE.get(h) == d else OPERATORS.contains(h)

  pure def canLeaseOpen(s: DeviceState, a: Holder): bool =
    s.turn == Idle and (OPERATORS.contains(a) or not(heldByAnother(s, a)))
      and not(NOBODY_PASSES_A_TAKE and taken(s))
  pure def applyLeaseOpen(s: DeviceState, a: Holder): DeviceState =
    nowUsed({
      ...stopWarm(s),
      turn: Leased(a),
      hold: NoHold,
      takerPassed: s.takerPassed or taken(s),
    })

  pure def canAsk(s: DeviceState, a: Adapter): bool = not(s.asking.contains(a))
  pure def applyAsk(s: DeviceState, a: Adapter): DeviceState = {
    val asked = { ...s, asking: s.asking.union(Set(a)) }
    if (usedByAnother(s, a)) refuse(asked, Set(a)) else asked
  }

  pure def canAskedOpen(s: DeviceState, a: Adapter): bool =
    s.asking.contains(a) and canLeaseOpen(s, a)
  pure def applyAskedOpen(s: DeviceState, a: Adapter): DeviceState =
    applyLeaseOpen(
      {
        ...s,
        asking: s.asking.exclude(Set(a)),
        grantedUsed: s.grantedUsed or usedByAnother(s, a),
      },
      a
    )

  pure def canOpStart(s: DeviceState, a: Holder): bool =
    s.turn == Leased(a) and s.canWrite() and not(s.awaited.contains(a))
  pure def applyOpStart(s: DeviceState, a: Holder, popup: bool): DeviceState =
    counted({ ...s, awaited: s.awaited.union(Set(a)), onPhone: s.onPhone + 1, popupTap: popup })

  pure def canPopupEnd(s: DeviceState, a: Holder): bool =
    s.awaited.contains(a) and s.popupTap and s.connected
  pure def applyPopupEnd(s: DeviceState): DeviceState =
    counted({ ...s, popupTap: false, onPhone: if (s.onPhone > 0) s.onPhone else 1 })

  pure def canOpEnd(s: DeviceState, a: Holder): bool =
    s.awaited.contains(a) and s.connected and not(s.popupTap)
  pure def applyOpEnd(s: DeviceState, a: Holder): DeviceState =
    { ...s, awaited: s.awaited.exclude(Set(a)), onPhone: if (s.onPhone > 0) s.onPhone - 1 else 0 }

  pure def canOpAbandon(s: DeviceState, a: Holder): bool = s.awaited.contains(a)
  pure def applyOpAbandon(s: DeviceState, a: Holder, confirm: bool, afterPopup: bool): DeviceState =
    if (s.popupTap and not(afterPopup)) counted({ ...s, popupTap: false, onPhone: s.onPhone + 1 })
    else { ...s, awaited: s.awaited.exclude(Set(a)), popupTap: false, unconfirmed: confirm }

  pure def canShellStart(s: DeviceState): bool = free(s)
  pure def applyShellStart(s: DeviceState): DeviceState =
    counted({ ...s, turn: Shell, shellOp: true, warm: false })

  pure def canShellEnd(s: DeviceState): bool = s.shellOp
  pure def applyShellEnd(s: DeviceState): DeviceState =
    { ...s, turn: if (s.turn == Shell) Idle else s.turn, shellOp: false }

  pure def canActStart(s: DeviceState): bool = free(s)
  pure def applyActStart(s: DeviceState): DeviceState =
    counted({ ...s, turn: Acting, actOp: true, warm: false })

  pure def canActEnd(s: DeviceState): bool = s.actOp
  pure def applyActEnd(s: DeviceState, keep: bool): DeviceState =
    if (s.turn == Acting) { ...s, turn: Idle, actOp: false, warm: keep and s.canWrite() }
    else counted({ ...s, actOp: false })

  pure def canStopServer(s: DeviceState): bool =
    s.unconfirmed and s.connected and s.awaited == Set() and not(s.restoreOp) and not(s.reconcileOp)
      and not(s.shellOp) and not(s.actOp) and not(s.seenOp) and s.turn != Reading
  pure def applyStopServer(s: DeviceState): DeviceState =
    { ...s, awaited: Set(), onPhone: 0, unconfirmed: false }

  pure def canLeaseClose(s: DeviceState): bool = match s.turn {
    | Leased(_) => true
    | _ => false
  }
  pure def applyLeaseClose(s: DeviceState, wait: bool): DeviceState = match s.turn {
    | Leased(a) => leaving(s, a, ToIdle, wait)
    | _ => s
  }

  pure def canHandoffRequest(s: DeviceState, a: Adapter): bool = s.turn == Leased(a)
  pure def applyHandoffRequest(s: DeviceState, a: Adapter, wait: bool): DeviceState =
    leaving(s, a, ToHandoff, wait)

  pure def canHandoffTake(s: DeviceState): bool = match s.turn {
    | Idle => true
    | Leased(_) => true
    | Draining(x) => x.then == ToIdle
    | _ => false
  }
  pure def applyHandoffTake(s: DeviceState, wait: bool): DeviceState = match s.turn {
    | Idle => { ...stopWarm(s), turn: Handoff, hold: NoHold }
    | Leased(a) => leaving(s, a, ToHandoff, wait)
    | Draining(x) => { ...s, turn: Draining({ ...x, then: ToHandoff }), owesRestore: false }
    | _ => s
  }

  pure def canTake(s: DeviceState, a: Adapter): bool = and {
    TAKERS.contains(a),
    s.hold != TakenBy(a),
    match s.turn {
      | Handoff => false
      | Returning => false
      | Draining(x) => x.then == ToIdle
      | _ => true
    },
  }
  pure def applyTake(s: DeviceState, a: Adapter): DeviceState = nowUsed({
    ...s,
    turn: Taking,
    hold: TakenBy(a),
    knownStopped: false,
    awaited: Set(),
    onPhone: writerCount(s),
    unconfirmed: s.unconfirmed or s.warm or writerCount(s) > 0,
    restoreOp: false,
    owesRestore: false,
    reconcileOp: false,
    shellOp: false,
    actOp: false,
    popupTap: false,
    seenOp: false,
    readCurrent: false,
    warm: false,
  })

  pure def canTakeEnd(s: DeviceState): bool =
    s.turn == Taking and (TAKE_WAITS_FOR_STOP implies s.canWrite())
  pure def applyTakeEnd(s: DeviceState): DeviceState = { ...s, turn: Idle, knownStopped: true }

  pure def canTakeUnsure(s: DeviceState): bool = s.turn == Taking
  pure def applyTakeUnsure(s: DeviceState): DeviceState = { ...s, turn: Idle }

  pure def canRestoreStart(s: DeviceState): bool = match s.turn {
    | Draining(_) => s.owesRestore and not(s.restoreOp) and s.awaited == Set() and s.canWrite()
    | _ => false
  }
  pure def applyRestoreStart(s: DeviceState): DeviceState = counted({ ...s, restoreOp: true })

  pure def canRestoreEnd(s: DeviceState): bool = s.restoreOp
  pure def applyRestoreEnd(s: DeviceState): DeviceState =
    { ...s, restoreOp: false, owesRestore: s.owesRestore and not(s.canWrite()) }

  pure def canRestoreFail(s: DeviceState): bool =
    s.owesRestore and not(s.restoreOp) and s.awaited == Set() and s.connected
  pure def applyRestoreFail(s: DeviceState): DeviceState = { ...s, owesRestore: false }

  pure def canDrainDone(s: DeviceState): bool = match s.turn {
    | Draining(_) => s.awaited == Set() and not(s.restoreOp) and not(s.owesRestore)
    | _ => false
  }
  pure def applyDrainDone(s: DeviceState): DeviceState = match s.turn {
    | Draining(x) => { ...s, turn: if (x.then == ToIdle) Idle else Handoff, owesRestore: false }
    | _ => s
  }

  pure def canAttach(s: DeviceState): bool =
    s.turn == Handoff and s.canWrite() and not(s.operatorAttached)
  pure def applyAttach(s: DeviceState): DeviceState = counted({ ...s, operatorAttached: true })

  pure def canDetach(s: DeviceState): bool = s.operatorAttached
  pure def applyDetach(s: DeviceState): DeviceState = { ...s, operatorAttached: false }

  pure def canHandoffEnd(s: DeviceState): bool = s.turn == Handoff
  pure def applyHandoffEnd(s: DeviceState): DeviceState =
    { ...s, turn: Returning, operatorAttached: false, owesReconcile: true }

  pure def applyUnplug(s: DeviceState, confirm: bool, count: bool): DeviceState =
    {
      ...s,
      connected: false,
      unconfirmed: confirm,
      warm: false,
      readCurrent: s.readCurrent and not(count),
      wroteSinceRead: true,
    }

  pure def applyRestart(s: DeviceState, persistReturning: bool, confirm: bool): DeviceState = {
    val turn = match s.turn {
      | Handoff => Handoff
      | Draining(x) => if (x.then == ToHandoff) Handoff else Idle
      | Returning => if (persistReturning) Returning else Idle
      | _ => Idle
    }
    {
      ...s,
      turn: turn,
      hold: NoHold,
      knownStopped: false,
      asking: Set(),
      awaited: Set(),
      unconfirmed: confirm,
      restoreOp: false,
      owesRestore: false,
      reconcileOp: false,
      operatorAttached: false,
      shellOp: false,
      actOp: false,
      popupTap: false,
      outside: 0,
      readCurrent: false,
      seenOp: false,
      warm: false,
    }
  }

  action init = devices' = DEVICES.mapBy(_ => START)

  action update(d: Device, s: DeviceState): bool = devices' = devices.set(d, s)

  action reconcileStart(d: Device): bool = all {
    canReconcileStart(devices.get(d)),
    update(d, applyReconcileStart(devices.get(d))),
  }

  action returnRun(d: Device): bool = all {
    canReturnRun(devices.get(d)),
    update(d, applyReturnRun(devices.get(d))),
  }

  action reconcileEnd(d: Device): bool = all {
    canReconcileEnd(devices.get(d)),
    update(d, applyReconcileEnd(devices.get(d))),
  }

  action requestedRun(d: Device): bool =
    if (TURN_OPS.contains("device.reconcile")) reconcileStart(d) else outsideStart(d)

  action leaseOpenOn(h: Holder, d: Device): bool = all {
    mayLease(h, d),
    canLeaseOpen(devices.get(d), h),
    update(d, applyLeaseOpen(devices.get(d), h)),
  }

  action leaseAsk(a: Adapter): bool = {
    val d = ADAPTER_DEVICE.get(a)
    all {
      canAsk(devices.get(d), a),
      update(d, applyAsk(devices.get(d), a)),
    }
  }

  action askedLeaseOpens(a: Adapter): bool = {
    val d = ADAPTER_DEVICE.get(a)
    all {
      canAskedOpen(devices.get(d), a),
      update(d, applyAskedOpen(devices.get(d), a)),
    }
  }

  action holdRests(d: Device): bool = all {
    canHoldRest(devices.get(d)),
    update(d, applyHoldEnd(devices.get(d))),
  }

  action holdEnds(d: Device): bool = all {
    canHoldEnd(devices.get(d)),
    update(d, applyHoldEnd(devices.get(d))),
  }

  action opStartWith(h: Holder, d: Device, popup: bool): bool = all {
    canOpStart(devices.get(d), h),
    update(d, applyOpStart(devices.get(d), h, popup)),
  }

  action opStartOn(h: Holder, d: Device): bool = opStartWith(h, d, false)
  action opPopupOn(h: Holder, d: Device): bool = opStartWith(h, d, true)

  action popupEndOn(h: Holder, d: Device): bool = all {
    canPopupEnd(devices.get(d), h),
    update(d, applyPopupEnd(devices.get(d))),
  }

  action opEndOn(h: Holder, d: Device): bool = all {
    canOpEnd(devices.get(d), h),
    update(d, applyOpEnd(devices.get(d), h)),
  }

  action opAbandonOn(h: Holder, d: Device): bool = all {
    canOpAbandon(devices.get(d), h),
    update(d, applyOpAbandon(devices.get(d), h, CONFIRM_STOP, STOP_AFTER_POPUP)),
  }

  action leaseOpen(a: Adapter): bool = leaseOpenOn(a, ADAPTER_DEVICE.get(a))
  action opStart(a: Adapter): bool = opStartOn(a, ADAPTER_DEVICE.get(a))
  action opPopup(a: Adapter): bool = opPopupOn(a, ADAPTER_DEVICE.get(a))
  action popupEnd(a: Adapter): bool = popupEndOn(a, ADAPTER_DEVICE.get(a))
  action opEnd(a: Adapter): bool = opEndOn(a, ADAPTER_DEVICE.get(a))
  action opAbandon(a: Adapter): bool = opAbandonOn(a, ADAPTER_DEVICE.get(a))

  action shellStart(d: Device): bool =
    if (TURN_OPS.contains("device.shell")) all {
      canShellStart(devices.get(d)),
      update(d, applyShellStart(devices.get(d))),
    }
    else outsideStart(d)

  action shellEnd(d: Device): bool = all {
    canShellEnd(devices.get(d)),
    update(d, applyShellEnd(devices.get(d))),
  }

  action actStart(d: Device): bool =
    if (TURN_OPS.contains("notifications.act")) all {
      canActStart(devices.get(d)),
      update(d, applyActStart(devices.get(d))),
    }
    else all {
      devices.get(d).connected,
      not(devices.get(d).actOp),
      update(d, uncounted({ ...devices.get(d), actOp: true })),
    }

  action actEndKeeping(d: Device, keep: bool): bool = all {
    canActEnd(devices.get(d)),
    update(d, applyActEnd(devices.get(d), keep)),
  }

  action actEnd(d: Device): bool = actEndKeeping(d, false)
  action actEndWarm(d: Device): bool = actEndKeeping(d, true)

  action outsideStart(d: Device): bool = all {
    devices.get(d).connected,
    update(d, uncounted({ ...devices.get(d), outside: devices.get(d).outside + 1 })),
  }

  action outsideEnd(d: Device): bool = all {
    devices.get(d).outside > 0,
    update(d, { ...devices.get(d), outside: devices.get(d).outside - 1 }),
  }

  action readStart(a: Adapter): bool = {
    val d = ADAPTER_DEVICE.get(a)
    all {
      canReadStart(devices.get(d), a),
      update(d, applyReadStart(devices.get(d), a)),
    }
  }

  action readEndKeeping(d: Device, keep: bool): bool = all {
    canReadEnd(devices.get(d)),
    update(d, applyReadEnd(devices.get(d), keep, VERSION_BEFORE_READ)),
  }

  action readEnd(d: Device): bool = readEndKeeping(d, false)
  action readEndWarm(d: Device): bool = readEndKeeping(d, true)

  action seenStartWith(a: Adapter, popup: bool): bool = {
    val d = ADAPTER_DEVICE.get(a)
    all {
      canSeenStart(devices.get(d), a),
      update(d, applySeenStart(devices.get(d), a, popup)),
    }
  }

  action seenStart(a: Adapter): bool = seenStartWith(a, false)
  action seenPopup(a: Adapter): bool = seenStartWith(a, true)

  action seenEndWith(d: Device, keep: bool, look: bool): bool = all {
    canSeenEnd(devices.get(d)),
    update(d, applySeenEnd(devices.get(d), keep, look)),
  }

  action seenEnd(d: Device): bool = seenEndWith(d, false, false)
  action seenEndWarm(d: Device): bool = seenEndWith(d, true, false)
  action seenEndLook(d: Device): bool = seenEndWith(d, false, true)
  action seenEndLookWarm(d: Device): bool = seenEndWith(d, true, true)

  action seenUnknown(d: Device): bool = all {
    canSeenEnd(devices.get(d)),
    update(
      d,
      applySeenUnknown(
        devices.get(d),
        CONFIRM_STOP and (STOP_AFTER_POPUP or not(devices.get(d).popupTap))
      )
    ),
  }

  action coolDown(d: Device): bool = all {
    canCoolDown(devices.get(d)),
    update(d, applyCoolDown(devices.get(d))),
  }

  action phoneFinishes(d: Device): bool = {
    val s = devices.get(d)
    all {
      s.onPhone > 0,
      update(d, { ...s, onPhone: s.onPhone - 1 }),
    }
  }

  action stopServer(d: Device): bool = all {
    canStopServer(devices.get(d)),
    update(d, applyStopServer(devices.get(d))),
  }

  action restoreStart(d: Device): bool = all {
    canRestoreStart(devices.get(d)),
    update(d, applyRestoreStart(devices.get(d))),
  }

  action restoreEnd(d: Device): bool = all {
    canRestoreEnd(devices.get(d)),
    update(d, applyRestoreEnd(devices.get(d))),
  }

  action restoreEndConnected(d: Device): bool = all {
    devices.get(d).canWrite(),
    restoreEnd(d),
  }

  action restoreFail(d: Device): bool = all {
    canRestoreFail(devices.get(d)),
    update(d, applyRestoreFail(devices.get(d))),
  }

  action leaseClose(d: Device): bool = all {
    canLeaseClose(devices.get(d)),
    update(d, applyLeaseClose(devices.get(d), WAIT_FOR_OPS)),
  }

  action leaseCloseWithoutRestore(d: Device): bool = all {
    canLeaseClose(devices.get(d)),
    update(d, { ...applyLeaseClose(devices.get(d), WAIT_FOR_OPS), owesRestore: false }),
  }

  action handoffRequest(a: Adapter): bool = {
    val d = ADAPTER_DEVICE.get(a)
    all {
      canHandoffRequest(devices.get(d), a),
      update(d, applyHandoffRequest(devices.get(d), a, WAIT_FOR_OPS)),
    }
  }

  action handoffTake(d: Device): bool = all {
    canHandoffTake(devices.get(d)),
    update(d, applyHandoffTake(devices.get(d), WAIT_FOR_OPS)),
  }

  action take(a: Adapter): bool = {
    val d = ADAPTER_DEVICE.get(a)
    all {
      canTake(devices.get(d), a),
      update(d, applyTake(devices.get(d), a)),
    }
  }

  action takeEnd(d: Device): bool = all {
    canTakeEnd(devices.get(d)),
    update(d, applyTakeEnd(devices.get(d))),
  }

  action takeUnsure(d: Device): bool = all {
    canTakeUnsure(devices.get(d)),
    update(d, applyTakeUnsure(devices.get(d))),
  }

  action drainDone(d: Device): bool = all {
    canDrainDone(devices.get(d)),
    update(d, applyDrainDone(devices.get(d))),
  }

  action operatorAttach(d: Device): bool = all {
    canAttach(devices.get(d)),
    update(d, applyAttach(devices.get(d))),
  }

  action operatorDetach(d: Device): bool = all {
    canDetach(devices.get(d)),
    update(d, applyDetach(devices.get(d))),
  }

  action handoffEnd(d: Device): bool = all {
    canHandoffEnd(devices.get(d)),
    update(d, applyHandoffEnd(devices.get(d))),
  }

  action unplug(d: Device): bool = all {
    devices.get(d).connected,
    update(d, applyUnplug(devices.get(d), CONFIRM_STOP, COUNT_UNPLUG)),
  }

  action plug(d: Device): bool = all {
    not(devices.get(d).connected),
    update(d, { ...devices.get(d), connected: true }),
  }

  action restart: bool =
    devices' = devices.keys().mapBy(d => applyRestart(devices.get(d), PERSIST_RETURNING, CONFIRM_STOP))

  action step: bool = {
    nondet d = DEVICES.oneOf()
    nondet a = ADAPTERS.oneOf()
    nondet h = HOLDERS.oneOf()
    any {
      reconcileStart(d),
      requestedRun(d),
      returnRun(d),
      reconcileEnd(d),
      leaseOpenOn(h, d),
      leaseAsk(a),
      askedLeaseOpens(a),
      holdRests(d),
      holdEnds(d),
      opStartOn(h, d),
      opPopupOn(h, d),
      popupEndOn(h, d),
      opEndOn(h, d),
      opAbandonOn(h, d),
      shellStart(d),
      shellEnd(d),
      actStart(d),
      actEnd(d),
      actEndWarm(d),
      readStart(a),
      readEnd(d),
      readEndWarm(d),
      seenStart(a),
      seenPopup(a),
      seenEnd(d),
      seenEndWarm(d),
      seenEndLook(d),
      seenEndLookWarm(d),
      seenUnknown(d),
      coolDown(d),
      outsideEnd(d),
      phoneFinishes(d),
      stopServer(d),
      restoreStart(d),
      restoreEnd(d),
      restoreFail(d),
      leaseClose(d),
      leaseCloseWithoutRestore(d),
      handoffRequest(a),
      handoffTake(d),
      take(a),
      takeEnd(d),
      takeUnsure(d),
      drainDone(d),
      operatorAttach(d),
      operatorDetach(d),
      handoffEnd(d),
      unplug(d),
      plug(d),
      restart,
    }
  }

  val oneWriter: bool = DEVICES.forall(d => writerCount(devices.get(d)) <= 1)

  val writersHoldTurn: bool = DEVICES.forall(d => {
    val s = devices.get(d)
    and {
      s.awaited.subseteq(s.turn.holder()),
      s.onPhone > 0 implies (s.turn.holder() != Set() or s.unconfirmed),
      s.restoreOp implies s.turn.holder() != Set(),
      s.reconcileOp implies (s.turn == Reconciling or s.turn == Returning),
      s.operatorAttached implies s.turn == Handoff,
      s.shellOp implies s.turn == Shell,
      s.actOp implies s.turn == Acting,
      s.seenOp implies s.turn == Seen,
      s.outside == 0,
    }
  })

  val warmOnlyWhenIdle: bool = DEVICES.forall(d => {
    val s = devices.get(d)
    s.warm implies (s.turn == Idle and s.canWrite() and writerCount(s) == 0)
  })

  val holdKeepsOthersOut: bool = DEVICES.forall(d => {
    val s = devices.get(d)
    (s.hold != NoHold and not(taken(s))) implies and {
      s.turn == Idle or opRuns(s),
      writerCount(s) == (if (s.seenOp) 1 else 0),
    }
  })

  val onlyTheTakerWrites: bool = DEVICES.forall(d => {
    val s = devices.get(d)
    and {
      taken(s) implies (s.turn == Idle or s.turn == Taking or opRuns(s)),
      (taken(s) and s.knownStopped) implies writerCount(s) == (if (s.seenOp) 1 else 0),
    }
  })

  val nobodyPassesATaker: bool = DEVICES.forall(d => not(devices.get(d).takerPassed))

  val refusedOnlyWhileUsed: bool = DEVICES.forall(d => not(devices.get(d).refusedUnused))
  val neverGrantedWhileUsed: bool = DEVICES.forall(d => not(devices.get(d).grantedUsed))
  val nobodyAsksBesideAUser: bool = DEVICES.forall(d => {
    val s = devices.get(d)
    s.asking.forall(a => not(usedByAnother(s, a)))
  })

  val seenOnItsVersion: bool = DEVICES.forall(d => not(devices.get(d).seenOverWrite))

  val noLeaseBeforeReturnRun: bool = DEVICES.forall(d => {
    val s = devices.get(d)
    s.owesReconcile implies s.turn.holder() == Set()
  })

  temporal progress = and {
    DEVICES.forall(d => and {
      strongFair(reconcileEnd(d), devices),
      strongFair(returnRun(d), devices),
      strongFair(leaseClose(d), devices),
      strongFair(stopServer(d), devices),
      strongFair(restoreStart(d), devices),
      strongFair(restoreEnd(d), devices),
      strongFair(restoreEndConnected(d), devices),
      strongFair(drainDone(d), devices),
      strongFair(handoffEnd(d), devices),
      strongFair(shellEnd(d), devices),
      weakFair(actEnd(d), devices),
      weakFair(readEnd(d), devices),
      strongFair(seenEnd(d), devices),
      weakFair(takeUnsure(d), devices),
      weakFair(plug(d), devices),
      weakFair(holdEnds(d), devices),
      HOLDERS.forall(h => strongFair(opAbandonOn(h, d), devices)),
    }),
  }

  temporal returnsToIdle = progress implies DEVICES.forall(d =>
    always(devices.get(d).turn != Idle implies eventually(devices.get(d).turn == Idle))
  )

  temporal everyHoldEnds = progress implies DEVICES.forall(d =>
    always(devices.get(d).hold != NoHold implies eventually(devices.get(d).hold == NoHold))
  )

  val reachedHoldBetweenOps: bool = DEVICES.exists(d =>
    devices.get(d).turn == Idle and devices.get(d).hold != NoHold
  )
  val reachedOpAfterItsHold: bool = DEVICES.exists(d =>
    opRuns(devices.get(d)) and devices.get(d).hold == NoHold
  )
  val reachedAskDuringARun: bool = DEVICES.exists(d =>
    devices.get(d).turn == Reconciling and devices.get(d).asking != Set()
  )
  val reachedReturning: bool = DEVICES.exists(d => devices.get(d).turn == Returning)
  val reachedDrainToHandoff: bool = DEVICES.exists(d => match devices.get(d).turn {
    | Draining(x) => x.then == ToHandoff and devices.get(d).awaited != Set()
    | _ => false
  })
  val reachedOperatorWrite: bool = DEVICES.exists(d => devices.get(d).operatorAttached)
  val reachedAdapterWrite: bool = DEVICES.exists(d => devices.get(d).onPhone > 0)
  val reachedReturnRun: bool = DEVICES.exists(d =>
    devices.get(d).turn == Returning and devices.get(d).reconcileOp
  )
  val reachedAbandonedOp: bool = DEVICES.exists(d =>
    devices.get(d).onPhone > 0 and devices.get(d).awaited == Set()
  )
  val reachedRestore: bool = DEVICES.exists(d => devices.get(d).restoreOp)
  val reachedOperatorWriteInLease: bool = DEVICES.exists(d =>
    OPERATORS.exists(o => devices.get(d).turn == Leased(o) and devices.get(d).awaited.contains(o))
  )
  val reachedShell: bool = DEVICES.exists(d => devices.get(d).shellOp)
  val reachedAct: bool = DEVICES.exists(d => devices.get(d).actOp)
  val reachedRead: bool = DEVICES.exists(d =>
    devices.get(d).turn == Idle and devices.get(d).readCurrent
  )
  val reachedPopupInLease: bool = DEVICES.exists(d =>
    devices.get(d).popupTap and devices.get(d).awaited != Set()
  )
  val reachedPopupBeforeSeen: bool = DEVICES.exists(d =>
    devices.get(d).popupTap and devices.get(d).seenOp
  )
  val reachedUnplugDuringRead: bool = DEVICES.exists(d =>
    devices.get(d).turn == Reading and not(devices.get(d).connected)
  )
  val reachedWarm: bool = DEVICES.exists(d => devices.get(d).warm)
  val reachedSeenWrite: bool = DEVICES.exists(d => devices.get(d).seenOp)
  val reachedTakeOfARunningOp: bool = DEVICES.exists(d =>
    devices.get(d).turn == Taking and devices.get(d).onPhone > 0
  )
  val reachedWriteOfATaker: bool = DEVICES.exists(d =>
    taken(devices.get(d)) and devices.get(d).knownStopped and devices.get(d).seenOp
  )
  val reachedTakeThatCannotKnow: bool = DEVICES.exists(d =>
    taken(devices.get(d)) and devices.get(d).turn == Idle and not(devices.get(d).knownStopped)
  )
  val reachedUnpluggedHandoff: bool = DEVICES.exists(d =>
    devices.get(d).turn == Handoff and not(devices.get(d).connected)
  )
}

module write_turn_2x2 {
  import owner.* from "./owner"
  import write_turn(
    DEVICES = Set("d1", "d2"),
    ADAPTER_DEVICE = Map("a1" -> "d1", "a2" -> "d1"),
    OPERATORS = Set("o1"),
    TAKERS = Set("a1", "a2"),
    TURN_OPS = TAKES_THE_TURN,
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = true,
    CONFIRM_STOP = true,
    STOP_AFTER_POPUP = true,
    COUNT_UNPLUG = true,
    VERSION_BEFORE_READ = true,
    TAKE_WAITS_FOR_STOP = true,
    NOBODY_PASSES_A_TAKE = true,
  ).*
}

module write_turn_1x2 {
  import owner.* from "./owner"
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1", "a2" -> "d1"),
    OPERATORS = Set("o1"),
    TAKERS = Set("a1", "a2"),
    TURN_OPS = TAKES_THE_TURN,
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = true,
    CONFIRM_STOP = true,
    STOP_AFTER_POPUP = true,
    COUNT_UNPLUG = true,
    VERSION_BEFORE_READ = true,
    TAKE_WAITS_FOR_STOP = true,
    NOBODY_PASSES_A_TAKE = true,
  ).*
}
