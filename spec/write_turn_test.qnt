module no_wait {
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    WAIT_FOR_OPS = false,
    PERSIST_RETURNING = true,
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
  ).* from "./write_turn"

  run restartSkipsReturnRunTest =
    init
      .then(handoffTake("d1"))
      .then(handoffEnd("d1"))
      .then(restart)
      .then(leaseOpen("a1"))
      .expect(not(noLeaseBeforeReturnRun))
}

module chosen {
  import write_turn(
    DEVICES = Set("d1"),
    ADAPTER_DEVICE = Map("a1" -> "d1"),
    WAIT_FOR_OPS = true,
    PERSIST_RETURNING = true,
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
}
