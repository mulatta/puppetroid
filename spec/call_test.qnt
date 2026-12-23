module no_holder_check {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("holder_only"),
  ).* from "./call"

  run anotherAdapterHearsTheCallTest =
    init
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

module holder_after_a_refusal {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("refusal_leaves_no_holder"),
  ).* from "./call"

  run adapterHearsTheCallOfAPersonTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(linkSounds)
      .then(becomesActive)
      .then(open("agent"))
      .then(chunk)
      .expect(not(aPersonsCallIsLeftAlone))

  run ownerEndsTheCallOfAPersonTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(becomesActive)
      .then(phoneDecides)
      .then(resultArrives)
      .then(unattendedIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(not(aPersonsCallIsLeftAlone))
}

module lost_answer_counts {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("lost_answer_waits_for_the_list"),
  ).* from "./call"

  run ownerEndsTheCallOfAPersonTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(becomesActive)
      .then(usbDrops)
      .then(unattendedIsOver)
      .then(usbUp)
      .then(ownerEnds)
      .then(endWorks)
      .expect(not(aPersonsCallIsLeftAlone))
}

module list_cuts_off_an_answer {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("list_is_older_than_an_answer"),
  ).* from "./call"

  run answerLosesItsHolderTest =
    init
      .then(usbDrops)
      .then(usbUp)
      .then(answerWithoutAudio("agent"))
      .then(phoneDecides)
      .then(listArrives)
      .expect(not(anAnswerHasItsHolder))
}

module answer_dies_with_its_adapter {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("answer_outlives_its_adapter"),
  ).* from "./call"

  run nobodyEndsTheCallTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(adapterDies)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .expect(answered and s.connected == NOBODY)
      .then(unattendedIsOver)
      .fail()
}

module silent_list {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("list_says_who_answered"),
  ).* from "./call"

  run nobodyEndsTheCallOfTheLastOwnerTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(ownerRestarts)
      .then(usbUp)
      .then(listArrives)
      .expect(answered and s.connected == NOBODY)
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
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(linkGoesSilent)
      .expect(answered)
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
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(waitIsOver)
      .then(ownerEnds)
      .then(endFails)
      .expect(answered and s.audio == "ended")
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
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(waitIsOver)
      .then(ownerEnds)
      .then(endHasNoEffect)
      .then(usbDrops)
      .expect(answered)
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

module late_decline {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("decline_spares_an_answered_call"),
  ).* from "./call"

  run declineEndsTheCallOfAPersonTest =
    init
      .then(adapterEnds)
      .then(becomesActive)
      .then(endWorks)
      .expect(not(aPersonsCallIsLeftAlone))
}

module end_takes_any_call {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("adapter_spares_a_person"),
  ).* from "./call"

  run adapterEndsTheCallOfAPersonTest =
    init
      .then(becomesActive)
      .then(adapterEnds)
      .then(endWorks)
      .expect(not(aPersonsCallIsLeftAlone))
}

module end_overtakes_the_answer {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("end_waits_for_who_answered"),
  ).* from "./call"

  run adapterEndsTheCallOfAPersonTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(becomesActive)
      .then(adapterEnds)
      .then(endWorks)
      .expect(not(aPersonsCallIsLeftAlone))

  run adapterEndsItBeforeTheListTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(becomesActive)
      .then(usbDrops)
      .then(usbUp)
      .then(adapterEnds)
      .then(endWorks)
      .expect(not(aPersonsCallIsLeftAlone))
}

module second_call_is_carried {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("second_call_pauses"),
  ).* from "./call"

  run holderHearsTheCallOfAPersonTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(personPicksUpASecondCall)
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
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(personDialsASecondCall)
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
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(personPicksUpASecondCall)
      .then(waitIsOver)
      .expect(s.audio == "ended")
}

