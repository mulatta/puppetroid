module no_wait {
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    WAIT_FOR_OPS = false,
    PERSIST_RETURNING = true,
    CONFIRM_STOP = true,
  ).* from "./write_turn"

  run closedLeaseKeepsWritingTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(leaseClose("d1"))
      .then(reconcileStart("d1"))
      .expect(not(oneWriter))

  run takeKeepsAdapterWritingTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(handoffTake("d1"))
      .then(operatorAttach("d1"))
      .expect(not(oneWriter))
}

module no_persist {
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = false,
    CONFIRM_STOP = true,
  ).* from "./write_turn"

  run restartSkipsReturnRunTest =
    init
      .then(handoffTake("d1"))
      .then(handoffEnd("d1"))
      .then(restart)
      .then(leaseOpen("a1"))
      .expect(not(noLeaseBeforeReturnRun))
}

module no_confirm {
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = true,
    CONFIRM_STOP = false,
  ).* from "./write_turn"

  run abandonedOpKeepsWritingTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opAbandon("a1"))
      .then(handoffTake("d1"))
      .then(drainDone("d1"))
      .then(operatorAttach("d1"))
      .expect(not(oneWriter))

  run abandonedOpMeetsNextOpTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opAbandon("a1"))
      .then(opStart("a1"))
      .expect(not(oneWriter))

  run abandonedOpMeetsRestoreTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opAbandon("a1"))
      .then(leaseClose("d1"))
      .then(restoreStart("d1"))
      .expect(not(oneWriter))

  run restartLeavesOpOnPhoneTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(restart)
      .then(reconcileStart("d1"))
      .expect(not(oneWriter))
}

module chosen {
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = true,
    CONFIRM_STOP = true,
  ).* from "./write_turn"

  run takeWaitsForOpTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(handoffTake("d1"))
      .then(operatorAttach("d1"))
      .fail()

  run restartKeepsReturningTest =
    init
      .then(handoffTake("d1"))
      .then(handoffEnd("d1"))
      .then(restart)
      .then(leaseOpen("a1"))
      .fail()

  run abandonedOpBlocksOperatorTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opAbandon("a1"))
      .then(handoffTake("d1"))
      .then(drainDone("d1"))
      .then(operatorAttach("d1"))
      .fail()

  run restartWaitsForStopTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(restart)
      .then(reconcileStart("d1"))
      .fail()

  run stopLetsOthersWriteTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(restart)
      .then(stopServer("d1"))
      .then(reconcileStart("d1"))
      .expect(oneWriter)

  run takeWaitsForRestoreTest =
    init
      .then(leaseOpen("a1"))
      .then(leaseClose("d1"))
      .then(restoreStart("d1"))
      .then(handoffTake("d1"))
      .then(drainDone("d1"))
      .fail()

  run unpluggedDrainWaitsForRestoreTest =
    init
      .then(leaseOpen("a1"))
      .then(unplug("d1"))
      .then(leaseClose("d1"))
      .then(drainDone("d1"))
      .fail()

  run unplugDuringRestoreRestoresAgainTest =
    init
      .then(leaseOpen("a1"))
      .then(leaseClose("d1"))
      .then(restoreStart("d1"))
      .then(unplug("d1"))
      .then(restoreEnd("d1"))
      .then(drainDone("d1"))
      .fail()

  run restoreWaitsForOpTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(leaseClose("d1"))
      .then(restoreFail("d1"))
      .fail()

  run unpluggedRestoreCannotFailTest =
    init
      .then(leaseOpen("a1"))
      .then(unplug("d1"))
      .then(leaseClose("d1"))
      .then(restoreFail("d1"))
      .fail()

  run replugWaitsForStopTest =
    init
      .then(leaseOpen("a1"))
      .then(unplug("d1"))
      .then(leaseClose("d1"))
      .then(plug("d1"))
      .then(restoreStart("d1"))
      .fail()

  run replugRestoresBeforeIdleTest =
    init
      .then(leaseOpen("a1"))
      .then(unplug("d1"))
      .then(leaseClose("d1"))
      .then(plug("d1"))
      .then(stopServer("d1"))
      .then(restoreStart("d1"))
      .then(restoreEnd("d1"))
      .then(drainDone("d1"))
      .expect(devices.get("d1").turn == Idle)

  run replugDuringRestoreRestoresAgainTest =
    init
      .then(leaseOpen("a1"))
      .then(leaseClose("d1"))
      .then(restoreStart("d1"))
      .then(unplug("d1"))
      .then(plug("d1"))
      .then(restoreEnd("d1"))
      .then(drainDone("d1"))
      .fail()

  run replugDuringRestoreReachesIdleTest =
    init
      .then(leaseOpen("a1"))
      .then(leaseClose("d1"))
      .then(restoreStart("d1"))
      .then(unplug("d1"))
      .then(plug("d1"))
      .then(restoreEnd("d1"))
      .then(stopServer("d1"))
      .then(restoreStart("d1"))
      .then(restoreEnd("d1"))
      .then(drainDone("d1"))
      .expect(devices.get("d1").turn == Idle)

  run stopWaitsForRestoreTest =
    init
      .then(leaseOpen("a1"))
      .then(leaseClose("d1"))
      .then(restoreStart("d1"))
      .then(unplug("d1"))
      .then(plug("d1"))
      .then(stopServer("d1"))
      .fail()

  run stopWaitsForReconcileTest =
    init
      .then(reconcileStart("d1"))
      .then(unplug("d1"))
      .then(plug("d1"))
      .then(stopServer("d1"))
      .fail()

  run stopWaitsForOpTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(unplug("d1"))
      .then(plug("d1"))
      .then(stopServer("d1"))
      .fail()
}
