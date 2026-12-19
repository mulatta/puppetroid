module as_coded {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1", "x2" -> "c2"),
    CLIENTS = Set("c1", "c2"),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1", "t2"),
    MAX_ITEMS = 3,
    MAX_SESSION = 2,
    SENDS_PER_WINDOW = 1,
    CLOCK_STEPS_BACK = true,
    KEEP_TARGET_ON_REMOVED = true,
    UNKNOWN_ON_ENDED_SOCKET = true,
    STREAM = true,
  ).* from "./outbox"

  pure val Q0 = { id: 0, chat: "x1", session: 0 }
  pure val Q1 = { id: 1, chat: "x1", session: 0 }

  run sentOnceTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(pick)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .then(read("c1", 0))
      .expect(and {
        s.count == 1,
        s.rows.get(0).state == "executed",
        safety,
      })

  run reusedKeyWithOtherContentIsRefusedTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(post("c1", "x1", "k1", "t2"))
      .then(giveChat("x2", "c1"))
      .then(post("c1", "x2", "k1", "t1"))
      .expect(and {
        s.count == 1,
        s.answerTo("c1", "x1", "k1", "t1") == 0,
        s.answerTo("c1", "x1", "k1", "t2") == CONFLICT,
        s.answerTo("c1", "x2", "k1", "t1") == CONFLICT,
        s.answerTo("c1", "x1", "k2", "t2") == 1,
        safety,
      })

  run streamTellsTheLatestStateOnceTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(watch("c1"))
      .expect(and { s.rows.get(0).heard == "queued", s.pending.get("c1") == Set() })
      .then(pick)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .expect(s.pending.get("c1") == Set(0))
      .then(watch("c1"))
      .expect(and { s.rows.get(0).heard == "executed", s.pending.get("c1") == Set(), safety })

  run reassignedChatSkipsItsItemOnTheStreamTest =
    init
      .then(post("c1", "x1", "k1", "t1"))
      .then(giveChat("x2", "c1"))
      .then(post("c1", "x2", "k2", "t1"))
      .then(giveChat("x1", "c2"))
      .then(watch("c1"))
      .expect(and {
        s.rows.get(0).skipped,
        s.rows.get(1).heard == "queued",
        s.pending.get("c1") == Set(),
        streamIsCurrent,
      })

  run lostAfterHandingIsUnknownTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(pick)
      .then(call)
      .then(socketDrops)
      .then(phoneActs(Q0))
      .then(commit)
      .then(senderStops)
      .then(reconnect)
      .expect(and { s.rows.get(0).state == "unknown", s.rows.get(0).ran == 1, safety })

  run endedSocketGivesUnknownTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(socketDrops)
      .then(pick)
      .then(call)
      .then(commit)
      .expect(and {
        s.rows.get(0).state == "unknown",
        s.rows.get(0).ran == 0,
        not(unknownOnlyIfReachedPhone),
      })

  run crashBeforeCallGivesUnknownTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(pick)
      .then(crash)
      .then(reconnect)
      .expect(and { s.rows.get(0).state == "unknown", not(unknownOnlyIfReachedPhone) })

  run dismissedTargetRejectsEachReplyTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(post("c1", "x1", "k2", "t1"))
      .then(dismiss("x1", true))
      .then(pick)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .then(windowSlides(0))
      .then(pick)
      .then(call)
      .then(phoneActs(Q1))
      .then(commit)
      .expect(and {
        s.rows.get(0).reason == "rejected",
        s.rows.get(1).reason == "rejected",
        not(atMostOneRejectedPerChat),
      })

  run dismissedNotificationStillTakesReplyTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(dismiss("x1", false))
      .then(pick)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .expect(and { s.rows.get(0).state == "executed", not(s.shown.get("x1")) })

  run companionRestartFailsFirstReplyOnlyTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(post("c1", "x1", "k2", "t1"))
      .then(linkDown)
      .then(linkUpAgain(true))
      .then(pick)
      .then(call)
      .then(commit)
      .then(pick)
      .expect(and {
        s.rows.get(0).reason == "session_ended",
        s.rows.get(1).state == "queued",
        shownReason(s, s.rows.get(1)) == "no_reply_target",
        not(noSessionEndedFailure),
      })

  run clockStepBackSendsExpiredReplyTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(lifetimeEnds(0))
      .then(read("c1", 0))
      .then(clockStepsBack(0))
      .then(pick)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .expect(and { s.rows.get(0).state == "executed", not(toldTruth) })

  run denyAfterClaimStillSendsTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(pick)
      .then(deny("x1"))
      .then(call)
      .then(phoneActs(Q0))
      .expect(not(ranOnlyForServedChat))

  run reassignedChatHidesOutcomeTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(giveChat("x1", "c2"))
      .then(pick)
      .expect(and {
        s.rows.get(0).state == "queued",
        not(clientCanReadItsItems),
        not(noQueuedItemThatCannotGo),
      })

  run otherClientsSendsHoldReplyTest =
    init
      .then(notify("x1"))
      .then(notify("x2"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(pick)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .then(post("c2", "x2", "k1", "t1"))
      .then(pick)
      .expect(and { s.rows.get(1).state == "queued", not(rateLimitIsPerClient) })
}

module target_cleared_on_removed {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1", "x2" -> "c2"),
    CLIENTS = Set("c1", "c2"),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1", "t2"),
    MAX_ITEMS = 3,
    MAX_SESSION = 2,
    SENDS_PER_WINDOW = 1,
    CLOCK_STEPS_BACK = false,
    KEEP_TARGET_ON_REMOVED = false,
    UNKNOWN_ON_ENDED_SOCKET = false,
    STREAM = true,
  ).* from "./outbox"

  run dismissedTargetWaitsTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(dismiss("x1", true))
      .then(pick)
      .then(notify("x1"))
      .then(pick)
      .then(call)
      .then(phoneActs({ id: 0, chat: "x1", session: 0 }))
      .then(commit)
      .expect(and { s.rows.get(0).state == "executed", noRejectedReply })

  run endedSocketRequeuesTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", "t1"))
      .then(socketDrops)
      .then(pick)
      .then(call)
      .then(commit)
      .expect(and { s.rows.get(0).state == "queued", unknownOnlyIfReachedPhone })
}
