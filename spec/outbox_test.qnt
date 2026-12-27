module as_coded {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1", "x2" -> "c2"),
    CLIENTS = Set("c1", "c2"),
    INTERJECTING = Set("c2"),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1", "t2"),
    MAX_ITEMS = 3,
    MAX_SESSION = 2,
    SENDS_PER_WINDOW = 1,
    CLOCK_STEPS_BACK = true,
    STREAM = true,
    CHECK_WITH_INSERT = true,
    CLOCK_IN_CLAIM = true,
    EXPIRY_STORED = true,
    KEYS_STATED = true,
    GONE_KEY_WAITS = true,
    REST_FAILS = true,
    LIFETIME_FROM_THE_SEND = true,
  ).* from "./outbox"

  pure val Q0 = { id: 0, chat: "x1", session: 0 }

  run sentOnceTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(pick)
      .then(aim)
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
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(post("c1", "x1", "k1", ["t2"]))
      .then(giveChat("x2", "c1"))
      .then(post("c1", "x2", "k1", ["t1"]))
      .expect(and {
        s.count == 1,
        s.answerTo("c1", "x1", "k1", ["t1"]) == 0,
        s.answerTo("c1", "x1", "k1", ["t2"]) == CONFLICT,
        s.answerTo("c1", "x2", "k1", ["t1"]) == CONFLICT,
        s.answerTo("c1", "x1", "k2", ["t2"]) == 1,
        safety,
      })

  run streamTellsTheLatestStateOnceTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(watch("c1"))
      .expect(and { s.rows.get(0).heard == "queued", s.pending.get("c1") == Set() })
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .expect(s.pending.get("c1") == Set(0))
      .then(watch("c1"))
      .expect(and { s.rows.get(0).heard == "executed", s.pending.get("c1") == Set(), safety })

  run reassignedChatTellsItsClientOnTheStreamTest =
    init
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(giveChat("x2", "c1"))
      .then(post("c1", "x2", "k2", ["t1"]))
      .then(giveChat("x1", "c2"))
      .then(watch("c1"))
      .expect(and {
        s.rows.get(0).heard == "failed",
        s.rows.get(0).reason == "chat_not_allowed",
        s.rows.get(1).heard == "queued",
        s.pending.get("c1") == Set(),
        streamIsCurrent,
      })

  run lostAfterHandingIsUnknownTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(pick)
      .then(aim)
      .then(call)
      .then(socketDrops)
      .then(phoneActs(Q0))
      .then(commit)
      .then(senderStops)
      .then(reconnect)
      .expect(and { s.rows.get(0).state == "unknown", s.rows.get(0).ran == 1, safety })

  run endedSocketRequeuesTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(socketDrops)
      .then(pick)
      .then(aim)
      .then(call)
      .then(commit)
      .expect(and {
        s.rows.get(0).state == "queued",
        s.rows.get(0).reason == "not_connected",
        unknownOnlyIfReachedPhone,
        safety,
      })

  run crashBeforeCallGivesUnknownTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(pick)
      .then(crash)
      .then(reconnect)
      .expect(and { s.rows.get(0).state == "unknown", not(unknownOnlyIfReachedPhone) })

  run repliesAfterTheRemovalReachThePhoneTest =
    init
      .then(notify("x1"))
      .then(dismiss("x1", false))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(post("c1", "x1", "k2", ["t1"]))
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .then(windowSlides(0))
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs({ ...Q0, id: 1 }))
      .then(commit)
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(1).state == "executed", safety })

  run removalWhileTheLinkIsDownHoldsEveryReplyTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(post("c1", "x1", "k2", ["t1"]))
      .then(linkDown)
      .then(dismiss("x1", true))
      .then(linkUpAgain(false))
      .then(pick)
      .then(aim)
      .then(call)
      .then(commit)
      .then(pick)
      .expect(and {
        shownReason(s, s.rows.get(0)) == "no_reply_target",
        shownReason(s, s.rows.get(1)) == "no_reply_target",
        noRejectedReply,
        safety,
      })

  run replyThatTheAppNoLongerTakesGoesToTheNextNotificationTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(dismiss("x1", true))
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .expect(and { s.rows.get(0).state == "queued", s.rows.get(0).ran == 0, noRejectedReply, safety })
      .then(notify("x1"))
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(0).ran == 1, safety })

  run notificationDuringTheRefusalStaysTheTargetTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(dismiss("x1", true))
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs(Q0))
      .then(notify("x1"))
      .then(commit)
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(0).ran == 1, safety })

  run replyAfterTheOwnerRestartedReachesThePhoneTest =
    init
      .then(notify("x1"))
      .then(ownerRestarts)
      .then(senderStops)
      .then(reconnect)
      .then(linkUpAgain(false))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(0).ran == 1, safety })

  run companionRestartHoldsEveryReplyTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(post("c1", "x1", "k2", ["t1"]))
      .then(linkDown)
      .then(linkUpAgain(true))
      .then(pick)
      .then(aim)
      .then(call)
      .then(commit)
      .then(pick)
      .expect(and {
        s.rows.get(0).state == "queued",
        s.rows.get(1).state == "queued",
        shownReason(s, s.rows.get(0)) == "no_reply_target",
        shownReason(s, s.rows.get(1)) == "no_reply_target",
        noSessionEndedFailure,
        safety,
      })
      .then(notify("x1"))
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs({ id: 0, chat: "x1", session: 1 }))
      .then(commit)
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(0).ran == 1, safety })

  run expiredReplyStaysAfterTheClockStepsBackTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(lifetimeEnds(0))
      .then(read("c1", 0))
      .then(clockStepsBack(0))
      .then(pick)
      .expect(and { s.rows.get(0).state == "failed", s.rows.get(0).toldFailed, safety })

  run claimAfterTheLifetimeSendsNothingTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(lifetimeEnds(0))
      .then(pick)
      .expect(and { s.rows.get(0).reason == "expired", s.sender == IDLE, safety })

  run restartAfterTheAimHoldsTheReplyTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(pick)
      .then(aim)
      .then(linkDown)
      .then(linkUpAgain(true))
      .then(call)
      .expect(and { s.sender.reason == "session_ended", s.onPhone == Set(), safety })

  run secondReplyWaitsForTheFirstOfItsChatTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(post("c1", "x1", "k2", ["t1"]))
      .then(socketDrops)
      .then(pick)
      .then(aim)
      .then(call)
      .then(commit)
      .then(pick)
      .expect(and { s.sender.id == 0, safety })

  run denyAfterClaimStillSendsTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(pick)
      .then(deny("x1"))
      .then(aim)
      .then(call)
      .then(phoneActs(Q0))
      .expect(not(ranOnlyForServedChat))

  run rightToInterjectTakesOnlyItsOwnRepliesWithItTest =
    init
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(post("c2", "x1", "k1", ["t1", "t2"]))
      .then(letInterject("x1", Set()))
      .expect(and {
        s.rows.get(0).state == "queued",
        s.rows.get(1).reason == "chat_not_allowed",
        s.rows.get(2).reason == "predecessor_not_executed",
        safety,
      })

  run reassignedChatFailsItsReplyTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(giveChat("x1", "c2"))
      .then(pick)
      .then(read("c1", 0))
      .expect(and {
        s.rows.get(0).state == "failed",
        s.rows.get(0).reason == "chat_not_allowed",
        s.rows.get(0).toldFailed,
        noQueuedItemThatCannotGo,
        safety,
      })

  run otherClientsSendsHoldReplyTest =
    init
      .then(notify("x1"))
      .then(notify("x2"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .then(post("c2", "x2", "k1", ["t1"]))
      .then(pick)
      .expect(and { s.rows.get(1).state == "queued", not(rateLimitIsPerClient) })

  run piecesLeaveInTheirOrderTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1", "t2"]))
      .expect(and { s.count == 2, s.rows.get(1).pred == 0, not(s.eligible(1)) })
      .then(pick)
      .expect(s.sender.id == 0)
      .then(aim)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .then(windowSlides(0))
      .then(pick)
      .expect(s.sender.id == 1)
      .then(aim)
      .then(call)
      .then(phoneActs({ ...Q0, id: 1 }))
      .then(commit)
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(1).state == "executed", safety })

  run repliesOfTwoClientsDoNotMixTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1", "t2"]))
      .then(post("c2", "x1", "k1", ["t1"]))
      .then(pick)
      .then(aim)
      .then(linkDown)
      .then(call)
      .then(commit)
      .then(linkUpAgain(false))
      .expect(and { s.rows.get(0).reason == "not_connected", s.eligible(2) })
      .then(pick)
      .expect(s.sender.id == 0)
      .then(aim)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .then(windowSlides(0))
      .then(pick)
      .expect(and { s.sender.id == 1, safety })

  run sameKeyWithOtherPiecesIsRefusedTest =
    init
      .then(post("c1", "x1", "k1", ["t1", "t2"]))
      .then(post("c1", "x1", "k1", ["t1", "t2"]))
      .then(post("c1", "x1", "k1", ["t1"]))
      .expect(and {
        s.count == 2,
        s.answerTo("c1", "x1", "k1", ["t1", "t2"]) == 0,
        s.answerTo("c1", "x1", "k1", ["t1"]) == CONFLICT,
        s.answerTo("c1", "x1", "k1", ["t2", "t1"]) == CONFLICT,
        s.answerTo("c1", "x1", "k2", ["t1"]) == 2,
        safety,
      })

  run restFailsAfterAnUnknownPieceTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1", "t2"]))
      .then(pick)
      .then(crash)
      .then(reconnect)
      .expect(and {
        s.rows.get(0).state == "unknown",
        s.rows.get(1).state == "failed",
        s.rows.get(1).reason == "predecessor_not_executed",
        restFailsAfterAFailure,
        noPieceWithoutTheOneBefore,
      })
      .then(pick)
      .expect(s.sender.phase == "idle")

  run restFailsAfterAnExpiredPieceTest =
    init
      .then(post("c1", "x1", "k1", ["t1", "t2"]))
      .then(lifetimeEnds(0))
      .then(read("c1", 1))
      .expect(and {
        s.rows.get(0).reason == "expired",
        s.rows.get(1).reason == "predecessor_not_executed",
        s.rows.get(1).toldFailed,
        safety,
      })

  run laterPieceHasNoLifetimeBeforeTheSendBeforeItTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1", "t2"]))
      .then(pick)
      .then(lifetimeEnds(1))
      .fail()

  run laterPieceExpiresALifetimeAfterTheSendBeforeItTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1", "t2"]))
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs(Q0))
      .then(commit)
      .then(lifetimeEnds(1))
      .then(pick)
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(1).reason == "expired", safety })

  run piecesThatWaitFailWhenTheirChatMovesTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1", "t2"]))
      .then(pick)
      .then(giveChat("x1", "c2"))
      .expect(and {
        s.rows.get(0).state == "sending",
        s.rows.get(1).reason == "chat_not_allowed",
        safety,
      })

  run pieceBehindOneThatLostItsChatFailsForThatPieceTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1", "t2"]))
      .expect(lostChatNamesTheFirstPieceThatWaits)
      .then(giveChat("x1", "c2"))
      .expect(and {
        s.rows.get(0).reason == "chat_not_allowed",
        s.rows.get(1).reason == "predecessor_not_executed",
        safety,
      })
}

