module last_answer_wins {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("first_answer_holds"),
  ).* from "./call_service"

  run twoClientsHoldTheCallTest =
    init
      .then(answer("first"))
      .then(answer("second"))
      .expect(not(oneHolder))
}

module anyone_ends {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("end_needs_the_hold"),
  ).* from "./call_service"

  run clientWhoWasRefusedEndsTheCallOfAnotherTest =
    init
      .then(answer("first"))
      .then(connect("first"))
      .then(becomesActive)
      .then(phoneDecides)
      .then(resultArrives)
      .then(endOverTheWebsocket)
      .expect(not(onlyWhoAnsweredEnds))

  run clientWhoLostTheCallEndsItTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(take("second"))
      .then(endOverTheWebsocket)
      .expect(not(onlyWhoAnsweredEnds))
}

module end_overtakes_the_answer {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("end_waits_for_the_answer"),
  ).* from "./call_service"

  run clientEndsTheCallOfAPersonTest =
    init
      .then(answer("first"))
      .then(becomesActive)
      .then(endByRequest("first"))
      .then(requestEndsTheCall)
      .expect(not(onlyWhoAnsweredEnds))
}

module one_end_ever {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("asks_until_it_ends"),
  ).* from "./call_service"

  run clientTalksPastItsTimeTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(timePasses)
      .then(timeIsUp)
      .then(endHasNoEffect)
      .expect(answered and s.audio == "first")
      .then(endWorks)
      .fail()
}

module lost_owner_keeps_the_audio {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("lost_owner_closes_the_audio"),
  ).* from "./call_service"

  run nothingEndsACallWithoutTheOwnerTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(ownerIsLost)
      .expect(answered and s.audio == "first")
      .then(forsakenCloses)
      .fail()
}

module late_decline {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("decline_spares_an_answered_call"),
  ).* from "./call_service"

  run declineEndsTheCallOfAPersonTest =
    init
      .then(endByRequest("first"))
      .then(becomesActive)
      .then(requestEndsTheCall)
      .expect(not(onlyWhoAnsweredEnds))
}

module owner_ends_any_call {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("owner_spares_a_persons_call"),
  ).* from "./call_service"

  run serviceEndsTheCallOfAPersonTest =
    init
      .then(answer("first"))
      .then(becomesActive)
      .then(phoneDecides)
      .then(resultNeverComes)
      .then(phoneSaysWhoAnswered)
      .then(nobodyCame)
      .then(endWorks)
      .expect(not(onlyWhoAnsweredEnds))
}

module anyone_takes {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("take_needs_the_right"),
  ).* from "./call_service"

  run clientWithoutTheRightTakesTheCallTest =
    init
      .then(answer("second"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(take("first"))
      .expect(not(onlyWhoMayTakesAHeldCall))
}

module take_from_nobody {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("take_needs_a_holder"),
  ).* from "./call_service"

  run clientTakesTheCallOfAPersonTest =
    init
      .then(becomesActive)
      .then(take("second"))
      .expect(not(onlyWhoMayTakesAHeldCall))
}

module take_beside_an_end {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("take_spares_an_ending_call"),
  ).* from "./call_service"

  run lateEndEndsTheCallOfTheTakerTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(endByRequest("first"))
      .then(take("second"))
      .then(requestEndsTheCall)
      .expect(not(onlyWhoAnsweredEnds))
}

module old_websocket_stays {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("take_closes_the_old_websocket"),
  ).* from "./call_service"

  run clientHearsTheCallOfTheTakerTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(take("second"))
      .expect(not(onlyTheHolderHears))
      .then(replacedCloses)
      .fail()
}

module take_starts_the_wait_anew {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("take_keeps_the_wait"),
  ).* from "./call_service"

  run takeCallsOffTheWaitTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(take("second"))
      .expect(not(onlyAudioStopsTheWait))
      .then(nobodyCame)
      .fail()
}

module each_take_adds_time {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("no_later_take_adds_time"),
  ).* from "./call_service"

  run clientsTakeTheCallPastItsTimeTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(take("second"))
      .then(timePasses)
      .then(take("third"))
      .expect(not(s.late))
      .then(timeIsUp)
      .fail()
}

module sent_end_stays {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("an_end_without_effect_is_over"),
  ).* from "./call_service"

  run endWithoutEffectKeepsTheCallFromATakeTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(endByRequest("first"))
      .then(requestHasNoEffect)
      .fail()
}

