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
      .then(phoneRefuses)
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

  run endLeavesBeforeThePhoneTookTheAnswerTest =
    init
      .then(answer("first"))
      .then(endByRequest("first"))
      .expect(not(noEndOvertakesItsAnswer))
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
      .expect(connected and s.audio == "first")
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
      .expect(and { connected, s.audio == "first", not(noAudioWithoutTheOwner) })
      .then(forsakenCloses)
      .fail()
}

module lost_owner_keeps_the_tail {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("lost_owner_drops_the_tail"),
  ).* from "./call_service"

  run whatWasOnItsWayOutlivesTheOwnerTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(otherPartyEnds)
      .then(endIsTold)
      .expect(and { s.tail, noAudioWithoutTheOwner })
      .then(ownerIsLost)
      .expect(and { s.tail, noAudioWithoutTheOwner, not(noTailWithoutTheOwner) })
}

module held_end_declines {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("a_held_end_declines_nothing"),
  ).* from "./call_service"

  run endOfAnAnswerThatThePhoneDidNotTakeDeclinesTheCallTest =
    init
      .then(answer("first"))
      .then(phoneRefuses)
      .then(resultNeverComes)
      .then(phoneSaysWhatItTook)
      .then(endByRequest("first"))
      .then(requestEndsTheCall)
      .expect(not(onlyWhoAnsweredEnds))

  run serviceDeclinesACallWhoseAnswerWasLostTest =
    init
      .then(answer("first"))
      .then(phoneRefuses)
      .then(resultNeverComes)
      .then(phoneSaysWhatItTook)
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

  run clientTakesACallThatNobodyHoldsTest =
    init
      .then(becomesActive)
      .then(take("second"))
      .expect(not(onlyWhoMayTakesAHeldCall))
}

module ending_call_is_somebodys {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("an_ending_call_is_nobodys"),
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

