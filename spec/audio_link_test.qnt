module up_by_default {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("down_by_default")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run theLinkIsUpForNobodyTest =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .expect(not(theLinkHasAReason))
      .then(personDials("a"))
      .expect(aPersonIsOnTheHost(s))
}

module radio_stays_on {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("radio_is_off")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run thePhoneConnectsByItselfTest =
    bonded
      .then(phoneConnects)
      .expect(not(theLinkHasAReason))
}

module both_sides_open {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("only_the_host_opens")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAnswerWaitsForAPhoneThatIsSilentTest =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(phoneOpensFirst)
      .expect(and { ready(s), wants(s), not(s.link) })
      .then(helperConnects)
      .fail()
}

module answers_at_once {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("answer_waits")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAnsweredCallHasNoAudioTest =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .expect(and { not(noAnswerWithoutTheLink), not(heard(s)) })
}

module keeps_the_last_wish {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("unknown_is_down")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAdaptersCall =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(ownerAnswers)

  run aCallThatTheOwnerCannotSeeStaysOnTheHostTest =
    anAdaptersCall
      .then(usbBreaks)
      .then(personDials("b"))
      .expect(aPersonIsOnTheHost(s))
      .then(ownerNotices)
      .fail()

  run theOwnerRepeatsItsLastWishTest =
    anAdaptersCall
      .then(usbBreaks)
      .then(personDials("b"))
      .expect(aPersonIsOnTheHost(s))
      .then(wishExpires)
      .fail()
}

module no_word_of_a_dialed_call {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("dialing_is_reported")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAdaptersCall =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(ownerAnswers)

  run aDialedCallStaysOnTheHostTest =
    anAdaptersCall
      .then(personDials("b"))
      .expect(aPersonIsOnTheHost(s))
      .then(ownerNotices)
      .fail()
}

module no_word_of_an_apps_call {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("app_calls_are_reported")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAdaptersCall =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(ownerAnswers)

  run anAppsCallStaysOnTheHostTest =
    anAdaptersCall
      .then(personTakesAnAppsCall("b"))
      .expect(aPersonIsOnTheHost(s))
      .then(ownerNotices)
      .fail()
}

module the_wish_lasts {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("the_wish_expires")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAdaptersCall =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(ownerAnswers)

  run aHungOwnerKeepsAPersonOnTheHostTest =
    anAdaptersCall
      .then(personDials("b"))
      .expect(aPersonIsOnTheHost(s))
      .then(wishExpires)
      .fail()
}

module ends_the_held_call {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("a_held_call_waits")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAdaptersCall =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(ownerAnswers)

  run aPersonsCallEndsTheHeldOneTest =
    anAdaptersCall
      .then(personDials("b"))
      .then(ownerEnds("a"))
      .expect(not(aHeldCallOutlivesAPersonsCall))
}

module pairs_at_any_time {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("a_pairing_waits_for_a_call")).* from "./audio_link"

  run aPairingStartsWhileAPersonDialsTest =
    init
      .then(personDials("a"))
      .then(ownerPairs)
      .expect(not(noPairingStartsInACall))
}

module waits_for_a_drop {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("silence_ends")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAdaptersCall =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(ownerAnswers)

  run aHungHelperKeepsTheCallTest =
    anAdaptersCall
      .then(hostHangs)
      .expect(not(heard(s)))
      .then(ownerEnds("a"))
      .fail()
}

module a_hold_counts_as_audio {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("a_hold_is_silence")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAdaptersCall =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(ownerAnswers)

  run aCallLeftOnHoldNeverEndsTest =
    anAdaptersCall
      .then(personDials("b"))
      .then(callEnds("b"))
      .expect(and { s.link, not(heard(s)), not(s.someCall(PERSONS)) })
      .then(ownerEnds("a"))
      .fail()
}

module the_mode_explains_a_hold {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("the_mode_explains_no_hold")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAdaptersCall =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(ownerAnswers)

  run aCallLeftOnHoldByAnAppNeverEndsTest =
    anAdaptersCall
      .then(personTakesAnAppsCall("b"))
      .then(callEnds("b"))
      .expect(not(s.someCall(PERSONS)))
      .then(ownerEnds("a"))
      .fail()
}

module never_tested {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("tests")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run aFaultHidesUntilACallTest =
    bonded
      .then(bondIsLost)
      .expect(not(ready(s)))
      .then(testStarts)
      .fail()
}

module refuses_without_the_host {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("an_answer_waits_for_the_host")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAnswerIsRefusedWhileTheHelperStartsTest =
    bonded
      .then(hostDies)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerRefuses)
      .expect(not(noAnswerIsRefusedInHaste))
}

module forgets_the_bond {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("a_failed_run_keeps_the_bond")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAnswerIsRefusedAfterAFailedRunTest =
    bonded
      .then(aRunFails)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerRefuses)
      .expect(not(noAnswerIsRefusedInHaste))
}

