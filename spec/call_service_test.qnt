module last_answer_wins {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
    DIALERS = Set("first", "third"),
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
      .expect(and { s.phase == Active, s.asked == "nothing" })
      .then(endByRequest("first"))
      .fail()

  run endWithoutAHoldEndsTheCallThatADeadServiceAnsweredTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(serviceDies)
      .then(serviceStarts)
      .then(ownerIsBack)
      .expect(and { s.holder == NOBODY, s.taken, s.phase == Ringing })
      .then(endByRequest("second"))
      .then(becomesActive)
      .then(requestEndsTheCall)
      .expect(s.phase == Ended and onlyWhoAnsweredEnds)

  run endWithoutAHoldIsADeclineOnceThePhoneSaysThatNobodyAnsweredTest =
    init
      .then(answer("first"))
      .then(serviceDies)
      .then(serviceStarts)
      .then(ownerIsBack)
      .then(endByRequest("second"))
      .expect(not(declines))
      .then(phoneSaysWhoAnswered)
      .expect(declines)
      .then(becomesActive)
      .then(requestEndsTheCall)
      .fail()

  run endWithoutAHoldSparesTheCallThatAClientAnsweredLaterTest =
    init
      .then(endByRequest("second"))
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(requestEndsTheCall)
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
      .expect(and { s.phase == Active, s.holder == NOBODY, not(s.timed) })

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
      .expect(s.phase == Ended)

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
      .expect(s.phase == Ended)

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
      .expect(s.phase == Ended)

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
      .expect(s.phase == Ended)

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
      .expect(s.phase == Ended)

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
      .expect(s.phase == Ended)

  run clientWithoutTheRightDialsNothingTest =
    free
      .then(dial("second"))
      .fail()

  run noDialBesideACallTest =
    init
      .then(dial("first"))
      .fail()

  run sameKeyDialsOnceTest =
    free
      .then(dial("first"))
      .then(phoneRefusesTheDial)
      .then(dialResultArrives)
      .expect(and { s.dial == Failed, s.phase == Absent })
      .then(dial("first"))
      .fail()

  run restartedServiceDialsNothingAgainAndEndsTheCallTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(serviceDies)
      .then(serviceStarts)
      .expect(and { s.dial == Unknown, s.sends == 1 })
      .then(ownerIsBack)
      .then(endWorks)
      .expect(s.phase == Ended)

  run dialWithoutAnAnswerIsUnknownAndItsLateCallIsEndedTest =
    free
      .then(dial("first"))
      .then(dialResultNeverComes)
      .expect(s.dial == Unknown)
      .then(phoneDials)
      .expect(s.holder == NOBODY)
      .then(endWorks)
      .expect(s.phase == Ended)

  run dialingCallDoesNotWaitTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(dialResultArrives)
      .expect(and { s.dial == Placed, s.holder == "first", not(s.vacant) })
      .then(nobodyCame)
      .fail()

  run dialingCallIsNotTakenTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(dialResultArrives)
      .then(take("second"))
      .fail()

  run dialedCallIsTakenOnceItIsPickedUpTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(dialResultArrives)
      .then(connect("first"))
      .then(audioOpens)
      .then(pickedUp)
      .expect(and { s.timed, not(s.vacant) })
      .then(take("second"))
      .expect(s.holder == "second")
      .then(replacedCloses)
      .then(audioOpens)
      .expect(s.audio == "second")

  run pickedUpCallWithoutAudioWaitsTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(dialResultArrives)
      .then(pickedUp)
      .expect(s.vacant)
      .then(nobodyCame)
      .then(endWorks)
      .expect(s.phase == Ended)

  run pickedUpCallBesideAWebsocketWithoutAudioWaitsTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(dialResultArrives)
      .then(connect("first"))
      .then(pickedUp)
      .expect(s.vacant)
      .then(nobodyCame)
      .then(endWorks)
      .expect(s.phase == Ended)

  run answeredCallBesideAWebsocketWithoutAudioWaitsTest =
    init
      .then(answer("first"))
      .then(connect("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .expect(s.vacant)
      .then(nobodyCame)
      .then(endWorks)
      .expect(s.phase == Ended)

  run callThatEndsBeforeTheResultIsStillPlacedTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(otherPartyEnds)
      .then(dialResultArrives)
      .expect(and { s.dial == Placed, s.seen == "on" })
      .then(endIsTold)
      .expect(s.seen == "over")

  run dialerCancelsBeforeThePickupTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(dialResultArrives)
      .then(endByRequest("first"))
      .then(requestEndsTheCall)
      .expect(s.phase == Ended)

  run lostOwnerMakesASentDialUnknownTest =
    free
      .then(dial("first"))
      .then(ownerIsLost)
      .expect(s.dial == Unknown)
      .then(ownerIsBack)
      .then(dial("first"))
      .fail()
}

module anyone_dials {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("dial_needs_the_right"),
  ).* from "./call_service"

  run clientWithoutTheRightDialsTest =
    free
      .then(dial("second"))
      .expect(not(onlyWhoMayDials))
}

module same_key_dials_again {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("one_dial_for_one_key"),
  ).* from "./call_service"

  run sameKeyDialsTwiceTest =
    free
      .then(dial("first"))
      .then(phoneRefusesTheDial)
      .then(dialResultArrives)
      .then(dial("first"))
      .expect(not(oneSendForOneDial))
}

