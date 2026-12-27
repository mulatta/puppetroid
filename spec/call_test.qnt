module no_holder_check {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("holder_only"),
  ).* from "./call"

  run anotherAdapterHearsTheCallTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(reload("reader"))
      .then(open("reader"))
      .then(chunk)
      .expect(not(onlyTheHolderHears))
}

module no_check_on_reload {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("reload_drops_the_audio"),
  ).* from "./call"

  run queuedAudioOutlivesTheClaimTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(speak)
      .then(reload("reader"))
      .then(chunk)
      .expect(not(onlyTheClaimantSpeaks))
}

module refusal_keeps_the_holder {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("refusal_leaves_no_holder"),
  ).* from "./call"

  run heldEndDeclinesACallThatStillRingsTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneRefusesTheAnswer)
      .then(resultArrives)
      .then(adapterEndsAHeldCall)
      .then(endWorks)
      .expect(not(aHeldEndDeclinesNothing))
}

module list_cuts_off_an_answer {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("list_is_older_than_an_answer"),
  ).* from "./call"

  run answerLosesItsHolderTest =
    init
      .then(rings)
      .then(usbDrops)
      .then(usbUp)
      .then(answerWithoutAudio("agent"))
      .then(phoneDecides)
      .then(listArrives)
      .expect(not(anAnswerHasItsHolder))
}

module call_that_nobody_holds_stays {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("a_call_that_nobody_holds_ends"),
  ).* from "./call"

  run nobodyEndsACallThatNoAdapterAnsweredTest =
    init
      .then(rings)
      .then(becomesActive)
      .expect(isNobodys(s))
      .then(unattendedIsOver)
      .fail()

  run nobodyEndsTheCallOfTheLastOwnerTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(ownerRestarts)
      .then(usbUp)
      .then(listArrives)
      .expect(isNobodys(s))
      .then(unattendedIsOver)
      .fail()
}

module silence_at_the_start_only {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("silence_is_a_loss"),
  ).* from "./call"

  run nobodyEndsACallThatFellSilentTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(linkGoesSilent)
      .expect(held(s))
      .then(waitIsOver)
      .fail()
}

module one_end_ever {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("asks_again"),
  ).* from "./call"

  run nobodyAsksAgainTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(waitIsOver)
      .then(ownerEnds)
      .then(endFails)
      .expect(held(s) and s.audio == "ended")
      .then(ownerEnds)
      .fail()
}

module grace_skips_an_end {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("grace_ends_what_an_end_left"),
  ).* from "./call"

  run nobodyEndsACallWhoseEndHadNoEffectTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(waitIsOver)
      .then(ownerEnds)
      .then(endHasNoEffect)
      .then(usbDrops)
      .expect(held(s))
      .then(graceIsOver)
      .fail()
}

module two_ends {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("ends_are_shared"),
  ).* from "./call"

  run linkDropsAfterTheAdapterEndedTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(adapterEnds)
      .then(linkDrops)
      .then(ownerEnds)
      .expect(not(oneEndAtATime))
}

module held_end_overtakes_the_answer {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("a_held_end_waits_for_the_answer"),
  ).* from "./call"

  run heldEndDeclinesACallWhoseAnswerIsRefusedTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(adapterEndsAHeldCall)
      .then(phoneRefusesTheAnswer)
      .then(endWorks)
      .expect(not(aHeldEndDeclinesNothing))
}

module held_end_overtakes_the_list {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("a_held_end_waits_for_the_list"),
  ).* from "./call"

  run heldEndDeclinesACallWhoseAnswerGotLostTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(usbDrops)
      .then(usbUp)
      .then(adapterEndsAHeldCall)
      .then(endWorks)
      .expect(not(aHeldEndDeclinesNothing))
}

module end_spares_an_unnamed_call {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("an_end_takes_every_call"),
  ).* from "./call"

  run nobodyCanEndACallThatLostItsRequestTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(phoneDropsTheDial)
      .then(callGoesOutUnasked(true))
      .then(callShows)
      .expect(not(everyCallCanBeEnded))
      .then(adapterEnds)
      .fail()
}