module check_before_insert {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1"),
    CLIENTS = Set("c1"),
    INTERJECTING = Set(),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1"),
    MAX_ITEMS = 2,
    MAX_SESSION = 0,
    SENDS_PER_WINDOW = 2,
    CLOCK_STEPS_BACK = false,
    STREAM = false,
    CHECK_WITH_INSERT = false,
    CLOCK_IN_CLAIM = true,
    EXPIRY_STORED = true,
    KEYS_STATED = true,
    GONE_KEY_WAITS = true,
    REST_FAILS = true,
    LIFETIME_FROM_THE_SEND = true,
  ).* from "./outbox"

  run denyBetweenCheckAndInsertLeavesAReplyQueuedTest =
    init
      .then(notify("x1"))
      .then(check("c1", "x1", "k1", ["t1"]))
      .then(deny("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .expect(and { s.rows.get(0).state == "queued", not(noQueuedItemThatCannotGo) })
      .then(allow("x1"))
      .then(pick)
      .expect(s.rows.get(0).state == "sending")
}

module clock_before_claim {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1"),
    CLIENTS = Set("c1"),
    INTERJECTING = Set(),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1"),
    MAX_ITEMS = 2,
    MAX_SESSION = 0,
    SENDS_PER_WINDOW = 2,
    CLOCK_STEPS_BACK = false,
    STREAM = false,
    CHECK_WITH_INSERT = true,
    CLOCK_IN_CLAIM = false,
    EXPIRY_STORED = false,
    KEYS_STATED = true,
    GONE_KEY_WAITS = true,
    REST_FAILS = true,
    LIFETIME_FROM_THE_SEND = true,
  ).* from "./outbox"

  run replyToldAsExpiredIsSentTwiceTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(readClock)
      .then(lifetimeEnds(0))
      .then(read("c1", 0))
      .expect(s.rows.get(0).toldFailed)
      .then(post("c1", "x1", "k2", ["t1"]))
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs({ id: 0, chat: "x1", session: 0 }))
      .then(commit)
      .expect(and { s.rows.get(0).ran == 1, not(toldTruth) })
      .then(readClock)
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs({ id: 1, chat: "x1", session: 0 }))
      .expect(and { s.rows.get(0).ran == 1, s.rows.get(1).ran == 1 })
}