  run lateDeclineEndsTheCallOfAClientThatAnsweredTest =
    init
      .then(declineByRequest("first"))
      .then(requestStands)
      .then(answer("second"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(standingEndWorks)
      .expect(not(onlyWhoAnsweredEnds))
}

module end_goes_with_its_hold {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("an_end_is_the_calls"),
  ).* from "./call_service"

  run endOfAnAnswerThatWasLostEndsTheCallOfTheNextClientTest =
    init
      .then(answer("first"))
      .then(phoneRefuses)
      .then(resultNeverComes)
      .then(endByRequest("first"))
      .then(requestStands)
      .then(phoneSaysWhatItTook)
      .then(phoneTookNothing)
      .then(answer("second"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(standingEndWorks)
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

module take_leaves_the_audio {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("a_take_cuts_the_audio"),
  ).* from "./call_service"

  run clientThatLostTheCallStillHearsItTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(take("second"))
      .expect(and { s.audio == "first", s.holder == "second", not(onlyTheHolderHears) })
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

module refused_end_stays {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("a_refused_end_is_over"),
  ).* from "./call_service"

  run endThatThePhoneRefusedKeepsTheCallFromATakeTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(endByRequest("first"))
      .then(requestHasNoEffect)
      .fail()
}

module end_is_taken_back {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("an_end_is_not_taken_back"),
  ).* from "./call_service"

  run standingEndEndsTheCallOfTheTakerTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(endByRequest("first"))
      .then(requestStands)
      .then(take("second"))
      .then(standingEndWorks)
      .expect(not(onlyWhoAnsweredEnds))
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

  run declineEndsACallThatIsActiveByThenTest =
    init
      .then(declineByRequest("first"))
      .then(becomesActive)
      .then(requestEndsTheCall)
      .expect(s.phase == Ended and onlyWhoAnsweredEnds)

  run callThatIsActiveIsNotDeclinedTest =
    init
      .then(becomesActive)
      .then(declineByRequest("first"))
      .fail()

  run ownerEndsACallThatNobodyAnsweredTest =
    init
      .then(becomesActive)
      .then(ownerEnds)
      .expect(s.phase == Ended)

  run callThatConnectsAndThatNobodyHoldsIsEndedTest =
    init
      .then(becomesActive)
      .expect(and { s.seen == "on", s.holder == NOBODY })
      .then(endHasNoEffect)
      .then(endWorks)
      .expect(s.phase == Ended)

  run callOfADeniedNumberThatConnectsIsEndedTest =
    init
      .then(deny)
      .then(becomesActive)
      .then(endWorks)
      .expect(s.phase == Ended)

  run refusedAnswerLeavesAConnectedCallToTheServiceTest =
    init
      .then(answer("first"))
      .then(becomesActive)
      .then(phoneRefuses)
      .then(resultArrives)
      .expect(s.holder == NOBODY)
      .then(endWorks)
      .expect(s.phase == Ended)

  run callThatAClientIsAnsweringIsNotNobodysTest =
    init
      .then(answer("first"))
      .then(becomesActive)
      .then(endWorks)
      .fail()

  run endWithoutAHoldDeclinesNothingTest =
    init
      .then(endByRequest("first"))
      .fail()

  run declineEndsACallThatRingsTest =
    init
      .then(declineByRequest("first"))
      .expect(anEndDeclinesNothing)
      .then(requestEndsTheCall)
      .expect(s.phase == Ended)

  run declineOfAHeldCallIsRefusedTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(declineByRequest("second"))
      .fail()

  run holderDeclinesNothingTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(declineByRequest("first"))
      .fail()

  run declineEndsTheCallThatADeadServiceAnsweredTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(serviceDies)
      .then(serviceStarts)
      .then(ownerIsBack)
      .expect(and { s.holder == NOBODY, s.taken, s.phase == Ringing })
      .then(declineByRequest("second"))
      .then(becomesActive)
      .then(requestEndsTheCall)
      .expect(s.phase == Ended and onlyWhoAnsweredEnds)

  run declineOnItsWayKeepsTheCallFromAnAnswerTest =
    init
      .then(declineByRequest("second"))
      .then(answer("first"))
      .fail()

  run activeCallThatTheOwnerGaveNobodyIsLetGoTest =
    init
      .then(answer("first"))
      .then(phoneRefuses)
      .then(resultNeverComes)
      .then(phoneSaysWhatItTook)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .fail()

  run audioOfAnActiveCallThatTheOwnerGaveNobodyEndsTheHoldTest =
    init
      .then(answer("first"))
      .then(phoneRefuses)
      .then(resultNeverComes)
      .then(phoneSaysWhatItTook)
      .then(becomesActive)
      .then(connect("first"))
      .then(phoneTookNothing)
      .expect(and { s.holder == NOBODY, s.phase == Active })
      .then(endWorks)
      .expect(s.phase == Ended)

  run activeCallWhoseAnswerWasLostKeepsItsHolderTest =
    init
      .then(answer("first"))
      .then(phoneRefuses)
      .then(resultNeverComes)
      .then(becomesActive)
      .then(phoneSaysWhatItTook)
      .then(connect("first"))
      .then(audioOpens)
      .expect(s.audio == "first")

  run answerThatThePhoneDidNotTakeGivesTheCallBackTest =
    init
      .then(answer("first"))
      .then(phoneRefuses)
      .then(resultNeverComes)
      .expect(and { s.holder == "first", s.timed })
      .then(phoneSaysWhatItTook)
      .then(nobodyCame)
      .then(phoneTookNothing)
      .expect(and { s.phase == Ringing, s.holder == NOBODY, not(s.timed) })
      .then(answer("second"))
      .expect(s.holder == "second")

  run endOfAnAnswerThatThePhoneDidNotTakeGivesTheCallBackTest =
    init
      .then(answer("first"))
      .then(phoneRefuses)
      .then(resultNeverComes)
      .then(phoneSaysWhatItTook)
      .then(endByRequest("first"))
      .then(phoneTookNothing)
      .expect(and { s.holder == NOBODY, s.asked == "nothing" })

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
      .then(phoneRefuses)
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
      .expect(and { s.audio == NOBODY, s.seat == "first" })
      .then(forsakenCloses)
      .expect(s.seat == NOBODY)
      .then(ownerIsBack)
      .then(endWorks)
      .expect(s.phase == Ended)

  run whatWasOnItsWayEndsWithTheOwnerConnectionTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(otherPartyEnds)
      .then(endIsTold)
      .expect(and { s.tail, s.seat == "first", s.seen == "over" })
      .then(ownerIsLost)
      .expect(and { not(s.tail), s.seat == "first" })
      .then(tailIsRead)
      .fail()

  run whatWasOnItsWayIsReadWhileTheOwnerIsThereTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(take("second"))
      .expect(and { s.tail, s.audio == NOBODY })
      .then(tailIsRead)
      .expect(not(s.tail))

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
      .expect(and { s.seen == "on", s.holder == NOBODY })
      .then(phoneSaysWhatItTook)
      .then(answer("second"))
      .expect(s.holder == "second")

  run answeredCallThatComesBackIsEndedOnceItConnectsTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(ownerIsLost)
      .then(ownerIsBack)
      .expect(and { s.seen == "on", s.holder == NOBODY })
      .then(becomesActive)
      .then(endWorks)
      .expect(s.phase == Ended)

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

  run takeCutsTheAudioBeforeTheOldWebsocketClosesTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("first"))
      .then(audioOpens)
      .then(take("second"))
      .expect(and { s.audio == NOBODY, s.seat == "first", onlyTheHolderHears })
      .then(audioOpens)
      .fail()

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

  run callThatNobodyHoldsIsNotTakenTest =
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

  run endThatStandsIsAskedUntilTheCallIsOverTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(endByRequest("first"))
      .then(requestStands)
      .expect(and { s.ending == "asking", s.asked == "nothing" })
      .then(endHasNoEffect)
      .then(endWorks)
      .expect(s.phase == Ended and onlyWhoAnsweredEnds)

  run callWhoseEndStandsIsNotTakenTest =
    init
      .then(answer("first"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(endByRequest("first"))
      .then(requestStands)
      .then(endHasNoEffect)
      .then(take("second"))
      .fail()

  run callWhoseDeclineStandsIsNotAnsweredTest =
    init
      .then(declineByRequest("first"))
      .then(requestStands)
      .then(answer("second"))
      .fail()

  run declineThatStandsIsAskedUntilTheCallIsOverTest =
    init
      .then(declineByRequest("first"))
      .then(requestStands)
      .then(endHasNoEffect)
      .then(endWorks)
      .expect(s.phase == Ended and onlyWhoAnsweredEnds)

  run declineThatThePhoneRefusedLeavesTheCallToAnAnswerTest =
    init
      .then(declineByRequest("first"))
      .then(requestHasNoEffect)
      .then(answer("second"))
      .then(phoneDecides)
      .then(resultArrives)
      .expect(s.holder == "second")

  run endThatStandsOutlivesTheHoldThatThePhoneDidNotTakeTest =
    init
      .then(answer("first"))
      .then(phoneRefuses)
      .then(resultNeverComes)
      .then(endByRequest("first"))
      .then(requestStands)
      .then(phoneSaysWhatItTook)
      .then(phoneTookNothing)
      .expect(and { reachedEndThatOutlivesItsHold, not(mayAnswer("second")) })
      .then(endWorks)
      .expect(s.phase == Ended and onlyWhoAnsweredEnds)

  run declineOutlivesTheOwnerConnectionTest =
    init
      .then(declineByRequest("first"))
      .then(ownerIsLost)
      .then(ownerIsBack)
      .expect(and { reachedDeclineThatOutlivesTheOwner, not(mayAnswer("second")) })
      .then(endWorks)
      .expect(s.phase == Ended and onlyWhoAnsweredEnds)

  run endThatThePhoneRefusedLeavesTheCallToATakeTest =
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

  run oldWebsocketOfAClientThatTookTheCallBackEndsNothingTest =
    init
      .then(answer("second"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("second"))
      .then(audioOpens)
      .then(take("third"))
      .then(take("second"))
      .expect(and { s.holder == "second", s.seat == "second", s.stale })
      .then(endOverTheWebsocket)
      .fail()

  run newWebsocketOfAClientThatTookTheCallBackEndsItTest =
    init
      .then(answer("second"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("second"))
      .then(audioOpens)
      .then(take("third"))
      .then(take("second"))
      .then(replacedCloses)
      .expect(and { s.seat == "second", not(s.stale) })
      .then(endOverTheWebsocket)
      .then(endWorks)
      .expect(s.phase == Ended and onlyWhoAnsweredEnds)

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

module unheld_call_stays {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("a_call_that_nobody_holds_is_ended"),
  ).* from "./call_service"

  run lateCallIsLeftToRingTest =
    free
      .then(dial("first"))
      .then(dialResultNeverComes)
      .then(phoneDials)
      .then(endWorks)
      .fail()

  run connectedCallGoesOnWithoutAHolderTest =
    init
      .then(becomesActive)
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

module end_declines {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("an_end_declines_nothing"),
  ).* from "./call_service"

  run endOfAClientThatHoldsNothingDeclinesTest =
    init
      .then(endByRequest("first"))
      .expect(not(anEndDeclinesNothing))
      .then(requestEndsTheCall)
      .expect(s.phase == Ended)
}

module old_websocket_ends {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set("a_websocket_ends_only_its_hold"),
  ).* from "./call_service"

  run oldWebsocketOfAClientThatTookTheCallBackEndsItTest =
    init
      .then(answer("second"))
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(connect("second"))
      .then(audioOpens)
      .then(take("third"))
      .then(take("second"))
      .then(endOverTheWebsocket)
      .expect(not(onlyWhoAnsweredEnds))
}
