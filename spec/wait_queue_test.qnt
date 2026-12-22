module any_order {
  import wait_queue(
    PARTIES = Set("reconcile", "lease"),
    FIFO = false,
  ).* from "./wait_queue"

  run runsOvertakeALeaseTest =
    init
      .then(ask("lease"))
      .then(ask("reconcile"))
      .then(grantAt(1))
      .then(finish)
      .then(ask("reconcile"))
      .then(grantAt(1))
      .expect(waits("lease") and not(inOrder))
}

module first_come {
  import wait_queue(
    PARTIES = Set("reconcile", "lease"),
    FIFO = true,
  ).* from "./wait_queue"

  run runWaitsBehindALeaseTest =
    init
      .then(ask("lease"))
      .then(ask("reconcile"))
      .then(grantAt(1))
      .fail()

  run withdrawnLeaseLetsTheRunGoTest =
    init
      .then(ask("lease"))
      .then(ask("reconcile"))
      .then(withdraw("lease"))
      .then(grantAt(0))
      .expect(holder == "reconcile" and inOrder)

  run runAskedDuringARunWaitsTest =
    init
      .then(ask("reconcile"))
      .then(grantAt(0))
      .then(ask("reconcile"))
      .expect(holder == "reconcile" and waits("reconcile"))
}