module clock_before_claim_expiry_stored {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1"),
    CLIENTS = Set("c1"),
    INTERJECTING = Set(),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1"),
    MAX_ITEMS = 2,
    MAX_SESSION = 0,
    SENDS_PER_WINDOW = 2,
    CLOCK_STEPS_BACK = false,
    STREAM = false,
    CHECK_WITH_INSERT = true,
    CLOCK_IN_CLAIM = false,
    EXPIRY_STORED = true,
    KEYS_STATED = true,
    GONE_KEY_WAITS = true,
    REST_FAILS = true,
    LIFETIME_FROM_THE_SEND = true,
  ).* from "./outbox"

  run waitForTheStoreSendsAReplyPastItsLifetimeTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(readClock)
      .then(lifetimeEnds(0))
      .then(pick)
      .expect(and { s.rows.get(0).state == "sending", s.rows.get(0).pastLifetime, toldTruth })

  run replyToldAsExpiredIsNotClaimedTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(readClock)
      .then(lifetimeEnds(0))
      .then(read("c1", 0))
      .then(pick)
      .expect(and { s.rows.get(0).state == "failed", s.rows.get(0).toldFailed })
}

module expiry_told_unstored {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1"),
    CLIENTS = Set("c1"),
    INTERJECTING = Set(),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1"),
    MAX_ITEMS = 2,
    MAX_SESSION = 0,
    SENDS_PER_WINDOW = 2,
    CLOCK_STEPS_BACK = true,
    STREAM = false,
    CHECK_WITH_INSERT = true,
    CLOCK_IN_CLAIM = true,
    EXPIRY_STORED = false,
    KEYS_STATED = true,
    GONE_KEY_WAITS = true,
    REST_FAILS = true,
    LIFETIME_FROM_THE_SEND = true,
  ).* from "./outbox"

  run clockStepBackSendsAReplyToldAsExpiredTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(lifetimeEnds(0))
      .then(read("c1", 0))
      .then(clockStepsBack(0))
      .then(pick)
      .then(aim)
      .then(call)
      .then(phoneActs({ id: 0, chat: "x1", session: 0 }))
      .then(commit)
      .expect(and { s.rows.get(0).state == "executed", not(toldTruth) })
}

