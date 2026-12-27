module token_is_enough {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("the_service_checks_the_hold"),
  ).* from "./call_identity"

  run endOfAnEarlierHoldEndsTheCallOfAnotherProgramTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(takes("a2", 3, 1))
      .then(ends("a1", { value: 1, id: 1, runs: 1 }))
      .expect(not(anOldHoldEndsNothingAndCarriesNoAudio))

  run endOfAnEarlierHoldEndsALaterHoldOfTheSameProgramTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(takes("a1", 2, 1))
      .then(ends("a1", { value: 1, id: 1, runs: 1 }))
      .expect(not(anOldHoldEndsNothingAndCarriesNoAudio))

  run websocketOfAnEarlierHoldHearsTheCallOfAnotherProgramTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(takes("a2", 3, 1))
      .then(opens("a1", { value: 1, id: 1, runs: 1 }))
      .expect(not(anOldHoldEndsNothingAndCarriesNoAudio))
}

module end_turns_away {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("an_end_declines_nothing"),
  ).* from "./call_identity"

  run endAfterARefusedAnswerDeclinesTheCallTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(phoneRefuses)
      .then(ends("a1", { value: 1, id: 1, runs: 1 }))
      .expect(not(anEndDeclinesNothing) and s.ended == TurnedAway)
}

module websocket_outlives_its_hold {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("a_new_hold_closes_the_websocket"),
  ).* from "./call_identity"

  run websocketOfTheEarlierHoldCarriesTheAudioOfTheNextTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(opens("a1", { value: 1, id: 1, runs: 1 }))
      .then(takes("b1", 1, 1))
      .expect(not(anOldHoldEndsNothingAndCarriesNoAudio))
}

module key_holds_again {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("a_key_makes_one_hold"),
  ).* from "./call_identity"

  run lateAnswerHoldsTheCallASecondTimeTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(phoneRefuses)
      .then(answers("a1", 1, 1))
      .expect(not(aKeyMakesOneHold))
}

module hold_values_start_anew {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("a_hold_is_new_in_every_run", "a_request_names_its_run"),
  ).* from "./call_identity"

  run endOfAnEarlierRunEndsACallOfThisRunTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(restarts)
      .then(rings)
      .then(answers("b1", 1, 2))
      .then(ends("a1", { value: 1, id: 1, runs: 1 }))
      .expect(and { not(anOldHoldEndsNothingAndCarriesNoAudio), not(aRequestActsInItsRunAlone) })
}

module run_is_not_named {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("a_request_names_its_run"),
  ).* from "./call_identity"

  run sameRequestHoldsAgainAfterARestartTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(phoneRefuses)
      .then(restarts)
      .then(rings)
      .then(answers("a1", 1, 1))
      .expect(and { s.holds == 2, not(aKeyMakesOneHold), not(aRequestActsInItsRunAlone) })

  run declineOfAnEarlierRunDeclinesACallOfThisRunTest =
    init
      .then(rings)
      .then(restarts)
      .then(rings)
      .then(declines("b1", 1))
      .expect(and { s.ended == TurnedAway, not(aRequestActsInItsRunAlone) })

  run givenUpRequestHoldsNothingInItsRunTest =
    init
      .then(rings)
      .then(givesUp("a1", 1, 1))
      .then(answers("a1", 1, 1))
      .fail()

  run givenUpRequestOfAnEarlierRunHoldsTest =
    init
      .then(rings)
      .then(givesUp("a1", 1, 1))
      .then(restarts)
      .then(rings)
      .then(answers("a1", 1, 1))
      .expect(and { not(aGivenUpKeyHoldsNothing), not(aRequestActsInItsRunAlone) })

  run holdOfAnEarlierRunIsStillRefusedByItsValueTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(restarts)
      .then(rings)
      .then(answers("b1", 1, 2))
      .then(ends("a1", { value: 1, id: 1, runs: 1 }))
      .fail()
}

module given_up_key_holds {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("a_given_up_key_is_spent"),
  ).* from "./call_identity"

  run lateAnswerHoldsAfterItWasGivenUpTest =
    init
      .then(rings)
      .then(givesUp("a1", 1, 1))
      .then(answers("a1", 1, 1))
      .expect(and { s.held != Unheld, not(aGivenUpKeyHoldsNothing) })
}