module as_coded {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set(),
  ).* from "./call_service"

  run anotherClientGetsNoCallTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("second"))
      .fail()

  run anotherClientEndsNoCallTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(endByRequest("second"))
      .fail()

  run personWhoPicksUpDuringADeclineKeepsTheCallTest =
    init
      .then(endByRequest("first"))
      .then(becomesActive)
      .then(requestHasNoEffect)
      .expect(and { s.phase == "active", s.asked == "nothing" })
      .then(endByRequest("first"))
      .fail()

  run serviceLetsGoOfTheCallOfAPersonTest =
    init
      .then(answer("first"))
      .then(becomesActive)
      .then(phoneDecides)
      .then(resultNeverComes)
      .then(phoneSaysWhoAnswered)
      .then(nobodyCame)
      .then(ownerRefusesTheEnd)
      .expect(and { s.phase == "active", s.holder == NOBODY, not(s.timed) })

  run secondWebsocketTakesThePlaceTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(connect("first"))
      .then(replacedCloses)
      .expect(s.vacant)
      .then(audioOpens)
      .expect(and { s.audio == "first", not(s.vacant), aHeldCallIsServed })

  run callWithoutAWebsocketEndsTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(nobodyCame)
      .then(endHasNoEffect)
      .then(endWorks)
      .expect(s.phase == "ended")

  run callEndsAtItsTimeTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(timePasses)
      .then(timeIsUp)
      .then(endHasNoEffect)
      .then(endWorks)
      .expect(s.phase == "ended")

  run deniedNumberKeepsItsCallTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(deny)
      .then(websocketCloses)
      .then(connect("first"))
      .then(audioOpens)
      .expect(s.audio == "first")

  run deniedNumberRingsOnTest =
    init
      .then(deny)
      .then(answer("first"))
      .fail()

  run clientWhoWasRefusedEndsNothingTest =
    init
      .then(answer("first"))
      .then(connect("first"))
      .then(becomesActive)
      .then(phoneDecides)
      .then(resultArrives)
      .then(endOverTheWebsocket)
      .fail()

  run callOutlivesTheOwnerConnectionTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(ownerIsLost)
      .then(forsakenCloses)
      .expect(s.audio == NOBODY)
      .then(ownerIsBack)
      .then(endWorks)
      .expect(s.phase == "ended")

  run ownerEndsTheCallOfAServiceThatDiedTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(serviceDies)
      .then(ownerEnds)
      .expect(s.phase == "ended")

  run lostAnswerBringsBackACallThatRingsTest =
    init
      .then(answer("first"))
      .then(ownerIsLost)
      .then(ownerIsBack)
      .then(phoneSaysWhoAnswered)
      .then(ownerRefusesTheEnd)
      .then(answer("second"))
      .expect(s.holder == "second")

  run ringingCallComesBackWithTheOwnerTest =
    init
      .then(ownerIsLost)
      .then(ownerIsBack)
      .then(answer("second"))
      .expect(s.holder == "second")

  run takeMovesTheCallTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(take("second"))
      .expect(s.holder == "second")
      .then(replacedCloses)
      .expect(s.vacant)
      .then(audioOpens)
      .expect(and { s.audio == "second", not(s.vacant) })
      .then(take("third"))
      .then(replacedCloses)
      .then(audioOpens)
      .expect(s.audio == "third")

  run clientWithoutTheRightTakesNothingTest =
    init
      .then(answer("second"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(take("first"))
      .fail()

  run ringingCallIsNotTakenTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(take("second"))
      .fail()

  run callOfAPersonIsNotTakenTest =
    init
      .then(becomesActive)
      .then(take("second"))
      .fail()

  run callThatItsHolderEndsIsNotTakenTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(endByRequest("first"))
      .then(take("second"))
      .fail()

  run callThatTheServiceEndsIsNotTakenTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(nobodyCame)
      .then(take("second"))
      .fail()

  run endWithoutEffectLeavesTheCallToATakeTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(endByRequest("first"))
      .then(requestHasNoEffect)
      .then(take("second"))
      .expect(s.holder == "second")

  run clientWhoLostTheCallEndsNothingTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(take("second"))
      .then(endOverTheWebsocket)
      .fail()

  run takeWithoutAudioKeepsTheWaitTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(take("second"))
      .then(nobodyCame)
      .then(endWorks)
      .expect(s.phase == "ended")

  run laterTakeAddsNoTimeTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(timePasses)
      .then(take("second"))
      .expect(not(s.late))
      .then(timePasses)
      .then(take("third"))
      .then(timeIsUp)
      .then(endWorks)
      .expect(s.phase == "ended")
}