module keys_unstated_refused {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1", "x2" -> "c2"),
    CLIENTS = Set("c1", "c2"),
    INTERJECTING = Set(),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1", "t2"),
    MAX_ITEMS = 3,
    MAX_SESSION = 2,
    SENDS_PER_WINDOW = 1,
    CLOCK_STEPS_BACK = true,
    STREAM = true,
    CHECK_WITH_INSERT = true,
    CLOCK_IN_CLAIM = true,
    EXPIRY_STORED = true,
    KEYS_STATED = false,
    GONE_KEY_WAITS = false,
    REST_FAILS = true,
    LIFETIME_FROM_THE_SEND = true,
  ).* from "./outbox"

  run replyAfterTheOwnerRestartedIsRefusedTest =
    init
      .then(notify("x1"))
      .then(ownerRestarts)
      .then(senderStops)
      .then(reconnect)
      .then(linkUpAgain(false))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(pick)
      .then(aim)
      .then(call)
      .expect(not(noReplyRefusedForAKeyTheCompanionHolds))
      .then(commit)
      .expect(and { s.rows.get(0).state == "failed", s.rows.get(0).reason == "refused" })
}

module keys_unstated {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1", "x2" -> "c2"),
    CLIENTS = Set("c1", "c2"),
    INTERJECTING = Set(),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1", "t2"),
    MAX_ITEMS = 3,
    MAX_SESSION = 2,
    SENDS_PER_WINDOW = 1,
    CLOCK_STEPS_BACK = true,
    STREAM = true,
    CHECK_WITH_INSERT = true,
    CLOCK_IN_CLAIM = true,
    EXPIRY_STORED = true,
    KEYS_STATED = false,
    GONE_KEY_WAITS = true,
    REST_FAILS = true,
    LIFETIME_FROM_THE_SEND = true,
  ).* from "./outbox"

  run replyAfterTheOwnerRestartedLosesItsTargetTest =
    init
      .then(notify("x1"))
      .then(ownerRestarts)
      .then(senderStops)
      .then(reconnect)
      .then(linkUpAgain(false))
      .then(post("c1", "x1", "k1", ["t1"]))
      .then(pick)
      .then(aim)
      .then(call)
      .then(commit)
      .expect(and { s.rows.get(0).state == "queued", not(heldKeyIsATarget) })
}