module second_call_in_a_break_is_carried {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("lost_link_pauses"),
  ).* from "./call"

  run holderHearsTheCallOfAPersonTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(usbDrops)
      .then(personPicksUpASecondCall)
      .then(chunk)
      .expect(not(aSecondCallIsPrivate))

  run holderHearsItUntilTheListTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(usbDrops)
      .then(personPicksUpASecondCall)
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
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(personPicksUpASecondCall)
      .then(secondCallEnds)
      .expect(answered and s.toldHold == "left")
      .then(waitIsOver)
      .fail()
}

module a_drop_ends_a_paused_call {
  import call(
    ADAPTERS = Set("agent", "reader"),
    MAX_CUTS = 2,
    LEFT_OUT = Set("a_paused_call_waits_for_the_link"),
  ).* from "./call"

  run linkThatGoesDownForAPersonEndsTheHeldCallTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(personPicksUpASecondCall)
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
      .then(answer("agent"))
      .then(linkIdle)
      .then(becomesActive)
      .then(open("agent"))
      .then(usbDrops)
      .expect(and { s.connected == "agent", not(held(s)) })
      .then(linkStaysAway)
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
      .then(answer("agent"))
      .expect(and { s.phase == "ringing", s.holder == NOBODY, s.request == "none" })
      .then(linkIdle)
      .expect(and { s.holder == "agent", s.request == "sent" })

  run onlyOneAnswerWaitsTest =
    init
      .then(answer("agent"))
      .then(reload("reader"))
      .then(answer("reader"))
      .fail()

  run failedWaitLeavesTheCallRingingTest =
    init
      .then(answer("agent"))
      .then(linkWaitFails)
      .expect(and { s.phase == "ringing", s.holder == NOBODY, s.request == "none" })
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .expect(s.taken)

  run personPicksUpWhileTheAdapterWaitsTest =
    init
      .then(answer("agent"))
      .then(becomesActive)
      .expect(and { s.holder == NOBODY, s.isAPersons() })
      .then(linkIdle)
      .fail()

  run callerGivesUpWhileTheAdapterWaitsTest =
    init
      .then(answer("agent"))
      .then(otherPartyEnds)
      .then(linkIdle)
      .fail()

  run secondCallCancelsTheWaitTest =
    init
      .then(answer("agent"))
      .then(personDialsASecondCall)
      .then(secondCallEnds)
      .then(linkIdle)
      .fail()

  run lostUsbCancelsTheWaitTest =
    init
      .then(answer("agent"))
      .then(usbDrops)
      .then(usbUp)
      .then(listArrives)
      .then(linkIdle)
      .fail()

  run noWaitBeforeTheListTest =
    init
      .then(usbDrops)
      .then(usbUp)
      .then(answer("agent"))
      .fail()

  run waitDiesWithItsAdapterTest =
    init
      .then(answer("agent"))
      .then(adapterDies)
      .then(linkIdle)
      .fail()

  run endIfHeldWithdrawsWithoutDecliningTest =
    init
      .then(answer("agent"))
      .then(adapterEndsIfHeld)
      .expect(and { s.phase == "ringing", s.ends == 0 })
      .then(linkIdle)
      .fail()

  run endWithdrawsAndDeclinesTest =
    init
      .then(answer("agent"))
      .then(adapterEnds)
      .expect(and { s.declining, s.request == "none", s.holder == NOBODY })
      .then(endWorks)
      .expect(s.phase == "ended")

  run phoneGetsNoAnswerBeforeIdleTest =
    init
      .then(answer("agent"))
      .then(phoneDecides)
      .fail()

  run anotherAdapterGetsNoAudioTest =
    init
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

  run callThatAPersonAnsweredOutlivesTheLinkTest =
    init
      .then(becomesActive)
      .then(linkUp)
      .then(linkDrops)
      .expect(s.audio == "no audio yet")
      .then(ownerEnds)
      .fail()

  run callThatNobodyAttendsEndsTest =
    init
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
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(unattendedIsOver)
      .fail()

