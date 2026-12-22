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
    STOP_AFTER_POPUP = true,
    COUNT_UNPLUG = true,
    VERSION_BEFORE_READ = true,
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
    STOP_AFTER_POPUP = true,
    COUNT_UNPLUG = true,
    VERSION_BEFORE_READ = true,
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
    STOP_AFTER_POPUP = true,
    COUNT_UNPLUG = true,
    VERSION_BEFORE_READ = true,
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
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(seenStart("d1"))
      .expect(not(seenOnItsVersion))

  run unknownSeenReusedMeetsNextSeenTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(seenStart("d1"))
      .then(seenUnknown("d1"))
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(seenStart("d1"))
      .expect(not(oneWriter))

  run unknownSeenReusedIsNoIdleServerTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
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

module no_popup_stop {
  import owner.* from "./owner"
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    OPERATORS = Set("o1"),
    TURN_OPS = TAKES_THE_TURN,
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = true,
    CONFIRM_STOP = true,
    STOP_AFTER_POPUP = false,
    COUNT_UNPLUG = true,
    VERSION_BEFORE_READ = true,
  ).* from "./write_turn"

  run popupTapMeetsItsWriteTest =
    init
      .then(leaseOpen("a1"))
      .then(opPopup("a1"))
      .then(opAbandon("a1"))
      .expect(not(oneWriter))

  run popupTapLeavesAWarmServerTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(seenPopup("d1"))
      .then(seenUnknown("d1"))
      .expect(not(warmOnlyWhenIdle))

  run popupTapMeetsNextSeenTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(seenPopup("d1"))
      .then(seenUnknown("d1"))
      .then(seenStart("d1"))
      .expect(not(oneWriter) and not(seenOnItsVersion))
}

module no_unplug_count {
  import owner.* from "./owner"
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    OPERATORS = Set("o1"),
    TURN_OPS = TAKES_THE_TURN,
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = true,
    CONFIRM_STOP = true,
    STOP_AFTER_POPUP = true,
    COUNT_UNPLUG = false,
    VERSION_BEFORE_READ = true,
  ).* from "./write_turn"

  run seenAcrossAnUnplugTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(leaseOpen("a1"))
      .then(unplug("d1"))
      .then(leaseCloseWithoutRestore("d1"))
      .then(drainDone("d1"))
      .then(plug("d1"))
      .then(stopServer("d1"))
      .then(seenStart("d1"))
      .expect(not(seenOnItsVersion))
}

