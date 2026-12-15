module write_turn {
  type Device = str
  type Adapter = str

  const DEVICES: Set[Device]
  const ADAPTER_DEVICE: Adapter -> Device
  const WAIT_FOR_OPS: bool
  const PERSIST_RETURNING: bool

  pure val ADAPTERS: Set[Adapter] = ADAPTER_DEVICE.keys()

  type AfterLease = ToIdle | ToHandoff

  type Turn =
    | Idle
    | Reconciling
    | Leased(Adapter)
    | Draining({ adapter: Adapter, then: AfterLease })
    | Handoff
    | Returning

  type DeviceState = {
    turn: Turn,
    connected: bool,
    adapterOps: Set[Adapter],
    reconcileOp: bool,
    operatorAttached: bool,
    owesReconcile: bool,
  }

  var devices: Device -> DeviceState

  pure val START: DeviceState = {
    turn: Idle,
    connected: true,
    adapterOps: Set(),
    reconcileOp: false,
    operatorAttached: false,
    owesReconcile: false,
  }

  pure def holder(t: Turn): Set[Adapter] = match t {
    | Leased(a) => Set(a)
    | Draining(x) => Set(x.adapter)
    | _ => Set()
  }

  pure def writerCount(s: DeviceState): int =
    s.adapterOps.size()
      + (if (s.reconcileOp) 1 else 0)
      + (if (s.operatorAttached) 1 else 0)

  pure def leaving(s: DeviceState, a: Adapter, after: AfterLease, wait: bool): DeviceState =
    if (wait) { ...s, turn: Draining({ adapter: a, then: after }) }
    else { ...s, turn: if (after == ToIdle) Idle else Handoff }

  pure def canReconcileStart(s: DeviceState): bool = s.turn == Idle and s.connected
  pure def applyReconcileStart(s: DeviceState): DeviceState =
    { ...s, turn: Reconciling, reconcileOp: true }

  pure def canReturnRun(s: DeviceState): bool =
    s.turn == Returning and s.connected and not(s.reconcileOp)
  pure def applyReturnRun(s: DeviceState): DeviceState = { ...s, reconcileOp: true }

  pure def canReconcileEnd(s: DeviceState): bool = s.reconcileOp
  pure def applyReconcileEnd(s: DeviceState): DeviceState =
    if (s.turn == Returning) { ...s, turn: Idle, reconcileOp: false, owesReconcile: false }
    else if (s.turn == Reconciling) { ...s, turn: Idle, reconcileOp: false }
    else { ...s, reconcileOp: false }

  pure def canLeaseOpen(s: DeviceState): bool = s.turn == Idle
  pure def applyLeaseOpen(s: DeviceState, a: Adapter): DeviceState = { ...s, turn: Leased(a) }

  pure def canOpStart(s: DeviceState, a: Adapter): bool =
    s.turn == Leased(a) and s.connected and not(s.adapterOps.contains(a))
  pure def applyOpStart(s: DeviceState, a: Adapter): DeviceState =
    { ...s, adapterOps: s.adapterOps.union(Set(a)) }

  pure def canOpEnd(s: DeviceState, a: Adapter): bool = s.adapterOps.contains(a)
  pure def applyOpEnd(s: DeviceState, a: Adapter): DeviceState =
    { ...s, adapterOps: s.adapterOps.exclude(Set(a)) }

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
    | Idle => { ...s, turn: Handoff }
    | Leased(a) => leaving(s, a, ToHandoff, wait)
    | Draining(x) => { ...s, turn: Draining({ ...x, then: ToHandoff }) }
    | _ => s
  }

  pure def canDrainDone(s: DeviceState): bool = match s.turn {
    | Draining(_) => s.adapterOps == Set()
    | _ => false
  }
  pure def applyDrainDone(s: DeviceState): DeviceState = match s.turn {
    | Draining(x) => { ...s, turn: if (x.then == ToIdle) Idle else Handoff }
    | _ => s
  }

  pure def canAttach(s: DeviceState): bool =
    s.turn == Handoff and s.connected and not(s.operatorAttached)
  pure def applyAttach(s: DeviceState): DeviceState = { ...s, operatorAttached: true }

  pure def canDetach(s: DeviceState): bool = s.operatorAttached
  pure def applyDetach(s: DeviceState): DeviceState = { ...s, operatorAttached: false }

  pure def canHandoffEnd(s: DeviceState): bool = s.turn == Handoff
  pure def applyHandoffEnd(s: DeviceState): DeviceState =
    { ...s, turn: Returning, operatorAttached: false, owesReconcile: true }

  pure def applyRestart(s: DeviceState, persistReturning: bool): DeviceState = {
    val turn = match s.turn {
      | Handoff => Handoff
      | Draining(x) => if (x.then == ToHandoff) Handoff else Idle
      | Returning => if (persistReturning) Returning else Idle
      | _ => Idle
    }
    { ...s, turn: turn, adapterOps: Set(), reconcileOp: false, operatorAttached: false }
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

  action leaseOpen(a: Adapter): bool = {
    val d = ADAPTER_DEVICE.get(a)
    all {
      canLeaseOpen(devices.get(d)),
      update(d, applyLeaseOpen(devices.get(d), a)),
    }
  }

  action opStart(a: Adapter): bool = {
    val d = ADAPTER_DEVICE.get(a)
    all {
      canOpStart(devices.get(d), a),
      update(d, applyOpStart(devices.get(d), a)),
    }
  }

  action opEnd(a: Adapter): bool = {
    val d = ADAPTER_DEVICE.get(a)
    all {
      canOpEnd(devices.get(d), a),
      update(d, applyOpEnd(devices.get(d), a)),
    }
  }

  action leaseClose(d: Device): bool = all {
    canLeaseClose(devices.get(d)),
    update(d, applyLeaseClose(devices.get(d), WAIT_FOR_OPS)),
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
    update(d, { ...devices.get(d), connected: false }),
  }

  action plug(d: Device): bool = all {
    not(devices.get(d).connected),
    update(d, { ...devices.get(d), connected: true }),
  }

  action restart: bool =
    devices' = devices.keys().mapBy(d => applyRestart(devices.get(d), PERSIST_RETURNING))

  action step: bool = {
    nondet d = DEVICES.oneOf()
    nondet a = ADAPTERS.oneOf()
    any {
      reconcileStart(d),
      returnRun(d),
      reconcileEnd(d),
      leaseOpen(a),
      opStart(a),
      opEnd(a),
      leaseClose(d),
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
      s.adapterOps.subseteq(s.turn.holder()),
      s.reconcileOp implies (s.turn == Reconciling or s.turn == Returning),
      s.operatorAttached implies s.turn == Handoff,
    }
  })

  val noLeaseBeforeReturnRun: bool = DEVICES.forall(d => {
    val s = devices.get(d)
    s.owesReconcile implies s.turn.holder() == Set()
  })

  temporal progress = and {
    DEVICES.forall(d => and {
      strongFair(reconcileEnd(d), devices),
      strongFair(returnRun(d), devices),
      strongFair(leaseClose(d), devices),
      strongFair(drainDone(d), devices),
      strongFair(handoffEnd(d), devices),
      weakFair(plug(d), devices),
    }),
    ADAPTERS.forall(a => strongFair(opEnd(a), devices)),
  }

  temporal returnsToIdle = progress implies DEVICES.forall(d =>
    always(devices.get(d).turn != Idle implies eventually(devices.get(d).turn == Idle))
  )

  val reachedReturning: bool = DEVICES.exists(d => devices.get(d).turn == Returning)
  val reachedDrainToHandoff: bool = DEVICES.exists(d => match devices.get(d).turn {
    | Draining(x) => x.then == ToHandoff and devices.get(d).adapterOps != Set()
    | _ => false
  })
  val reachedOperatorWrite: bool = DEVICES.exists(d => devices.get(d).operatorAttached)
  val reachedAdapterWrite: bool = DEVICES.exists(d => devices.get(d).adapterOps != Set())
  val reachedReturnRun: bool = DEVICES.exists(d =>
    devices.get(d).turn == Returning and devices.get(d).reconcileOp
  )
  val reachedUnpluggedHandoff: bool = DEVICES.exists(d =>
    devices.get(d).turn == Handoff and not(devices.get(d).connected)
  )
}

module write_turn_2x2 {
  import write_turn(
    DEVICES = Set("d1", "d2"),
    ADAPTER_DEVICE = Map("a1" -> "d1", "a2" -> "d1"),
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = true,
  ).*
}