  run callThatAPersonAnsweredNeedsNoAdapterTest =
    init
      .then(becomesActive)
      .then(linkUp)
      .then(unattendedIsOver)
      .fail()

  run personWhoWasFasterKeepsTheCallTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(linkSounds)
      .then(open("agent"))
      .then(becomesActive)
      .then(phoneDecides)
      .then(resultArrives)
      .expect(and { s.holder == NOBODY, s.connected == NOBODY })
      .then(unattendedIsOver)
      .fail()

  run lostAnswerWaitsForTheListTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(becomesActive)
      .then(usbDrops)
      .expect(not(held(s)))
      .then(usbUp)
      .then(listArrives)
      .expect(held(s) and s.holder == "agent")

  run lostAnswerOfAPersonsCallIsForgottenTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(becomesActive)
      .then(usbDrops)
      .then(usbUp)
      .then(listArrives)
      .expect(and { not(held(s)), s.holder == NOBODY })

  run answerOutlivesItsAdapterTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(adapterDies)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(unattendedIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(and { s.phase == "ended", oneEndAtATime })

  run callOfTheLastOwnerEndsTest =
    init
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

  run personWhoPicksUpDuringADeclineKeepsTheCallTest =
    init
      .then(adapterEnds)
      .then(becomesActive)
      .then(declineComesTooLate)
      .expect(and { s.phase == "active", s.ends == 0 })
      .then(adapterEnds)
      .fail()

  run endAfterALateDeclineHangsUpTest =
    init
      .then(adapterEnds)
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(declineComesTooLate)
      .then(adapterEnds)
      .then(endWorks)
      .expect(s.phase == "ended")

  run heldCallGoesOnAfterTheCallOfAPersonTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(personPicksUpASecondCall)
      .then(linkGoesSilent)
      .then(secondCallEnds)
      .then(comesOffHold)
      .then(linkSounds)
      .then(chunk)
      .expect(and { s.audio == "carrying", aSecondCallIsPrivate })

  run breakOfTheLinkStopsTheAudioTest =
    init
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
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(usbDrops)
      .then(personPicksUpASecondCall)
      .then(usbUp)
      .then(listArrives)
      .then(chunk)
      .fail()

  run linkThatStaysAwayEndsTheCallTest =
    init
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

  run linkThatStaysAwaySparesTheCallOfAPersonTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(becomesActive)
      .then(open("agent"))
      .then(usbDrops)
      .then(linkStaysAway)
      .then(usbUp)
      .then(listArrives)
      .expect(s.connected == NOBODY)
      .then(ownerEnds)
      .fail()

  run aSecondCallIsNoSilenceTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(personPicksUpASecondCall)
      .then(waitIsOver)
      .fail()

  run aDialedCallIsPrivateTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(personDialsASecondCall)
      .then(chunk)
      .fail()

  run heldCallWaitsForTheLinkAfterADialedCallTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(personDialsASecondCall)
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
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(personPicksUpASecondCall)
      .then(secondCallEnds)
      .then(waitIsOver)
      .then(ownerEnds)
      .then(endWorks)
      .expect(and { s.phase == "ended", aHeldCallOutlivesASecondOne })

  run noClockRunsWhileAPersonTalksTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(personPicksUpASecondCall)
      .then(waitIsOver)
      .fail()

  run listOfTheNextLinkSaysThatACallIsLeftOnHoldTest =
    init
      .then(answer("agent"))
      .then(linkIdle)
      .then(phoneDecides)
      .then(resultArrives)
      .then(becomesActive)
      .then(linkSounds)
      .then(open("agent"))
      .then(chunk)
      .then(personPicksUpASecondCall)
      .then(usbDrops)
      .then(secondCallEnds)
      .then(usbUp)
      .then(listArrives)
      .expect(s.leftOnHold())
      .then(waitIsOver)
      .expect(s.audio == "ended")
}
