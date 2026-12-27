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

module up_in_an_apps_call {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("an_apps_call_takes_it_down")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run anAppsCallStaysOnTheHostTest =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .then(anAppsCallBegins("a"))
      .expect(anAppsCallIsOnTheHost(s))
      .then(ownerNotices)
      .fail()
}

module radio_stays_on {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("radio_is_off")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run thePhoneConnectsInAnAppsCallTest =
    bonded
      .then(anAppsCallBegins("a"))
      .then(phoneConnects)
      .expect(and { not(theLinkComesUpOnlyWhenWanted), anAppsCallIsOnTheHost(s) })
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
      .then(anAppsCallBegins("b"))
      .expect(anAppsCallIsOnTheHost(s))
      .then(ownerNotices)
      .fail()

  run theOwnerRepeatsItsLastWishTest =
    anAdaptersCall
      .then(usbBreaks)
      .then(anAppsCallBegins("b"))
      .expect(anAppsCallIsOnTheHost(s))
      .then(wishExpires)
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
      .then(anAppsCallBegins("b"))
      .expect(anAppsCallIsOnTheHost(s))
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

  run aHungOwnerKeepsAnAppsCallOnTheHostTest =
    anAdaptersCall
      .then(anAppsCallBegins("b"))
      .expect(anAppsCallIsOnTheHost(s))
      .then(wishExpires)
      .fail()
}

module leaves_a_loose_call {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("a_loose_call_ends")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run aCallThatNobodyHoldsGoesOnTest =
    bonded
      .then(rings("a"))
      .then(callIsPickedUpUnasked("a"))
      .then(ownerEnds("a"))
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

  run anotherCallEndsTheHeldOneTest =
    anAdaptersCall
      .then(callGoesOutUnasked("b"))
      .then(ownerEnds("a"))
      .expect(not(aHeldCallOutlivesAnotherCall))
}

module pairs_at_any_time {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("a_pairing_waits_for_a_call")).* from "./audio_link"

  run aPairingStartsInACallTest =
    init
      .then(callGoesOutUnasked("a"))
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
      .then(callGoesOutUnasked("b"))
      .then(callEnds("b"))
      .expect(and { s.link, not(heard(s)), not(s.someCall(WITHOUT_A_HOLDER)) })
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
      .then(anAppsCallBegins("b"))
      .then(callEnds("b"))
      .expect(not(s.someCall(WITHOUT_A_HOLDER)))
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

module dials_after_a_reload {
  import audio_link(MAX_BREAKS = 2, LEFT_OUT = Set("a_reload_withdraws_a_dial")).* from "./audio_link"

  run bonded = init.then(ownerPairs)

  run aDialGoesOutThoughTheDeviceDeclaresNoneTest =
    bonded
      .then(ownerNotices)
      .then(adapterDials("a"))
      .then(operatorTakesDialAway)
      .then(helperConnects)
      .then(ownerDials("a"))
      .expect(and { not(noDialThatTheDeviceDoesNotDeclare), s.calls.get("a") == "placed" })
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

  run aCallThatWasPickedUpFirstHasNoHolderAndEndsTest =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .then(rings("a"))
      .then(adapterAsks("a"))
      .then(callIsPickedUpUnasked("a"))
      .then(ownerAnswers)
      .expect(s.calls.get("a") == "loose")
      .then(ownerEnds("a"))
      .expect(s.calls.get("a") == "none")

  run noAnswerBesideALooseCallTest =
    bonded
      .then(callGoesOutUnasked("b"))
      .then(rings("a"))
      .then(adapterAsks("a"))
      .fail()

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

  run theHeldCallGoesOnAfterAnotherCallTest =
    anAdaptersCall
      .then(callGoesOutUnasked("b"))
      .expect(s.calls.get("a") == "held")
      .then(ownerEnds("b"))
      .expect(s.link)
      .then(phoneResumes("a"))
      .expect(heard(s))

  run aHeldCallDoesNotEndDuringAnotherCallTest =
    anAdaptersCall
      .then(callGoesOutUnasked("b"))
      .then(ownerEnds("a"))
      .fail()

  run aHeldCallDoesNotEndDuringAnAppsCallTest =
    anAdaptersCall
      .then(anAppsCallBegins("b"))
      .then(ownerNotices)
      .then(helperLetsGo)
      .then(ownerEnds("a"))
      .fail()

  run anAppsCallTakesTheLinkDownTest =
    anAdaptersCall
      .then(anAppsCallBegins("b"))
      .then(ownerNotices)
      .then(helperLetsGo)
      .expect(and { s.calls.get("a") == "held", not(anAppsCallIsOnTheHost(s)) })

  run theLinkStaysDownDuringAnAppsCallTest =
    bonded
      .then(anAppsCallBegins("a"))
      .then(ownerNotices)
      .fail()

  run theLinkIsBackAfterAnAppsCallTest =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .then(anAppsCallBegins("a"))
      .then(ownerNotices)
      .then(helperLetsGo)
      .then(callEnds("a"))
      .then(ownerNotices)
      .then(helperConnects)
      .expect(s.link)

  run aHungOwnerLosesTheLinkTest =
    anAdaptersCall
      .then(anAppsCallBegins("b"))
      .then(wishExpires)
      .then(helperLetsGo)
      .expect(not(anAppsCallIsOnTheHost(s)))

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
      .then(callGoesOutUnasked("b"))
      .then(callEnds("b"))
      .expect(s.link)
      .then(ownerEnds("a"))
      .expect(s.calls.get("a") == "none")

  run aCallOnHoldAfterAnAppsCallTest =
    anAdaptersCall
      .then(anAppsCallBegins("b"))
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
      .then(anAppsCallBegins("b"))
      .expect(not(anAppsCallIsOnTheHost(s)))
      .then(graceIsOver("a"))
      .expect(s.calls.get("a") == "none")

  run aCallOfTheLastOwnerEndsTest =
    anAdaptersCall
      .then(ownerRestarts)
      .then(usbReturns)
      .then(ownerEnds("a"))
      .expect(s.calls.get("a") == "none")

  run aLooseCallLeavesTheLinkUpTest =
    bonded
      .then(ownerNotices)
      .then(helperConnects)
      .then(callGoesOutUnasked("a"))
      .then(ownerNotices)
      .fail()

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

  run aReloadWithoutDialWithdrawsADialThatWaitsTest =
    bonded
      .then(ownerNotices)
      .then(adapterDials("a"))
      .then(operatorTakesDialAway)
      .expect(s.dial == NoDial)
      .then(helperConnects)
      .then(ownerDials("a"))
      .fail()

  run noPairingWhileADialWaitsTest =
    init
      .then(adapterDials("a"))
      .then(ownerPairs)
      .fail()
}