module second_call_is_carried {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("second_call_pauses"),
  ).* from "./call"

  run holderHearsTheOtherCallTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(secondCallIsPickedUp)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .expect(not(aSecondCallIsPrivate))
}

module dialing_goes_unsaid {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("dialing_is_reported"),
  ).* from "./call"

  run holderHearsTheRingingToneTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(secondCallIsDialed)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .expect(not(aSecondCallIsPrivate))
}

module second_call_counts_as_silence {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("pause_stops_the_wait"),
  ).* from "./call"

  run heldCallEndsForTheSilenceOfAnotherTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(secondCallIsPickedUp)
      .then(waitIsOver)
      .expect(s.audio == "ended")
}

module second_call_in_a_break_is_carried {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("lost_link_pauses"),
  ).* from "./call"

  run holderHearsTheOtherCallTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(usbDrops)
      .then(secondCallIsPickedUp)
      .then(chunk)
      .expect(not(aSecondCallIsPrivate))

  run holderHearsItUntilTheListTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(usbDrops)
      .then(secondCallIsPickedUp)
      .then(usbUp)
      .then(chunk)
      .expect(not(aSecondCallIsPrivate))
}

module a_hold_counts_as_audio {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("a_hold_has_a_clock"),
  ).* from "./call"

  run nobodyEndsACallLeftOnHoldTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(secondCallIsPickedUp)
      .then(secondCallEnds)
      .expect(held(s) and s.toldHold == "left")
      .then(waitIsOver)
      .fail()
}

module a_drop_ends_a_paused_call {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("a_paused_call_waits_for_the_link"),
  ).* from "./call"

  run linkThatGoesDownForAnAppsCallEndsTheHeldCallTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(secondCallIsPickedUp)
      .then(linkDrops)
      .expect(not(aHeldCallOutlivesASecondOne))
}

module lost_link_keeps_the_audio {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("lost_link_closes_the_audio"),
  ).* from "./call"

  run nobodyTellsTheAdapterTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(becomesActive)
      .then(open("agent"))
      .then(usbDrops)
      .expect(s.connected == "agent")
      .then(linkStaysAway)
      .fail()
}

module unnamed_call_goes_unsaid {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("an_unnamed_call_is_told"),
  ).* from "./call"

  run adapterMissesACallWithoutARequestTest =
    init
      .then(callGoesOutUnasked(true))
      .then(callShows)
      .expect(not(theAdapterKnowsEachOutgoingCall))
}

module owner_dials_again {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("never_dials_again"),
  ).* from "./call"

  run oneRequestIsSentTwiceTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(dialTimeIsUp)
      .then(ownerDialsAgain)
      .expect(not(oneDialForOneRequest))
}

module dial_beside_a_call {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("one_call_at_a_time"),
  ).* from "./call"

  run dialReachesThePhoneBesideACallTest =
    init
      .then(secondCallIsPickedUp)
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .expect(not(noDialIsSentBesideACall))
}

module phone_dials_beside_a_call {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("the_phone_dials_beside_no_call"),
  ).* from "./call"

  run dialPutsACallOnHoldTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(secondCallIsPickedUp)
      .then(phonePlaces)
      .expect(not(noDialIsSentBesideACall))
}

module dial_without_the_link {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("a_dial_waits_for_the_link"),
  ).* from "./call"

  run phoneDialsWhileNoAudioCanComeTest =
    init
      .then(dial("agent"))
      .expect(not(aDialHasTheLink))
}

module dialing_is_said_as_active {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("dialing_is_said_apart"),
  ).* from "./call"

  run adapterTakesTheRingForAnAnswerTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(phonePlaces)
      .then(callShows)
      .expect(not(activeIsNotSaidEarly))
}