module designed {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set()).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAdaptersCall =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(ownerAnswers)

  run theAnswerWaitsForTheLinkTest =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .expect(s.calls.get("a") == "ringing")
      .then(ownerNotices)
      .then(helperConnects)
      .then(ownerAnswers)
      .expect(heard(s))

  run anAnswerOutlivesAPhoneThatOpensFirstTest =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(phoneOpensFirst)
      .then(helperConnects)
      .then(ownerAnswers)
      .expect(heard(s))

  run theAnswerWaitsForAHelperThatStartsTest =
    bonded
      .then(hostDies)
      .then(aRunFails)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(hostRepairsItself)
      .then(helperConnects)
      .then(ownerAnswers)
      .expect(heard(s))

  run noAnswerIsRefusedWhileTheHelperStartsTest =
    bonded
      .then(hostDies)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerRefuses)
      .fail()

  run anAnswerWhoseHelperStaysAwayFailsTest =
    bonded
      .then(hostDies)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(theTimeIsUp)
      .expect(s.calls.get("a") == "ringing" and noAnswerIsRefusedInHaste)

  run theAnswerIsRefusedWithoutTheBondTest =
    init
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerRefuses)
      .expect(s.calls.get("a") == "ringing")
      .then(personPicksUp("a"))
      .expect(not(aPersonIsOnTheHost(s)))

  run aPersonIsFasterThanTheAnswerTest =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(personPicksUp("a"))
      .expect(aPersonIsOnTheHost(s))
      .then(ownerAnswers)
      .expect(s.calls.get("a") == "person")
      .then(ownerNotices)
      .then(helperLetsGo)
      .expect(not(aPersonIsOnTheHost(s)))

  run theCallerGivesUpWhileTheLinkComesUpTest =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(callEnds("a"))
      .then(ownerRefuses)
      .then(ownerNotices)
      .expect(not(s.wanted))
      .then(helperConnects)
      .fail()

  run aSecondCallThatRingsLeavesTheLinkTest =
    anAdaptersCall
      .then(rings("b"))
      .expect(heard(s))
      .then(ownerNotices)
      .fail()

  run theHeldCallGoesOnAfterAPersonsCallTest =
    anAdaptersCall
      .then(personDials("b"))
      .then(ownerNotices)
      .then(helperLetsGo)
      .expect(and { s.calls.get("a") == "held", not(aPersonIsOnTheHost(s)) })
      .then(dialedCallIsAnswered("b"))
      .then(callEnds("b"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(phoneResumes("a"))
      .expect(heard(s))

  run aHeldCallDoesNotEndDuringAPersonsCallTest =
    anAdaptersCall
      .then(personDials("b"))
      .then(ownerNotices)
      .then(helperLetsGo)
      .then(ownerEnds("a"))
      .fail()

  run anAppsCallTakesTheLinkDownTest =
    anAdaptersCall
      .then(personTakesAnAppsCall("b"))
      .then(ownerNotices)
      .then(helperLetsGo)
      .expect(and { s.calls.get("a") == "held", not(aPersonIsOnTheHost(s)) })

  run noTestStartsDuringAnAppsCallTest =
    bonded
      .then(personTakesAnAppsCall("a"))
      .then(testStarts)
      .fail()

  run aHungOwnerLosesTheLinkTest =
    anAdaptersCall
      .then(personDials("b"))
      .then(wishExpires)
      .then(helperLetsGo)
      .expect(not(aPersonIsOnTheHost(s)))

  run aSecondAnswerIsRefusedTest =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(adapterAsks("a"))
      .fail()

  run aWithdrawnAnswerLeavesTheCallRingingTest =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerNotices)
      .then(adapterWithdraws)
      .then(ownerNotices)
      .expect(and { s.calls.get("a") == "ringing", not(s.wanted) })

  run aDeclinedCallEndsBeforeItsAnswerTest =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(adapterDeclines)
      .expect(and { s.calls.get("a") == "none", s.asked == NOBODY })

  run aCallOnHoldEndsWhileTheLinkIsUpTest =
    anAdaptersCall
      .then(personDials("b"))
      .then(callEnds("b"))
      .expect(s.link)
      .then(ownerEnds("a"))
      .expect(s.calls.get("a") == "none")

  run aCallOnHoldAfterAnAppsCallTest =
    anAdaptersCall
      .then(personTakesAnAppsCall("b"))
      .then(ownerNotices)
      .then(helperLetsGo)
      .then(callEnds("b"))
      .expect(not(wants(s)))
      .then(phoneResumes("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .expect(heard(s))

  run usbGoesAndTheLinkGoesTest =
    anAdaptersCall
      .then(usbBreaks)
      .then(ownerNotices)
      .then(helperLetsGo)
      .then(personDials("b"))
      .expect(not(aPersonIsOnTheHost(s)))
      .then(graceIsOver("a"))
      .expect(s.calls.get("a") == "none")

  run aRestartOfTheOwnerLeavesAPersonsCallAloneTest =
    bonded
      .then(rings("a"))
      .then(personPicksUp("a"))
      .then(ownerRestarts)
      .then(usbReturns)
      .expect(not(wants(s)))
      .then(ownerEnds("a"))
      .fail()

  run aDialEndsTheTestTest =
    bonded
      .then(testStarts)
      .then(ownerNotices)
      .then(helperConnects)
      .then(personDials("a"))
      .expect(aPersonIsOnTheHost(s))
      .then(ownerNotices)
      .then(helperLetsGo)
      .expect(not(aPersonIsOnTheHost(s)))

  run aTestFindsTheFaultTest =
    bonded
      .then(bondIsLost)
      .then(testStarts)
      .then(testFails)
      .expect(s.finding)
      .then(ownerPairs)
      .then(testStarts)
      .then(ownerNotices)
      .then(helperConnects)
      .then(testPasses)
      .expect(not(s.finding))
}
