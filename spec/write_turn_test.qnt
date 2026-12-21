module no_wait {
  import owner.* from "./owner"
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    OPERATORS = Set("o1"),
    TURN_OPS = TAKES_THE_TURN,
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
  import owner.* from "./owner"
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    OPERATORS = Set("o1"),
    TURN_OPS = TAKES_THE_TURN,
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
  import owner.* from "./owner"
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    OPERATORS = Set("o1"),
    TURN_OPS = TAKES_THE_TURN,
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

  run abandonedOpMeetsShellTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opAbandon("a1"))
      .then(leaseClose("d1"))
      .then(restoreFail("d1"))
      .then(drainDone("d1"))
      .then(shellStart("d1"))
      .expect(not(oneWriter))

  run abandonedOpMeetsRestoreTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opAbandon("a1"))
      .then(leaseClose("d1"))
      .then(restoreStart("d1"))
      .expect(not(oneWriter))

  run abandonedOpMeetsSeenWriteTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opAbandon("a1"))
      .then(leaseCloseWithoutRestore("d1"))
      .then(drainDone("d1"))
      .then(agentRead("d1"))
      .then(seenStart("d1"))
      .expect(not(seenOnItsVersion))

  run unknownSeenReusedMeetsNextSeenTest =
    init
      .then(agentRead("d1"))
      .then(seenStart("d1"))
      .then(seenUnknown("d1"))
      .then(agentRead("d1"))
      .then(seenStart("d1"))
      .expect(not(oneWriter))

  run unknownSeenReusedIsNoIdleServerTest =
    init
      .then(agentRead("d1"))
      .then(seenStart("d1"))
      .then(seenUnknown("d1"))
      .expect(not(warmOnlyWhenIdle))

  run restartLeavesOpOnPhoneTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(restart)
      .then(reconcileStart("d1"))
      .expect(not(oneWriter))
}

module chosen {
  import owner.* from "./owner"
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    OPERATORS = Set("o1"),
    TURN_OPS = TAKES_THE_TURN,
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

  run shellEndsInIdleTest =
    init
      .then(shellStart("d1"))
      .then(shellEnd("d1"))
      .expect(devices.get("d1").turn == Idle)

  run operatorWritesInItsLeaseTest =
    init
      .then(leaseOpenOn("o1", "d1"))
      .then(opStartOn("o1", "d1"))
      .expect(oneWriter and writersHoldTurn)

  run shellWaitsForLeaseTest =
    init
      .then(leaseOpen("a1"))
      .then(shellStart("d1"))
      .fail()

  run shellWaitsForRunTest =
    init
      .then(reconcileStart("d1"))
      .then(shellStart("d1"))
      .fail()

  run leaseWaitsForShellTest =
    init
      .then(shellStart("d1"))
      .then(leaseOpenOn("o1", "d1"))
      .fail()