module rest_goes_on {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1"),
    CLIENTS = Set("c1"),
    INTERJECTING = Set(),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1"),
    MAX_ITEMS = 2,
    MAX_SESSION = 0,
    SENDS_PER_WINDOW = 2,
    CLOCK_STEPS_BACK = false,
    STREAM = false,
    CHECK_WITH_INSERT = true,
    CLOCK_IN_CLAIM = true,
    EXPIRY_STORED = true,
    KEYS_STATED = true,
    GONE_KEY_WAITS = true,
    REST_FAILS = false,
    LIFETIME_FROM_THE_SEND = true,
  ).* from "./outbox"

  run pieceReachesThePhoneAfterAnUnknownOneTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1", "t1"]))
      .then(pick)
      .then(crash)
      .then(reconnect)
      .then(pick)
      .then(aim)
      .then(call)
      .expect(and {
        s.rows.get(0).state == "unknown",
        s.rows.get(1).reachedPhone,
        not(restFailsAfterAFailure),
        not(noPieceWithoutTheOneBefore),
      })

  run pieceBehindOneThatLostItsChatFailsOnItsOwnTest =
    init
      .then(post("c1", "x1", "k1", ["t1", "t1"]))
      .expect(not(lostChatNamesTheFirstPieceThatWaits))
      .then(deny("x1"))
      .expect(and {
        s.rows.get(0).reason == "chat_not_allowed",
        s.rows.get(1).reason == "chat_not_allowed",
      })
}

module lifetime_from_the_request {
  import outbox(
    FIRST_CLIENT = Map("x1" -> "c1"),
    CLIENTS = Set("c1"),
    INTERJECTING = Set(),
    KEYS = Set("k1", "k2"),
    TEXTS = Set("t1"),
    MAX_ITEMS = 2,
    MAX_SESSION = 0,
    SENDS_PER_WINDOW = 2,
    CLOCK_STEPS_BACK = false,
    STREAM = false,
    CHECK_WITH_INSERT = true,
    CLOCK_IN_CLAIM = true,
    EXPIRY_STORED = true,
    KEYS_STATED = true,
    GONE_KEY_WAITS = true,
    REST_FAILS = true,
    LIFETIME_FROM_THE_SEND = false,
  ).* from "./outbox"

  run lastPieceExpiresWhileTheFirstIsOnItsWayTest =
    init
      .then(notify("x1"))
      .then(post("c1", "x1", "k1", ["t1", "t1"]))
      .then(pick)
      .then(lifetimeEnds(1))
      .then(read("c1", 1))
      .expect(and {
        s.rows.get(0).state == "sending",
        s.rows.get(1).reason == "expired",
        not(noPieceExpiresBeforeItsTurn),
      })
}
