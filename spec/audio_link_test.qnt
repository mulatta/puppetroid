module up_for_a_call_only {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("up_between_calls")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run nothingTakesTheLinkUpBeforeACallTest =
    bonded
      .expect(isFree(s) and ready(s))
      .then(ownerNotices)
      .fail()

  run anAnswerHasToWaitTest =
    bonded
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerAnswers)
      .fail()
}

module up_in_a_persons_call {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("a_persons_call_takes_it_down")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run aPersonsCallStaysOnTheHostTest =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .then(rings("a"))
      .then(personPicksUp("a"))
      .expect(aPersonIsOnTheHost(s))
      .then(ownerNotices)
      .fail()
}

module radio_stays_on {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("radio_is_off")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run thePhoneConnectsInAPersonsCallTest =
    bonded
      .then(personDials("a"))
      .then(phoneConnects)
      .expect(and { not(theLinkComesUpOnlyWhenWanted), aPersonIsOnTheHost(s) })
}

module both_sides_open {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("only_the_host_opens")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run theLinkWaitsForAPhoneThatIsSilentTest =
    bonded
      .then(ownerNotices)
      .then(phoneOpensFirst)
      .expect(and { ready(s), wants(s), not(s.link) })
      .then(helperConnects)
      .fail()
}

module waits_for_good {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("a_silent_phone_is_let_go")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run aSilentPhoneHasNoLinkAgainTest =
    bonded
      .then(ownerNotices)
      .then(phoneStaysSilent)
      .expect(and { ready(s), wants(s), not(s.link) })
      .then(helperStartsAfresh)
      .fail()

  run nobodyConnectsMeanwhileTest =
    bonded
      .then(ownerNotices)
      .then(phoneStaysSilent)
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
      .then(ownerNotices)
      .then(helperConnects)
      .then(rings("a"))
      .then(adapterAsks("a"))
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
      .then(ownerNotices)
      .then(helperConnects)
      .then(rings("a"))
      .then(adapterAsks("a"))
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
      .then(ownerNotices)
      .then(helperConnects)
      .then(rings("a"))
      .then(adapterAsks("a"))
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
      .then(ownerNotices)
      .then(helperConnects)
      .then(rings("a"))
      .then(adapterAsks("a"))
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
      .then(ownerNotices)
      .then(helperConnects)
      .then(rings("a"))
      .then(adapterAsks("a"))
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
      .then(ownerNotices)
      .then(helperConnects)
      .then(rings("a"))
      .then(adapterAsks("a"))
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
      .then(ownerNotices)
      .then(helperConnects)
      .then(rings("a"))
      .then(adapterAsks("a"))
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
      .then(ownerNotices)
      .then(helperConnects)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerAnswers)

  run aCallLeftOnHoldByAnAppNeverEndsTest =
    anAdaptersCall
      .then(personTakesAnAppsCall("b"))
      .then(callEnds("b"))
      .expect(not(s.someCall(PERSONS)))
      .then(ownerEnds("a"))
      .fail()
}