module list_skips_a_dialed_call {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("a_dialed_call_is_listed"),
  ).* from "./call"

  run adapterThatSubscribesAgainMissesItsCallTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(phonePlaces)
      .then(callShows)
      .then(adapterSubscribesAgain)
      .expect(not(theAdapterKnowsEachOutgoingCall))
}

module grace_spares_an_unnamed_call {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("grace_ends_every_call"),
  ).* from "./call"

  run nobodyEndsACallWithoutARequestAfterTheLinkTest =
    init
      .then(callGoesOutUnasked(true))
      .then(callShows)
      .then(usbDrops)
      .expect(not(everyCallCanBeEnded))
      .then(graceIsOver)
      .fail()
}

module companion_forgets_a_lost_call {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("the_companion_ends_a_lost_call"),
  ).* from "./call"

  run nobodyEndsACallThatAndroidTookAwayTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(phonePlaces)
      .then(callShows)
      .then(becomesActive)
      .then(androidTakesTheCall)
      .expect(not(everyCallCanBeEnded))
      .then(companionEndsALostCall)
      .fail()

  run nobodyEndsACallThatOutlivedTheCompanionTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(phonePlaces)
      .then(callShows)
      .then(becomesActive)
      .then(companionDies)
      .then(usbUp)
      .then(listArrives)
      .expect(not(everyCallCanBeEnded))
      .then(companionEndsALostCall)
      .fail()
}

module a_ring_without_end {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("a_dialed_call_has_limits"),
  ).* from "./call"

  run nobodyEndsARingTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(phonePlaces)
      .then(callShows)
      .expect(s.phase == "dialing" and s.known)
      .then(limitIsOver)
      .fail()
}

module any_number_takes_the_name {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("a_name_needs_the_number"),
  ).* from "./call"

  run adapterGetsTheCallOfAStrangerTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(callGoesOutUnasked(false))
      .then(callShows)
      .expect(not(noNameForAStranger))
}

module unknown_dial_names_a_call {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("unknown_names_nothing"),
  ).* from "./call"

  run adapterGetsACallAfterUnknownTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(dialTimeIsUp)
      .then(phonePlaces)
      .then(callShows)
      .expect(not(unknownStaysUnknown))
}

module unread_link_counts_as_up {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("an_unread_link_is_down"),
  ).* from "./call"

  run nobodyEndsACallWhoseLinkReadsNoListTest =
    init
      .then(callGoesOutUnasked(true))
      .then(usbDrops)
      .then(usbUp)
      .expect(not(everyCallCanBeEnded))
      .then(graceIsOver)
      .fail()
}

module call_that_ends_goes_unlisted {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("a_call_that_ends_is_listed"),
  ).* from "./call"

  run nobodyEndsACallThatComesBackWhileItIsDisconnectedTest =
    init
      .then(callGoesOutUnasked(true))
      .then(callShows)
      .then(androidTakesTheCall)
      .then(androidGivesTheCallBack(true))
      .expect(not(everyCallCanBeEnded))
      .then(callShows)
      .fail()
}