module used_keys_go_with_the_call {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("used_keys_outlive_the_call"),
  ).* from "./call_identity"

  run lateAnswerHoldsWhenTheCallRingsAgainTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(ownerIsLost)
      .then(ringsAgain)
      .then(answers("a1", 1, 1))
      .expect(not(aKeyMakesOneHold))

  run givenUpAnswerHoldsWhenTheCallRingsAgainTest =
    init
      .then(rings)
      .then(givesUp("a1", 1, 1))
      .then(ownerIsLost)
      .then(ringsAgain)
      .then(answers("a1", 1, 1))
      .expect(not(aGivenUpKeyHoldsNothing))
}

module hold_before_the_end {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("the_end_of_a_call_is_judged_before_its_hold"),
  ).* from "./call_identity"

  run endThatWorkedIsRefusedWhenItIsSentAgainTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(ends("a1", { value: 1, id: 1, runs: 1 }))
      .expect(and {
        s.judged("a1", EndWith({ value: 1, id: 1, runs: 1 })) == Refused("not_held"),
        not(anEndThatWorkedSaysSoAgain),
      })
}

module any_hold_of_the_token {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("a_program_uses_its_own_hold"),
  ).* from "./call_identity"

  run programEndsTheCallOfAnotherProgramWithItsTokenTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(ends("a2", { value: 1, id: 1, runs: 1 }))
      .expect(not(aProgramUsesItsOwnHold))
}

module dialing_call_is_mine {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("a_call_is_known_by_its_dial_key"),
  ).* from "./call_identity"

  run programTakesTheDialOfAnotherProgramForItsOwnTest =
    init
      .then(sendsDial("a1", 1))
      .then(sendsDial("a2", 3))
      .then(dials("a2", 3))
      .then(takesForItsDial("a1"))
      .expect(not(aDialIsItsProgramsAlone))
}

module dial_key_for_all {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("the_dial_key_is_its_clients_alone"),
  ).* from "./call_identity"

  run clientTakesTheDialOfAnotherClientForItsOwnTest =
    init
      .then(sendsDial("a1", 1))
      .then(sendsDial("b1", 1))
      .then(dials("a1", 1))
      .then(takesForItsDial("b1"))
      .expect(not(aDialIsItsProgramsAlone))
}