module nobody_looks {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("a_run_looks_at_the_link")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run aFaultHidesUntilACallTest =
    bonded
      .then(bondIsLost)
      .expect(not(ready(s)))
      .then(aRunFindsAFault)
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

module dials_at_once {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("a_dial_waits")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run aDialedCallHasNoAudioTest =
    bonded
      .then(adapterDials("a"))
      .expect(and { not(noDialWithoutTheLink), s.calls.get("a") == "placed" })
}

module takes_its_own_call_for_a_persons {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("a_marked_call_is_the_owners")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run theOwnerLetsGoOfTheLinkOfItsOwnCallTest =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .then(adapterDials("a"))
      .then(ownerDials("a"))
      .expect(not(wants(s)))
      .then(ownerNotices)
      .then(helperLetsGo)
      .then(dialedCallIsAnswered("a"))
      .expect(not(heard(s)))
}

module designed {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set()).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAdaptersCall =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerAnswers)

  run theLinkIsUpWithoutACallTest =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .expect(and { s.link, quiet(s) })
      .then(ownerNotices)
      .fail()

  run theLinkStaysUpAfterACallTest =
    anAdaptersCall
      .then(callEnds("a"))
      .expect(s.link)
      .then(ownerNotices)
      .fail()

  run theAnswerWaitsForALinkThatIsDownTest =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .then(linkDrops)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(ownerAnswers)
      .fail()

  run theAnswerGoesOnceTheLinkIsBackTest =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .then(linkDrops)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .expect(s.calls.get("a") == "ringing")
      .then(helperConnects)
      .then(ownerAnswers)
      .expect(heard(s))

  run aPhoneThatOpensFirstDoesNotKeepTheLinkDownTest =
    bonded
      .then(ownerNotices)
      .then(phoneOpensFirst)
      .then(helperConnects)
      .expect(s.link)

  run aSilentPhoneIsLetGoAndTakenAgainTest =
    bonded
      .then(ownerNotices)
      .then(phoneStaysSilent)
      .then(aRunFindsAFault)
      .then(helperStartsAfresh)
      .then(helperConnects)
      .then(aRunFindsTheLink)
      .expect(and { s.link, not(s.finding) })

  run anAnswerDoesNotWaitForASilentPhoneTest =
    bonded
      .then(ownerNotices)
      .then(phoneStaysSilent)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(theTimeIsUp)
      .expect(s.calls.get("a") == "ringing" and noAnswerIsRefusedInHaste)

  run theAnswerWaitsForAHelperThatStartsTest =
    bonded
      .then(ownerNotices)
      .then(hostDies)
      .then(aRunFails)
      .then(rings("a"))
      .then(adapterAsks("a"))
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
      .then(ownerNotices)
      .then(helperConnects)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(personPicksUp("a"))
      .expect(aPersonIsOnTheHost(s))
      .then(ownerAnswers)
      .expect(s.calls.get("a") == "person")
      .then(ownerNotices)
      .then(helperLetsGo)
      .expect(not(aPersonIsOnTheHost(s)))

  run theCallerGivesUpWhileTheLinkComesUpTest =
    bonded
      .then(ownerNotices)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(callEnds("a"))
      .then(ownerRefuses)
      .expect(s.asked == NOBODY)
      .then(helperConnects)
      .expect(s.link)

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

  run theLinkStaysDownDuringAnAppsCallTest =
    bonded
      .then(personTakesAnAppsCall("a"))
      .then(ownerNotices)
      .fail()

  run theLinkIsBackAfterAPersonsCallTest =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .then(personDials("a"))
      .then(ownerNotices)
      .then(helperLetsGo)
      .then(callEnds("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .expect(s.link)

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
      .then(ownerNotices)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(adapterWithdraws)
      .expect(and { s.calls.get("a") == "ringing", s.wanted })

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

  run aDialTakesTheLinkDownTest =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .then(personDials("a"))
      .expect(aPersonIsOnTheHost(s))
      .then(ownerNotices)
      .then(helperLetsGo)
      .expect(not(aPersonIsOnTheHost(s)))

  run aRunFindsTheFaultTest =
    bonded
      .then(bondIsLost)
      .then(aRunFindsAFault)
      .expect(s.finding)
      .then(ownerPairs)
      .then(ownerNotices)
      .then(helperConnects)
      .then(aRunFindsTheLink)
      .expect(not(s.finding))

  run aDialedCall =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .then(adapterDials("a"))
      .then(ownerDials("a"))

  run aDialWaitsForTheLinkTest =
    bonded
      .then(adapterDials("a"))
      .expect(and { s.dial == DialWaits, noCall(s) })
      .then(ownerDials("a"))
      .fail()

  run aDialGoesOutOnceTheLinkIsUpTest =
    bonded
      .then(adapterDials("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(ownerDials("a"))
      .expect(and { s.calls.get("a") == "placed", noDialWithoutTheLink })

  run theLinkStaysUpForACallThatTheOwnerDialedTest =
    aDialedCall
      .expect(wants(s))
      .then(ownerNotices)
      .fail()

  run aDialedCallCarriesAudioOnceItIsAnsweredTest =
    aDialedCall
      .expect(not(heard(s)))
      .then(placedCallIsAnswered("a"))
      .expect(heard(s))

  run aRingWithdrawsADialTest =
    bonded
      .then(adapterDials("a"))
      .then(rings("b"))
      .then(ownerNotices)
      .then(helperConnects)
      .then(ownerDials("a"))
      .fail()

  run aDialBesideARingIsRefusedTest =
    bonded
      .then(adapterDials("a"))
      .then(rings("b"))
      .then(ownerRefusesTheDial)
      .expect(and { s.dial == NoDial, s.calls.get("a") == "none", noAnswerIsRefusedInHaste })

  run noDialBesideACallTest =
    bonded
      .then(rings("b"))
      .then(adapterDials("a"))
      .fail()

  run noAnswerBesideACallThatTheOwnerDialedTest =
    aDialedCall
      .then(rings("b"))
      .then(adapterAsks("b"))
      .fail()

  run aDialWithoutABondIsRefusedTest =
    init
      .then(adapterDials("a"))
      .then(ownerRefusesTheDial)
      .expect(and { s.dial == NoDial, noCall(s) })

  run aDialDoesNotOutliveUsbTest =
    aDialedCall
      .then(usbBreaks)
      .then(graceIsOver("a"))
      .expect(s.calls.get("a") == "none")

  run aDialThatWaitsIsLostWithUsbTest =
    bonded
      .then(adapterDials("a"))
      .then(usbBreaks)
      .expect(s.dial == NoDial)

  run noPairingWhileADialWaitsTest =
    init
      .then(adapterDials("a"))
      .then(ownerPairs)
      .fail()
}