module late_version {
  import owner.* from "./owner"
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    OPERATORS = Set("o1"),
    TURN_OPS = TAKES_THE_TURN,
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = true,
    CONFIRM_STOP = true,
    STOP_AFTER_POPUP = true,
    COUNT_UNPLUG = true,
    VERSION_BEFORE_READ = false,
  ).* from "./write_turn"

  run readAcrossAnUnplugTest =
    init
      .then(readStart("d1"))
      .then(unplug("d1"))
      .then(readEnd("d1"))
      .then(plug("d1"))
      .then(stopServer("d1"))
      .then(seenStart("d1"))
      .expect(not(seenOnItsVersion))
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
    STOP_AFTER_POPUP = true,
    COUNT_UNPLUG = true,
    VERSION_BEFORE_READ = true,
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
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(seenStart("d1"))
      .expect(oneWriter and writersHoldTurn and seenOnItsVersion)

  run seenAfterLeaseOpIsRefusedTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opEnd("a1"))
      .then(leaseCloseWithoutRestore("d1"))
      .then(drainDone("d1"))
      .then(seenStart("d1"))
      .fail()

  run seenAfterLeaseWithoutWriteRunsTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(leaseOpen("a1"))
      .then(leaseCloseWithoutRestore("d1"))
      .then(drainDone("d1"))
      .then(seenStart("d1"))
      .expect(seenOnItsVersion)

  run seenAfterRestoreIsRefusedTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(leaseOpen("a1"))
      .then(leaseClose("d1"))
      .then(restoreStart("d1"))
      .then(restoreEnd("d1"))
      .then(drainDone("d1"))
      .then(seenStart("d1"))
      .fail()

  run seenWaitsForLeaseTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(leaseOpen("a1"))
      .then(seenStart("d1"))
      .fail()

  run leaseWaitsForSeenTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(seenStart("d1"))
      .then(leaseOpen("a1"))
      .fail()

  run ownSeenWriteNeedsAReadTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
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
      .then(readStart("d1"))
      .fail()

  run restartMakesTheReadOldTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(restart)
      .then(seenStart("d1"))
      .fail()

  run warmServerWaitsWhileIdleTest =
    init
      .then(readStart("d1"))
      .then(readEndWarm("d1"))
      .expect(devices.get("d1").warm and warmOnlyWhenIdle)

  run seenUsesTheWarmServerTest =
    init
      .then(readStart("d1"))
      .then(readEndWarm("d1"))
      .then(seenStart("d1"))
      .then(seenEndWarm("d1"))
      .expect(devices.get("d1").warm and oneWriter and seenOnItsVersion)

  run unknownSeenStopsTheServerTest =
    init
      .then(readStart("d1"))
      .then(readEndWarm("d1"))
      .then(seenStart("d1"))
      .then(seenUnknown("d1"))
      .expect(not(devices.get("d1").warm) and oneWriter and writersHoldTurn)

  run coolDownWaitsForSeenTest =
    init
      .then(readStart("d1"))
      .then(readEndWarm("d1"))
      .then(seenStart("d1"))
      .then(coolDown("d1"))
      .fail()

  run coolDownStopsTheIdleServerTest =
    init
      .then(readStart("d1"))
      .then(readEndWarm("d1"))
      .then(coolDown("d1"))
      .expect(not(devices.get("d1").warm))

  run leaseOpWaitsForStopOfWarmServerTest =
    init
      .then(readStart("d1"))
      .then(readEndWarm("d1"))
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .fail()

  run leaseOpAfterStopOfWarmServerTest =
    init
      .then(readStart("d1"))
      .then(readEndWarm("d1"))
      .then(leaseOpen("a1"))
      .then(stopServer("d1"))
      .then(opStart("a1"))
      .expect(oneWriter and writersHoldTurn and warmOnlyWhenIdle)

  run unplugEndsTheWarmServerTest =
    init
      .then(readStart("d1"))
      .then(readEndWarm("d1"))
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

  run popupTapThenItsWriteTest =
    init
      .then(leaseOpen("a1"))
      .then(opPopup("a1"))
      .then(popupEnd("a1"))
      .then(opEnd("a1"))
      .expect(oneWriter and writersHoldTurn)

  run unansweredPopupTapStopsTheServerTest =
    init
      .then(leaseOpen("a1"))
      .then(opPopup("a1"))
      .then(opAbandon("a1"))
      .then(opStart("a1"))
      .fail()

  run popupBeforeSeenNeedsTheNewScreenTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(seenPopup("d1"))
      .then(seenEnd("d1"))
      .then(seenStart("d1"))
      .fail()

  run screenOfAClosedPopupServesTheNextSeenTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(seenPopup("d1"))
      .then(seenEndLook("d1"))
      .then(seenStart("d1"))
      .expect(oneWriter and seenOnItsVersion)

  run unansweredPopupTapBeforeSeenReadsNothingTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(seenPopup("d1"))
      .then(seenUnknown("d1"))
      .then(seenStart("d1"))
      .fail()

  run seenAcrossAnUnplugIsRefusedTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(leaseOpen("a1"))
      .then(unplug("d1"))
      .then(leaseCloseWithoutRestore("d1"))
      .then(drainDone("d1"))
      .then(plug("d1"))
      .then(stopServer("d1"))
      .then(seenStart("d1"))
      .fail()

  run readAcrossAnUnplugIsOldTest =
    init
      .then(readStart("d1"))
      .then(unplug("d1"))
      .then(readEnd("d1"))
      .then(plug("d1"))
      .then(stopServer("d1"))
      .then(seenStart("d1"))
      .fail()

  run actionWaitsForLeaseTest =
    init
      .then(leaseOpen("a1"))
      .then(actStart("d1"))
      .fail()

  run actionWaitsForReadTest =
    init
      .then(readStart("d1"))
      .then(actStart("d1"))
      .fail()

  run seenWaitsForActionTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(actStart("d1"))
      .then(seenStart("d1"))
      .fail()

  run seenAfterActionIsRefusedTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(actStart("d1"))
      .then(actEnd("d1"))
      .then(seenStart("d1"))
      .fail()

  run actionWaitsForStopTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(opAbandon("a1"))
      .then(leaseCloseWithoutRestore("d1"))
      .then(drainDone("d1"))
      .then(actStart("d1"))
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
    STOP_AFTER_POPUP = true,
    COUNT_UNPLUG = true,
    VERSION_BEFORE_READ = false,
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
      .then(readStart("d1"))
      .then(readEnd("d1"))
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

  run actionBesideLeaseOpTest =
    init
      .then(leaseOpen("a1"))
      .then(opStart("a1"))
      .then(actStart("d1"))
      .expect(not(oneWriter))

  run actionBesideRunTest =
    init
      .then(reconcileStart("d1"))
      .then(actStart("d1"))
      .expect(not(oneWriter))

  run actionDuringReadTest =
    init
      .then(readStart("d1"))
      .then(actStart("d1"))
      .then(actEnd("d1"))
      .then(readEnd("d1"))
      .then(seenStart("d1"))
      .expect(not(seenOnItsVersion))

  run seenDuringActionTest =
    init
      .then(readStart("d1"))
      .then(readEnd("d1"))
      .then(actStart("d1"))
      .then(seenStart("d1"))
      .expect(not(oneWriter) and not(seenOnItsVersion))
}
