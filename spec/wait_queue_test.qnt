module any_order {
  import wait_queue(
    PARTIES = Set("reconcile", "lease"),
    AGENT_OPS = Set(),
    CLI_LEASES = Set(),
    FIFO = false,
    HOLD_ENDS_BEHIND = true,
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

module hold_ends_in_order {
  import wait_queue(
    PARTIES = Set("reconcile", "op", "next op"),
    AGENT_OPS = Set("op", "next op"),
    CLI_LEASES = Set(),
    FIFO = true,
    HOLD_ENDS_BEHIND = false,
  ).* from "./wait_queue"

  run opBeginsAnotherHoldBeforeWhoWaitedTest =
    init
      .then(ask("op"))
      .then(grantAt(0))
      .then(ask("next op"))
      .then(ask("reconcile"))
      .then(holdEnds)
      .then(finish)
      .then(grantAt(0))
      .expect(holder == "next op" and held and waits("reconcile") and not(whoWaitedGoesBeforeTheAgent))
}

module first_come {
  import wait_queue(
    PARTIES = Set("reconcile", "lease", "cli lease", "op", "next op"),
    AGENT_OPS = Set("op", "next op"),
    CLI_LEASES = Set("cli lease"),
    FIFO = true,
    HOLD_ENDS_BEHIND = true,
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

  run runWaitsForAHoldTest =
    init
      .then(ask("op"))
      .then(grantAt(0))
      .then(finish)
      .then(ask("reconcile"))
      .then(grantAt(0))
      .fail()

  run opOfTheHoldPassesTheRunTest =
    init
      .then(ask("op"))
      .then(grantAt(0))
      .then(finish)
      .then(ask("reconcile"))
      .then(ask("next op"))
      .then(grantAt(1))
      .expect(holder == "next op" and waits("reconcile") and inOrder and whoWaitedGoesBeforeTheAgent)

  run cliLeasePassesTheHoldAndEndsItTest =
    init
      .then(ask("op"))
      .then(grantAt(0))
      .then(ask("reconcile"))
      .then(ask("next op"))
      .then(ask("cli lease"))
      .then(finish)
      .then(grantAt(2))
      .expect(holder == "cli lease" and not(held) and inOrder)
      .then(finish)
      .then(grantAt(0))
      .expect(holder == "reconcile" and waits("next op"))

  run cliLeaseWaitsForTheOpThatRunsTest =
    init
      .then(ask("op"))
      .then(grantAt(0))
      .then(ask("cli lease"))
      .then(grantAt(0))
      .fail()

  run opAskedBeforeTheRunGoesBehindItWhenTheHoldEndsTest =
    init
      .then(ask("op"))
      .then(grantAt(0))
      .then(ask("next op"))
      .then(ask("reconcile"))
      .then(holdEnds)
      .then(finish)
      .then(grantAt(0))
      .expect(holder == "reconcile" and waits("next op") and whoWaitedGoesBeforeTheAgent)

  run opAfterAHoldWaitsLikeAnyPartyTest =
    init
      .then(ask("op"))
      .then(grantAt(0))
      .then(finish)
      .then(ask("lease"))
      .then(holdEnds)
      .then(ask("next op"))
      .then(grantAt(1))
      .fail()

  run idleStopRunsWhileARunWaitsForAHoldTest =
    init
      .then(ask("op"))
      .then(grantAt(0))
      .then(finish)
      .then(ask("reconcile"))
      .then(coolDown)
      .then(finish)
      .expect(held and waits("reconcile"))
}