  run shellWaitsForStopTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opAbandon("a1"))
      .then(leaseClose("d1"))
      .then(restoreFail("d1"))
      .then(drainDone("d1"))
      .then(shellStart("d1"))
      .fail()

  run shellAfterStopTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opAbandon("a1"))
      .then(leaseClose("d1"))
      .then(restoreFail("d1"))
      .then(drainDone("d1"))
      .then(stopServer("d1"))
      .then(shellStart("d1"))
      .expect(oneWriter)

  run requestedRunWaitsForLeaseTest =
    init
      .then(leaseOpen("a1"))
      .then(requestedRun("d1"))
      .fail()

  run operatorLeaseWaitsForAdapterTest =
    init
      .then(leaseOpen("a1"))
      .then(leaseOpenOn("o1", "d1"))
      .fail()

  run adapterLeaseWaitsForOperatorTest =
    init
      .then(leaseOpenOn("o1", "d1"))
      .then(opStartOn("o1", "d1"))
      .then(leaseOpen("a1"))
      .fail()

  run seenRunsOnItsReadTest =
    init
      .then(agentRead("d1"))
      .then(seenStart("d1"))
      .expect(oneWriter and writersHoldTurn and seenOnItsVersion)

  run seenAfterLeaseOpIsRefusedTest =
    init
      .then(agentRead("d1"))
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opEnd("a1"))
      .then(leaseCloseWithoutRestore("d1"))
      .then(drainDone("d1"))
      .then(seenStart("d1"))
      .fail()

  run seenAfterLeaseWithoutWriteRunsTest =
    init
      .then(agentRead("d1"))
      .then(leaseOpen("a1"))
      .then(leaseCloseWithoutRestore("d1"))
      .then(drainDone("d1"))
      .then(seenStart("d1"))
      .expect(seenOnItsVersion)

  run seenAfterRestoreIsRefusedTest =
    init
      .then(agentRead("d1"))
      .then(leaseOpen("a1"))
      .then(leaseClose("d1"))
      .then(restoreStart("d1"))
      .then(restoreEnd("d1"))
      .then(drainDone("d1"))
      .then(seenStart("d1"))
      .fail()

  run seenWaitsForLeaseTest =
    init
      .then(agentRead("d1"))
      .then(leaseOpen("a1"))
      .then(seenStart("d1"))
      .fail()

  run leaseWaitsForSeenTest =
    init
      .then(agentRead("d1"))
      .then(seenStart("d1"))
      .then(leaseOpen("a1"))
      .fail()

  run ownSeenWriteNeedsAReadTest =
    init
      .then(agentRead("d1"))
      .then(seenStart("d1"))
      .then(seenEnd("d1"))
      .then(seenStart("d1"))
      .fail()

  run readWaitsForStopTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opAbandon("a1"))
      .then(leaseCloseWithoutRestore("d1"))
      .then(drainDone("d1"))
      .then(agentRead("d1"))
      .fail()

  run restartMakesTheReadOldTest =
    init
      .then(agentRead("d1"))
      .then(restart)
      .then(seenStart("d1"))
      .fail()

  run warmServerWaitsWhileIdleTest =
    init
      .then(agentReadWarm("d1"))
      .expect(devices.get("d1").warm and warmOnlyWhenIdle)

  run seenUsesTheWarmServerTest =
    init
      .then(agentReadWarm("d1"))
      .then(seenStart("d1"))
      .then(seenEndWarm("d1"))
      .expect(devices.get("d1").warm and oneWriter and seenOnItsVersion)

  run unknownSeenStopsTheServerTest =
    init
      .then(agentReadWarm("d1"))
      .then(seenStart("d1"))
      .then(seenUnknown("d1"))
      .expect(not(devices.get("d1").warm) and oneWriter and writersHoldTurn)

  run coolDownWaitsForSeenTest =
    init
      .then(agentReadWarm("d1"))
      .then(seenStart("d1"))
      .then(coolDown("d1"))
      .fail()

  run coolDownStopsTheIdleServerTest =
    init
      .then(agentReadWarm("d1"))
      .then(coolDown("d1"))
      .expect(not(devices.get("d1").warm))

  run leaseOpWaitsForStopOfWarmServerTest =
    init
      .then(agentReadWarm("d1"))
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .fail()

  run leaseOpAfterStopOfWarmServerTest =
    init
      .then(agentReadWarm("d1"))
      .then(leaseOpen("a1"))
      .then(stopServer("d1"))
      .then(opStart("a1"))
      .expect(oneWriter and writersHoldTurn and warmOnlyWhenIdle)

  run unplugEndsTheWarmServerTest =
    init
      .then(agentReadWarm("d1"))
      .then(unplug("d1"))
      .then(plug("d1"))
      .then(seenStart("d1"))
      .fail()

  run operatorLeaseRestoresLikeAnAdaptersTest =
    init
      .then(leaseOpenOn("o1", "d1"))
      .then(opStartOn("o1", "d1"))
      .then(leaseClose("d1"))
      .then(drainDone("d1"))
      .fail()
}

module as_today {
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    OPERATORS = Set("o1"),
    TURN_OPS = Set("device.reconcile", "lease.open"),
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = true,
    CONFIRM_STOP = true,
  ).* from "./write_turn"

  run shellBesideLeaseOpTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(shellStart("d1"))
      .expect(not(oneWriter))

  run shellBesideOperatorLeaseOpTest =
    init
      .then(leaseOpenOn("o1", "d1"))
      .then(opStartOn("o1", "d1"))
      .then(shellStart("d1"))
      .expect(not(oneWriter))

  run shellBesideRunTest =
    init
      .then(reconcileStart("d1"))
      .then(shellStart("d1"))
      .expect(not(oneWriter))

  run shellBetweenReadAndSeenTest =
    init
      .then(agentRead("d1"))
      .then(shellStart("d1"))
      .then(seenStart("d1"))
      .expect(not(seenOnItsVersion))

  run shellBesideRestoreTest =
    init
      .then(leaseOpen("a1"))
      .then(leaseClose("d1"))
      .then(restoreStart("d1"))
      .then(shellStart("d1"))
      .expect(not(oneWriter))
}
