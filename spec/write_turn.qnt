module write_turn {
  type Device = str
  type Adapter = str
  type Holder = str

  const DEVICES: Set[Device]
  const ADAPTER_DEVICE: Adapter -> Device
  const OPERATORS: Set[Holder]
  const TURN_OPS: Set[str]
  const WAIT_FOR_OPS: bool
  const PERSIST_RETURNING: bool
  const CONFIRM_STOP: bool

  pure val ADAPTERS: Set[Adapter] = ADAPTER_DEVICE.keys()
  pure val HOLDERS: Set[Holder] = ADAPTERS.union(OPERATORS)

  type AfterLease = ToIdle | ToHandoff

  type Turn =
    | Idle
    | Reconciling
    | Leased(Holder)
    | Draining({ adapter: Holder, then: AfterLease })
    | Shell
    | Seen
    | Handoff
    | Returning

  type DeviceState = {
    turn: Turn,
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

  pure def writerCount(s: DeviceState): int =
    s.onPhone
      + (if (s.restoreOp) 1 else 0)
      + (if (s.reconcileOp) 1 else 0)
      + (if (s.operatorAttached) 1 else 0)
      + (if (s.shellOp) 1 else 0)
      + (if (s.seenOp) 1 else 0)
      + s.outside

  pure def canWrite(s: DeviceState): bool = s.connected and not(s.unconfirmed)

  pure def counted(s: DeviceState): DeviceState =
    { ...s, readCurrent: false, wroteSinceRead: true }

  pure def uncounted(s: DeviceState): DeviceState = { ...s, wroteSinceRead: true }

  pure def canRead(s: DeviceState): bool = s.turn == Idle and s.canWrite()
  pure def applyRead(s: DeviceState, keep: bool): DeviceState =
    { ...s, readCurrent: true, wroteSinceRead: writerCount(s) > 0, warm: keep }

  pure def canSeenStart(s: DeviceState): bool =
    s.turn == Idle and s.canWrite() and s.readCurrent
  pure def applySeenStart(s: DeviceState): DeviceState =
    counted({ ...s, turn: Seen, seenOp: true, seenOverWrite: s.seenOverWrite or s.wroteSinceRead, warm: false })

  pure def canSeenEnd(s: DeviceState): bool = s.seenOp
  pure def applySeenEnd(s: DeviceState, keep: bool): DeviceState =
    { ...s, turn: if (s.turn == Seen) Idle else s.turn, seenOp: false, warm: keep and s.canWrite() }

  pure def applySeenUnknown(s: DeviceState, confirm: bool): DeviceState =
    if (confirm) applySeenEnd(s, false)
    else { ...s, turn: Idle, seenOp: false, warm: true, onPhone: s.onPhone + 1 }

  pure def canCoolDown(s: DeviceState): bool = s.turn == Idle and s.warm
  pure def applyCoolDown(s: DeviceState): DeviceState = { ...s, warm: false }

  pure def stopWarm(s: DeviceState): DeviceState =
    { ...s, warm: false, unconfirmed: s.unconfirmed or s.warm }

  pure def leaving(s: DeviceState, a: Holder, after: AfterLease, wait: bool): DeviceState =
    if (wait) {
      { ...s, turn: Draining({ adapter: a, then: after }), owesRestore: after == ToIdle }
    }
    else { ...s, turn: if (after == ToIdle) Idle else Handoff }

  pure def canReconcileStart(s: DeviceState): bool = s.turn == Idle and s.canWrite()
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

  pure def canLeaseOpen(s: DeviceState): bool = s.turn == Idle
  pure def applyLeaseOpen(s: DeviceState, a: Holder): DeviceState =
    { ...stopWarm(s), turn: Leased(a) }

  pure def canOpStart(s: DeviceState, a: Holder): bool =
    s.turn == Leased(a) and s.canWrite() and not(s.awaited.contains(a))
  pure def applyOpStart(s: DeviceState, a: Holder): DeviceState =
    counted({ ...s, awaited: s.awaited.union(Set(a)), onPhone: s.onPhone + 1 })

  pure def canOpEnd(s: DeviceState, a: Holder): bool =
    s.awaited.contains(a) and s.connected
  pure def applyOpEnd(s: DeviceState, a: Holder): DeviceState =
    { ...s, awaited: s.awaited.exclude(Set(a)), onPhone: if (s.onPhone > 0) s.onPhone - 1 else 0 }

  pure def canOpAbandon(s: DeviceState, a: Holder): bool = s.awaited.contains(a)
  pure def applyOpAbandon(s: DeviceState, a: Holder, confirm: bool): DeviceState =
    { ...s, awaited: s.awaited.exclude(Set(a)), unconfirmed: confirm }

  pure def canShellStart(s: DeviceState): bool = s.turn == Idle and s.canWrite()
  pure def applyShellStart(s: DeviceState): DeviceState =
    counted({ ...s, turn: Shell, shellOp: true, warm: false })

  pure def canShellEnd(s: DeviceState): bool = s.shellOp
  pure def applyShellEnd(s: DeviceState): DeviceState =
    { ...s, turn: if (s.turn == Shell) Idle else s.turn, shellOp: false }

  pure def canStopServer(s: DeviceState): bool =
    s.unconfirmed and s.connected and s.awaited == Set() and not(s.restoreOp) and not(s.reconcileOp)
      and not(s.shellOp) and not(s.seenOp)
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
    | Idle => { ...stopWarm(s), turn: Handoff }
    | Leased(a) => leaving(s, a, ToHandoff, wait)
    | Draining(x) => { ...s, turn: Draining({ ...x, then: ToHandoff }), owesRestore: false }
    | _ => s
  }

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

  pure def applyUnplug(s: DeviceState, confirm: bool): DeviceState =
    { ...s, connected: false, unconfirmed: confirm, warm: false }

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
      awaited: Set(),
      unconfirmed: confirm,
      restoreOp: false,
      owesRestore: false,
      reconcileOp: false,
      operatorAttached: false,
      shellOp: false,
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
    canLeaseOpen(devices.get(d)),
    update(d, applyLeaseOpen(devices.get(d), h)),
  }

  action opStartOn(h: Holder, d: Device): bool = all {
    canOpStart(devices.get(d), h),
    update(d, applyOpStart(devices.get(d), h)),
  }

  action opEndOn(h: Holder, d: Device): bool = all {
    canOpEnd(devices.get(d), h),
    update(d, applyOpEnd(devices.get(d), h)),
  }

  action opAbandonOn(h: Holder, d: Device): bool = all {
    canOpAbandon(devices.get(d), h),
    update(d, applyOpAbandon(devices.get(d), h, CONFIRM_STOP)),
  }

  action leaseOpen(a: Adapter): bool = leaseOpenOn(a, ADAPTER_DEVICE.get(a))
  action opStart(a: Adapter): bool = opStartOn(a, ADAPTER_DEVICE.get(a))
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

  action outsideStart(d: Device): bool = all {
    devices.get(d).connected,
    update(d, uncounted({ ...devices.get(d), outside: devices.get(d).outside + 1 })),
  }

  action outsideEnd(d: Device): bool = all {
    devices.get(d).outside > 0,
    update(d, { ...devices.get(d), outside: devices.get(d).outside - 1 }),
  }

  action readKeeping(d: Device, keep: bool): bool = all {
    canRead(devices.get(d)),
    update(d, applyRead(devices.get(d), keep)),
  }

  action agentRead(d: Device): bool = readKeeping(d, false)
  action agentReadWarm(d: Device): bool = readKeeping(d, true)

  action seenStart(d: Device): bool = all {
    canSeenStart(devices.get(d)),
    update(d, applySeenStart(devices.get(d))),
  }

  action seenEndKeeping(d: Device, keep: bool): bool = all {
    canSeenEnd(devices.get(d)),
    update(d, applySeenEnd(devices.get(d), keep)),
  }

  action seenEnd(d: Device): bool = seenEndKeeping(d, false)
  action seenEndWarm(d: Device): bool = seenEndKeeping(d, true)

  action seenUnknown(d: Device): bool = all {
    canSeenEnd(devices.get(d)),
    update(d, applySeenUnknown(devices.get(d), CONFIRM_STOP)),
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
    update(d, applyUnplug(devices.get(d), CONFIRM_STOP)),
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
    nondet keep = Set(true, false).oneOf()
    any {
      reconcileStart(d),
      requestedRun(d),
      returnRun(d),
      reconcileEnd(d),
      leaseOpenOn(h, d),
      opStartOn(h, d),
      opEndOn(h, d),
      opAbandonOn(h, d),
      shellStart(d),
      shellEnd(d),
      readKeeping(d, keep),
      seenStart(d),
      seenEndKeeping(d, keep),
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
      s.seenOp implies s.turn == Seen,
      s.outside == 0,
    }
  })

  val warmOnlyWhenIdle: bool = DEVICES.forall(d => {
    val s = devices.get(d)
    s.warm implies (s.turn == Idle and s.canWrite() and writerCount(s) == 0)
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
      strongFair(seenEnd(d), devices),
      weakFair(plug(d), devices),
      HOLDERS.forall(h => strongFair(opAbandonOn(h, d), devices)),
    }),
  }

  temporal returnsToIdle = progress implies DEVICES.forall(d =>
    always(devices.get(d).turn != Idle implies eventually(devices.get(d).turn == Idle))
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
  val reachedWarm: bool = DEVICES.exists(d => devices.get(d).warm)
  val reachedSeenWrite: bool = DEVICES.exists(d => devices.get(d).seenOp)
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
    TURN_OPS = TAKES_THE_TURN,
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = true,
    CONFIRM_STOP = true,
  ).*
}

module write_turn_1x2 {
  import owner.* from "./owner"
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1", "a2" -> "d1"),
    OPERATORS = Set("o1"),
    TURN_OPS = TAKES_THE_TURN,
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = true,
    CONFIRM_STOP = true,
  ).*
}