module restart_dials_again {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("a_restart_sends_nothing_again"),
  ).* from "./call_service"

  run restartedServiceDialsTwiceTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(serviceDies)
      .then(serviceStarts)
      .expect(not(oneSendForOneDial))
}

module silence_is_a_failure {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("an_unanswered_dial_is_unknown"),
  ).* from "./call_service"

  run failedDialRingsTest =
    free
      .then(dial("first"))
      .then(dialResultNeverComes)
      .then(phoneDials)
      .expect(not(aFailedDialPlacedNoCall))
}

module dialing_waits {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("dialing_does_not_wait"),
  ).* from "./call_service"

  run waitEndsACallThatNobodyPickedUpTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(dialResultArrives)
      .expect(not(onlyAnAnsweredCallWaits))
      .then(nobodyCame)
      .then(endWorks)
      .expect(s.phase == Ended)
}

module websocket_spares_the_wait {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("only_audio_spares_the_wait"),
  ).* from "./call_service"

  run websocketWithoutAudioSparesAPickedUpCallTheWaitTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(dialResultArrives)
      .then(connect("first"))
      .then(pickedUp)
      .expect(not(onlyAudioStopsTheWait))
      .then(nobodyCame)
      .fail()

  run websocketWithoutAudioSparesAnAnsweredCallTheWaitTest =
    init
      .then(answer("first"))
      .then(connect("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .expect(not(onlyAudioStopsTheWait))
      .then(nobodyCame)
      .fail()
}

module dialed_call_is_nobodys {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("a_dialed_call_is_its_dialers"),
  ).* from "./call_service"

  run dialedCallHasNoHolderTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(dialResultArrives)
      .expect(not(aDialedCallIsItsDialersFromTheStart))
}

module stray_call_stays {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("a_stray_call_is_ended"),
  ).* from "./call_service"

  run lateCallIsLeftToRingTest =
    free
      .then(dial("first"))
      .then(dialResultNeverComes)
      .then(phoneDials)
      .then(endWorks)
      .fail()

  run callOfADeadServiceIsLeftToRingTest =
    free
      .then(dial("first"))
      .then(phoneDials)
      .then(serviceDies)
      .then(serviceStarts)
      .then(ownerIsBack)
      .then(endWorks)
      .fail()
}

module end_is_judged_late {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("an_end_is_judged_before_a_later_answer"),
  ).* from "./call_service"

  run endWithoutAHoldEndsTheCallThatAClientAnsweredLaterTest =
    init
      .then(endByRequest("second"))
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .expect(s.holder == "first" and s.asked == "a decline")
      .then(requestEndsTheCall)
      .expect(not(onlyWhoAnsweredEnds))
}