module as_written {
  import call_identity(
    PROGRAMS = Set("a1", "a2", "b1"),
    CLIENT = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    KEYS = Map("a1" -> Set(1, 2), "a2" -> Set(3), "b1" -> Set(1)),
    TAKERS = Set("b"),
    DIALERS = Set("a"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set(),
  ).* from "./call_identity"

  run endOfAnEarlierHoldIsRefusedTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(takes("a2", 3, 1))
      .then(ends("a1", { value: 1, id: 1, runs: 1 }))
      .fail()

  run endOfTheHoldEndsTheCallTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(takes("a2", 3, 1))
      .then(ends("a2", { value: 2, id: 2, runs: 1 }))
      .expect(and { s.ended == HungUp, anOldHoldEndsNothingAndCarriesNoAudio })

  run endOfAnEarlierHoldOfTheSameProgramIsRefusedTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(takes("a1", 2, 1))
      .expect(reachedSecondHoldOfAProgram)
      .then(ends("a1", { value: 1, id: 1, runs: 1 }))
      .fail()

  run endAfterARefusedAnswerIsRefusedTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(phoneRefuses)
      .then(ends("a1", { value: 1, id: 1, runs: 1 }))
      .fail()

  run declineEndsACallThatNobodyHoldsTest =
    init
      .then(rings)
      .then(declines("b1", 1))
      .expect(and { s.ended == TurnedAway, anEndDeclinesNothing })

  run declineOfAHeldCallIsRefusedTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(declines("b1", 1))
      .fail()

  run websocketOfAnEarlierHoldIsClosedAndRefusedTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(opens("a1", { value: 1, id: 1, runs: 1 }))
      .then(takes("b1", 1, 1))
      .expect(s.audio == Silent)
      .then(opens("a1", { value: 1, id: 1, runs: 1 }))
      .fail()

  run sameKeyHoldsOnceTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(phoneRefuses)
      .then(answers("a1", 1, 1))
      .fail()

  run newKeyHoldsAgainTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(phoneRefuses)
      .then(answers("a1", 2, 1))
      .expect(and { reachedSecondHoldOfAProgram, aKeyMakesOneHold })

  run sameKeyTakesNothingFromItsOwnHoldTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(takes("a1", 1, 1))
      .fail()

  run programWithTheSameTokenTakesWithoutTheRightTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(takes("a2", 3, 1))
      .expect(s.holdOf().exists(hold => hold.maker == "a2" and hold.way == TookWithinItsClient))

  run clientWithoutTheRightTakesNothingFromAnotherClientTest =
    init
      .then(rings)
      .then(answers("b1", 1, 1))
      .then(connects)
      .then(takes("a1", 1, 1))
      .fail()

  run ringingCallIsNotTakenTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(takes("b1", 1, 1))
      .fail()

  run holdOfAnEarlierRunIsRefusedTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(restarts)
      .then(rings)
      .then(answers("b1", 1, 2))
      .expect(and {
        s.holdOf().exists(hold => hold.value == 2),
        s.judged("a1", EndWith({ value: 1, id: 1, runs: 1 })) == Refused("another_run"),
      })
      .then(ends("a1", { value: 1, id: 1, runs: 1 }))
      .fail()

  run requestOfAnEarlierRunHoldsNothingTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(phoneRefuses)
      .then(restarts)
      .then(rings)
      .expect(s.judged("a1", Answer(named("a1", 1, 1))) == Refused("another_run"))
      .then(answers("a1", 1, 1))
      .fail()

  run requestOfTheLaterRunHoldsTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(restarts)
      .then(rings)
      .then(answers("a1", 2, 2))
      .expect(and { reachedHoldOfALaterRun, aKeyMakesOneHold, aRequestActsInItsRunAlone })

  run declineOfAnEarlierRunDeclinesNothingTest =
    init
      .then(rings)
      .then(restarts)
      .then(rings)
      .expect(s.judged("b1", Decline(1)) == Refused("another_run"))
      .then(declines("b1", 1))
      .fail()

  run runIsJudgedBeforeTheCallTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(restarts)
      .expect(and {
        s.judged("a1", EndWith({ value: 1, id: 1, runs: 1 })) == Refused("another_run"),
        s.judged("a1", Answer(named("a1", 2, 2))) == Refused("not_found"),
      })

  run givenUpAnswerHoldsNothingLaterTest =
    init
      .then(rings)
      .expect(s.judged("a1", GiveUp(named("a1", 1, 1))) == Refused("not_held"))
      .then(givesUp("a1", 1, 1))
      .expect(and {
        reachedGivenUpKey,
        s.judged("a1", Answer(named("a1", 1, 1))) == Refused("not_held"),
      })
      .then(answers("a1", 1, 1))
      .fail()

  run usedAndGivenUpKeysHoldNothingWhenTheCallRingsAgainTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(ownerIsLost)
      .then(givesUp("a1", 2, 1))
      .then(ringsAgain)
      .expect(and {
        s.judged("a1", Answer(named("a1", 1, 1))) == Refused("not_held"),
        s.judged("a1", Answer(named("a1", 2, 1))) == Refused("not_held"),
        s.judged("a2", Answer(named("a2", 3, 1))) == Acts,
      })

  run newKeyAnswersAfterAnotherWasGivenUpTest =
    init
      .then(rings)
      .then(givesUp("a1", 1, 1))
      .then(answers("a1", 2, 1))
      .expect(and { s.held != Unheld, aGivenUpKeyHoldsNothing })

  run givenUpRequestOfAnEarlierRunHoldsNothingTest =
    init
      .then(rings)
      .then(givesUp("a1", 1, 1))
      .then(restarts)
      .then(rings)
      .then(answers("a1", 1, 1))
      .fail()

  run giveUpEndsTheCallThatItsKeyHoldsTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .expect(s.judged("a1", GiveUp(named("a1", 1, 1))) == Acts)
      .then(givesUp("a1", 1, 1))
      .expect(and { s.ended == HungUp, anEndDeclinesNothing })

  run giveUpOfAnotherKeyEndsNothingTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(givesUp("a2", 3, 1))
      .expect(and { s.phase == Active, s.holdOf().exists(hold => hold.maker == "a1") })
      .then(takes("a2", 3, 1))
      .fail()

  run giveUpDeclinesNothingTest =
    init
      .then(rings)
      .then(givesUp("a1", 1, 1))
      .expect(and { s.phase == Ringing, s.held == Unheld, anEndDeclinesNothing })

  run requestForACallThatIsOverHasOneAnswerTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(takes("a2", 3, 1))
      .then(ends("a2", { value: 2, id: 2, runs: 1 }))
      .expect(and {
        reachedEndThatWorked,
        anEndThatWorkedSaysSoAgain,
        s.judged("a2", EndWith({ value: 2, id: 2, runs: 1 })) == IsOver,
        s.judged("a1", EndWith({ value: 1, id: 1, runs: 1 })) == IsOver,
        s.judged("a1", GiveUp(named("a1", 1, 1))) == IsOver,
        s.judged("b1", Decline(1)) == IsOver,
        s.judged("b1", Answer(named("b1", 1, 1))) == Refused("ended"),
        s.judged("a1", Answer(named("a1", 1, 1))) == Refused("ended"),
        s.judged("a2", OpenWith({ value: 2, id: 2, runs: 1 })) == Refused("ended"),
      })

  run answerAndDeclineNameTheStateBeforeTheHolderTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .expect(and {
        s.judged("b1", Decline(1)) == Refused("held_by_another"),
        s.judged("a2", Decline(1)) == Refused("held_by_another"),
        s.judged("b1", Answer(named("b1", 1, 1))) == Refused("held_by_another"),
        s.judged("a2", Answer(named("a2", 3, 1))) == Refused("held_by_another"),
      })
      .then(connects)
      .expect(and {
        s.judged("b1", Decline(1)) == Refused("not_ringing"),
        s.judged("b1", Answer(named("b1", 1, 1))) == Refused("not_ringing"),
      })

  run takeNamesTheHolderThenTheRightThenTheStateTest =
    init
      .then(rings)
      .expect(s.judged("b1", Take(named("b1", 1, 1))) == Refused("not_held"))
      .then(answers("b1", 1, 1))
      .expect(s.judged("a1", Take(named("a1", 1, 1))) == Refused("held_by_another"))
      .then(phoneRefuses)
      .then(answers("a1", 1, 1))
      .expect(and {
        s.judged("b1", Take(named("b1", 1, 1))) == Refused("not_held"),
        s.judged("a2", Take(named("a2", 3, 1))) == Refused("not_active"),
      })

  run repeatedAnswerOfTheHolderChangesNothingTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .expect(s.judged("a1", Answer(named("a1", 1, 1))) == Same)
      .then(answers("a1", 1, 1))
      .fail()

  run sameKeyOpensTheWebsocketOfItsHoldTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .expect(s.judged("a1", Take(named("a1", 1, 1))) == Same)
      .then(opens("a1", { value: 1, id: 1, runs: 1 }))
      .expect(and { s.audio == Carries(1), s.holds == 1 })

  run programUsesNoHoldOfAnotherProgramTest =
    init
      .then(rings)
      .then(answers("a1", 1, 1))
      .then(connects)
      .then(ends("a2", { value: 1, id: 1, runs: 1 }))
      .fail()

  run dialOfAnotherProgramIsNotTakenForItsOwnTest =
    init
      .then(sendsDial("a1", 1))
      .then(sendsDial("a2", 3))
      .then(dials("a2", 3))
      .expect(reachedDialOfAnotherProgram)
      .then(takesForItsDial("a1"))
      .fail()

  run dialIsKnownByItsKeyAndHeldFromTheStartTest =
    init
      .then(sendsDial("a1", 1))
      .then(sendsDial("a2", 3))
      .then(dials("a2", 3))
      .then(takesForItsDial("a2"))
      .expect(aDialIsItsProgramsAlone)
      .then(opens("a2", { value: 1, id: 1, runs: 1 }))
      .expect(s.audio == Carries(1))

  run dialOfAnotherClientShowsNoKeyTest =
    init
      .then(sendsDial("a1", 1))
      .then(sendsDial("b1", 1))
      .then(dials("a1", 1))
      .then(takesForItsDial("b1"))
      .fail()

  run dialThatWasTakenIsStillItsDialersTest =
    init
      .then(sendsDial("a1", 1))
      .then(dials("a1", 1))
      .then(connects)
      .then(takes("b1", 1, 1))
      .then(takesForItsDial("a1"))
      .expect(aDialIsItsProgramsAlone)

  run clientWithoutTheRightDialsNothingTest =
    init
      .then(sendsDial("b1", 1))
      .then(dials("b1", 1))
      .fail()

  run keyOfADialOutlivesARestartTest =
    init
      .then(sendsDial("a1", 1))
      .then(dials("a1", 1))
      .then(restarts)
      .then(dials("a1", 1))
      .fail()
}