module as_coded {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set(),
  ).* from "./call"

  run answerWaitsForIdleTest =
    init
      .then(rings)
      .then(answer("agent"))
      .expect(and { s.phase == "ringing", s.holder == NOBODY, s.request == "none" })
      .then(linkIdle)
      .expect(and { s.holder == "agent", s.request == "sent" })

  run onlyOneAnswerWaitsTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(reload("reader"))
      .then(answer("reader"))
      .fail()

  run failedWaitLeavesTheCallRingingTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkWaitFails)
      .expect(and { s.phase == "ringing", s.holder == NOBODY, s.request == "none" })
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .expect(s.taken)

  run callThatWasPickedUpFirstHasNoHolderTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(becomesActive)
      .expect(isNobodys(s))
      .then(linkIdle)
      .fail()

  run callerGivesUpWhileTheAdapterWaitsTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(otherPartyEnds)
      .then(linkIdle)
      .fail()

  run secondCallCancelsTheWaitTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(secondCallIsDialed)
      .then(secondCallEnds)
      .then(linkIdle)
      .fail()

  run lostUsbCancelsTheWaitTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(usbDrops)
      .then(usbUp)
      .then(listArrives)
      .then(linkIdle)
      .fail()

  run noWaitBeforeTheListTest =
    init
      .then(rings)
      .then(usbDrops)
      .then(usbUp)
      .then(answer("agent"))
      .fail()

  run waitDiesWithItsAdapterTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(adapterDies)
      .then(linkIdle)
      .fail()

  run withdrawnAnswerLeavesTheCallRingingTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(adapterWithdrawsItsAnswer)
      .expect(and { s.phase == "ringing", s.ends == 0 })
      .then(linkIdle)
      .fail()

  run endWithdrawsTheAnswerTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(adapterEnds)
      .expect(and { s.request == "none", s.holder == NOBODY })
      .then(endWorks)
      .expect(s.phase == "ended")

  run heldEndNeedsAHolderTest =
    init
      .then(rings)
      .then(adapterEndsAHeldCall)
      .fail()

  run heldEndTakesACallThatWasAnsweredTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(adapterEndsAHeldCall)
      .then(endWorks)
      .expect(and { s.phase == "ended", aHeldEndDeclinesNothing })

  run phoneGetsNoAnswerBeforeIdleTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(phoneDecides)
      .fail()

  run anotherAdapterGetsNoAudioTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(reload("reader"))
      .then(open("reader"))
      .fail()

  run adapterThatLostTheClaimLosesItsAudioTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(speak)
      .then(reload("reader"))
      .then(chunk)
      .expect(and { s.connected == NOBODY, onlyTheClaimantSpeaks })
      .then(unattendedIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(and { s.phase == "ended", oneEndAtATime })

  run linkThatDropsEndsTheCallTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(linkDrops)
      .expect(and { s.connected == NOBODY, s.phase == "active" })
      .then(ownerEnds)
      .then(endWorks)
      .expect(and { s.phase == "ended", oneEndAtATime })

  run linkThatFallsSilentEndsTheCallTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(linkGoesSilent)
      .then(waitIsOver)
      .expect(s.connected == NOBODY)
      .then(ownerEnds)
      .then(endWorks)
      .expect(and { s.phase == "ended", oneEndAtATime })

  run linkDropsAfterTheAdapterEndedTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(adapterEnds)
      .then(linkDrops)
      .then(ownerEnds)
      .fail()

  run endThatFailedIsAskedAgainTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(waitIsOver)
      .then(ownerEnds)
      .then(endFails)
      .then(ownerEnds)
      .then(endHasNoEffect)
      .then(ownerEnds)
      .then(endWorks)
      .expect(and { s.phase == "ended", oneEndAtATime })

  run callThatNobodyAttendsEndsTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(close)
      .then(unattendedIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(and { s.phase == "ended", oneEndAtATime })

  run callWithAnAudioConnectionIsAttendedTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(unattendedIsOver)
      .fail()

  run callThatNoAdapterAnsweredEndsTest =
    init
      .then(rings)
      .then(becomesActive)
      .then(unattendedIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(s.phase == "ended")

  run ringingCallWithoutAHolderRingsOnTest =
    init
      .then(rings)
      .then(unattendedIsOver)
      .fail()

  run ringingCallRingsOnAfterTheGraceTimeTest =
    init
      .then(rings)
      .then(usbDrops)
      .then(graceIsOver)
      .fail()

  run callWhoseAnswerCameTooLateEndsTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(linkSounds)
      .then(open("agent"))
      .then(becomesActive)
      .then(phoneDecides)
      .then(resultArrives)
      .expect(and { s.holder == NOBODY, s.connected == NOBODY })
      .then(unattendedIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(s.phase == "ended")

  run answerWithoutAResultKeepsItsHolderTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(becomesActive)
      .then(usbDrops)
      .then(usbUp)
      .then(listArrives)
      .expect(held(s) and s.holder == "agent")

  run lostAnswerIsForgottenTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(usbDrops)
      .then(usbUp)
      .then(listArrives)
      .expect(and { s.phase == "ringing", s.holder == NOBODY, s.request == "none" })
      .then(answer("agent"))
      .expect(s.pending == "agent")

  run callOfTheLastOwnerEndsTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(ownerRestarts)
      .then(usbUp)
      .then(listArrives)
      .then(unattendedIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(and { s.phase == "ended", oneEndAtATime })

  run endThatWasLostGoesOverTheNextLinkTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(waitIsOver)
      .then(ownerEnds)
      .then(usbDrops)
      .then(usbUp)
      .then(ownerEnds)
      .then(endWorks)
      .expect(s.phase == "ended")

  run endTakesACallThatWasPickedUpMeanwhileTest =
    init
      .then(rings)
      .then(adapterEnds)
      .then(becomesActive)
      .then(endWorks)
      .expect(s.phase == "ended")

  run heldCallGoesOnAfterTheOtherCallTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(secondCallIsPickedUp)
      .then(linkGoesSilent)
      .then(secondCallEnds)
      .then(comesOffHold)
      .then(linkSounds)
      .then(chunk)
      .expect(and { s.audio == "carrying", aSecondCallIsPrivate })

  run breakOfTheLinkStopsTheAudioTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(usbDrops)
      .then(chunk)
      .fail()

  run listOfTheNextLinkStartsTheAudioAgainTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(usbDrops)
      .then(usbUp)
      .then(listArrives)
      .then(chunk)
      .expect(s.connected == "agent")

  run listTellsOfTheSecondCallTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(usbDrops)
      .then(secondCallIsPickedUp)
      .then(usbUp)
      .then(listArrives)
      .then(chunk)
      .fail()

  run linkThatStaysAwayEndsTheCallTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(usbDrops)
      .then(linkStaysAway)
      .expect(s.connected == NOBODY)
      .then(usbUp)
      .then(listArrives)
      .then(ownerEnds)
      .then(endWorks)
      .expect(and { s.phase == "ended", oneEndAtATime })

  run aSecondCallIsNoSilenceTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(secondCallIsPickedUp)
      .then(waitIsOver)
      .fail()

  run aDialedCallIsPrivateTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(secondCallIsDialed)
      .then(chunk)
      .fail()

  run heldCallWaitsForTheLinkAfterADialedCallTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(secondCallIsDialed)
      .then(linkDrops)
      .then(dialedCallIsAnswered)
      .then(secondCallEnds)
      .then(comesOffHold)
      .then(linkUp)
      .then(linkSounds)
      .then(chunk)
      .expect(and { s.audio == "carrying", s.connected == "agent" })

  run callLeftOnHoldEndsThoughItsLinkSoundsTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(secondCallIsPickedUp)
      .then(secondCallEnds)
      .then(waitIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(and { s.phase == "ended", aHeldCallOutlivesASecondOne })

  run noClockRunsDuringTheOtherCallTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(secondCallIsPickedUp)
      .then(waitIsOver)
      .fail()

  run listOfTheNextLinkSaysThatACallIsLeftOnHoldTest =
    init
      .then(rings)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(secondCallIsPickedUp)
      .then(usbDrops)
      .then(secondCallEnds)
      .then(usbUp)
      .then(listArrives)
      .expect(s.leftOnHold())
      .then(waitIsOver)
      .expect(s.audio == "ended")

  run dialed =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(phonePlaces)
      .then(callShows)

  run dialWaitsForIdleTest =
    init
      .then(dial("agent"))
      .expect(and { s.dial == Waits("agent"), s.sends == 0, not(s.phoneHasTheDial) })
      .then(linkIdleForTheDial)
      .expect(and { s.dial == Sent("agent"), s.sends == 1, aDialHasTheLink })

  run onlyOneDialWaitsTest =
    init
      .then(dial("agent"))
      .then(dial("agent"))
      .fail()

  run onlyTheClaimantDialsTest =
    init
      .then(dial("reader"))
      .fail()

  run noDialBesideARingTest =
    init
      .then(rings)
      .then(dial("agent"))
      .fail()

  run noDialBesideACallTest =
    init
      .then(secondCallIsPickedUp)
      .then(dial("agent"))
      .fail()

  run noDialBeforeTheListTest =
    init
      .then(usbDrops)
      .then(usbUp)
      .then(dial("agent"))
      .fail()

  run ringWithdrawsADialThatWaitsTest =
    init
      .then(dial("agent"))
      .then(rings)
      .expect(and { s.dial == NotAsked, s.sends == 0 })
      .then(linkIdleForTheDial)
      .fail()

  run failedWaitDialsNothingTest =
    init
      .then(dial("agent"))
      .then(dialWaitFails)
      .expect(and { s.dial == NotAsked, s.sends == 0, s.phase == "none" })

  run dialWaitDiesWithItsAdapterTest =
    init
      .then(dial("agent"))
      .then(adapterDies)
      .expect(and { s.dial == NotAsked, s.sends == 0 })

  run noAnswerWhileADialIsOnItsWayTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(rings)
      .then(answer("agent"))
      .fail()

  run dialedCallIsSaidAsDialingThenActiveTest =
    dialed
      .expect(and { s.holder == "agent", s.said == SaidDialing, s.dial == Showed("agent") })
      .then(becomesActive)
      .expect(s.said == SaidActive)

  run dialedCallCarriesNoAudioBeforeItIsActiveTest =
    dialed
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .fail()

  run dialedCallCarriesAudioOnceItIsActiveTest =
    dialed
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .expect(and { s.audio == "carrying", onlyTheHolderHears })

  run heldCallThatRingsAwaitsNoConnectionTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(phonePlaces)
      .then(callShows)
      .then(unattendedIsOver)
      .fail()

  run ringThatNobodyHoldsEndsTest =
    init
      .then(callGoesOutUnasked(true))
      .then(callShows)
      .then(unattendedIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(s.phase == "ended")

  run dialedCallThatNobodyAttendsEndsTest =
    dialed
      .then(becomesActive)
      .then(unattendedIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(s.phase == "ended")

  run adapterEndsADialedCallThatRingsTest =
    dialed
      .then(adapterEnds)
      .then(endWorks)
      .expect(s.phase == "ended")

  run limitEndsARingTest =
    dialed
      .then(limitIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(s.phase == "ended")

  run limitEndsALongCallTest =
    dialed
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(limitIsOver)
      .expect(s.connected == NOBODY)
      .then(ownerEnds)
      .then(endWorks)
      .expect(s.phase == "ended")

  run dialWithoutACallInTimeIsUnknownTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(phoneDropsTheDial)
      .then(dialTimeIsUp)
      .expect(and { s.dial == Lost("agent"), s.phase == "none" })
      .then(ownerDialsAgain)
      .fail()

  run dialWhoseLinkBrokeIsUnknownTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(usbDrops)
      .expect(s.dial == Lost("agent"))
      .then(usbUp)
      .then(listArrives)
      .then(ownerDialsAgain)
      .fail()

  run callThatShowsAfterAnUnknownDialIsNobodysTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(dialTimeIsUp)
      .then(phonePlaces)
      .then(callShows)
      .expect(and { isNobodys(s), s.said == SaidDialing, s.dial == Lost("agent") })
      .then(unattendedIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(s.phase == "ended")

  run callThatWasPlacedBehindABrokenLinkIsInTheListTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(usbDrops)
      .then(phonePlaces)
      .then(usbUp)
      .then(listArrives)
      .expect(and { isNobodys(s), s.said == SaidDialing })

  run phoneDialsBesideNoCallTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(secondCallIsPickedUp)
      .then(phonePlaces)
      .fail()

  run firstCallAfterADialCarriesItsRequestTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(callGoesOutUnasked(true))
      .then(callShows)
      .expect(and { s.holder == "agent", s.dial == Showed("agent") })
      .then(phonePlaces)
      .fail()

  run callToAnotherNumberTakesNoRequestTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(callGoesOutUnasked(false))
      .then(callShows)
      .expect(and { isNobodys(s), s.dial == Sent("agent") })

  run callWhoseRequestGotLostIsEndableTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(phoneDropsTheDial)
      .then(callGoesOutUnasked(true))
      .then(callShows)
      .expect(and { isNobodys(s), s.said == SaidDialing, everyCallCanBeEnded })
      .then(adapterEnds)
      .then(endWorks)
      .expect(s.phase == "ended")

  run graceEndsACallWithoutARequestTest =
    init
      .then(callGoesOutUnasked(true))
      .then(usbDrops)
      .then(graceIsOver)
      .expect(s.phase == "ended")

  run graceEndsACallWhoseNextLinkReadsNoListTest =
    init
      .then(callGoesOutUnasked(true))
      .then(callShows)
      .then(usbDrops)
      .then(usbUp)
      .then(graceIsOver)
      .expect(s.phase == "ended")

  run refusedDialPlacesNoCallTest =
    init
      .then(dial("agent"))
      .then(linkIdleForTheDial)
      .then(phoneRefusesTheDial)
      .expect(and { s.dial == Refused, s.phase == "none" })
      .then(phonePlaces)
      .fail()

  run adapterThatSubscribesAgainLearnsOfItsCallTest =
    dialed
      .then(adapterSubscribesAgain)
      .expect(s.said == SaidDialing)
      .then(becomesActive)
      .then(adapterSubscribesAgain)
      .expect(s.said == SaidActive)

  run lostUsbEndsADialedCallTest =
    dialed
      .then(usbDrops)
      .then(graceIsOver)
      .expect(s.phase == "ended")

  run dialedCallOfTheLastOwnerHasNoHolderTest =
    dialed
      .then(becomesActive)
      .then(ownerRestarts)
      .then(usbUp)
      .then(listArrives)
      .expect(and { s.known, s.holder == NOBODY, s.said == SaidActive })
      .then(open("agent"))
      .fail()

  run ringOfTheLastOwnerEndsAtItsLimitTest =
    dialed
      .then(ownerRestarts)
      .then(usbUp)
      .then(listArrives)
      .expect(and { s.phase == "dialing" and s.known, s.holder == NOBODY })
      .then(limitIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(s.phase == "ended")

  run companionEndsACallThatItLostTest =
    dialed
      .then(becomesActive)
      .then(companionDies)
      .expect(everyCallCanBeEnded)
      .then(companionEndsALostCall)
      .expect(s.phase == "ended")

  run callThatTheCompanionLostHasNoAudioTest =
    dialed
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(companionDies)
      .then(usbUp)
      .then(listArrives)
      .expect(and { s.phase == "active", s.holder == NOBODY, not(s.known), s.connected == NOBODY })
      .then(chunk)
      .fail()

  run noEndReachesACallThatTheCompanionLostTest =
    dialed
      .then(becomesActive)
      .then(androidTakesTheCall)
      .then(adapterEnds)
      .fail()

  run callThatComesBackWhileItIsDisconnectedShowsTest =
    dialed
      .then(becomesActive)
      .then(androidTakesTheCall)
      .then(androidGivesTheCallBack(true))
      .then(callShows)
      .expect(isNobodys(s))

  run callThatComesBackHasNoHolderAndEndsTest =
    dialed
      .then(becomesActive)
      .then(androidTakesTheCall)
      .then(androidGivesTheCallBack(false))
      .then(callShows)
      .expect(and { isNobodys(s), s.said == SaidActive })
      .then(unattendedIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(s.phase == "ended")
}
