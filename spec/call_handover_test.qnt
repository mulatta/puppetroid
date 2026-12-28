module status_proves_a_hold {
  import call_handover(
    PROGRAMS = Set("a", "b"),
    KEY = Map("a" -> "k", "b" -> "j"),
    DIALER = "a",
    MAX_CHANGES = 4,
    LEFT_OUT = Set("a_hold_is_read_from_the_newest_fact"),
  ).* from "./call_handover"

  run lateHeldBringsBackAHoldThatWasTakenTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(opens("a", 1))
      .then(takesOver("b"))
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(greets("a"))
      .then(helloArrives("a"))
      .expect(and { s.owns("a") == Set(1), not(aHoldIsReadFromTheNewestFact) })

  run lateReplyBringsBackAHoldThatThePhoneRefusedTest =
    init
      .then(rings)
      .then(answers("a"))
      .then(releases)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(writes("a"))
      .then(replyArrives("a"))
      .expect(and { s.owns("a") == Set(1), not(aHoldIsReadFromTheNewestFact) })
}

module dial_reply_is_the_call {
  import call_handover(
    PROGRAMS = Set("a", "b"),
    KEY = Map("a" -> "k", "b" -> "j"),
    DIALER = "a",
    MAX_CHANGES = 4,
    LEFT_OUT = Set("the_hold_of_a_dial_is_a_way_in"),
  ).* from "./call_handover"

  run lateDialReplyBringsBackAHoldThatWasTakenTest =
    init
      .then(dials)
      .then(writes("a"))
      .then(takesOver("b"))
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(replyArrives("a"))
      .expect(and { s.owns("a") == Set(1), not(aHoldIsReadFromTheNewestFact) })
}

module dial_key_is_a_hold {
  import call_handover(
    PROGRAMS = Set("a", "b"),
    KEY = Map("a" -> "k", "b" -> "j"),
    DIALER = "a",
    MAX_CHANGES = 4,
    LEFT_OUT = Set("a_dial_key_is_no_hold"),
  ).* from "./call_handover"

  run dialerEndsTheCallThatAnotherProgramTookTest =
    init
      .then(dials)
      .then(takesOver("b"))
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .expect(and { s.owns("a") == Set(2), not(aHoldIsReadFromTheNewestFact) })
      .then(ends("a", 2))
      .then(endWorks(2))
      .expect(and { s.phase == Over, not(aProgramUsesItsOwnHold) })
}

module audio_outlives_the_hold {
  import call_handover(
    PROGRAMS = Set("a", "b"),
    KEY = Map("a" -> "k", "b" -> "j"),
    DIALER = "a",
    MAX_CHANGES = 4,
    LEFT_OUT = Set("audio_follows_the_hold"),
  ).* from "./call_handover"

  run oldSocketSpeaksToThePhoneAfterTheTakeTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(opens("a", 1))
      .then(takesOver("b"))
      .then(speaks(1))
      .expect(not(noAudioPassesAnEarlierHold))

  run oldSocketHearsTheCallAfterTheTakeTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(opens("a", 1))
      .then(takesOver("b"))
      .then(hears(1))
      .expect(not(noAudioPassesAnEarlierHold))
}

module answer_is_written_late {
  import call_handover(
    PROGRAMS = Set("a", "b"),
    KEY = Map("a" -> "k", "b" -> "j"),
    DIALER = "a",
    MAX_CHANGES = 4,
    LEFT_OUT = Set("an_answer_shows_its_moment"),
  ).* from "./call_handover"

  run heldOfAnEarlierHoldShowsTheNextTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(opens("a", 1))
      .then(takesOver("b"))
      .then(greets("a"))
      .expect(not(whatSaysHeldShowsItsHold))

  run replyOfAnAnswerShowsNoHoldTest =
    init
      .then(rings)
      .then(answers("a"))
      .then(releases)
      .then(writes("a"))
      .expect(not(whatSaysHeldShowsItsHold))
}

module end_is_taken_back {
  import call_handover(
    PROGRAMS = Set("a", "b"),
    KEY = Map("a" -> "k", "b" -> "j"),
    DIALER = "a",
    MAX_CHANGES = 4,
    LEFT_OUT = Set("an_end_is_not_taken_back"),
  ).* from "./call_handover"

  run endOfAnEarlierHoldEndsTheCallOfTheTakerTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(ends("a", 1))
      .then(endStands(1))
      .then(takesOver("b"))
      .then(endWorks(1))
      .expect(and { s.phase == Over, not(anEndEndsNoCallOfAnotherHold) })
}

module end_goes_with_its_hold {
  import call_handover(
    PROGRAMS = Set("a", "b"),
    KEY = Map("a" -> "k", "b" -> "j"),
    DIALER = "a",
    MAX_CHANGES = 5,
    LEFT_OUT = Set("an_end_is_the_calls"),
  ).* from "./call_handover"

  run declineEndsTheCallOfAProgramThatAnsweredAfterItTest =
    init
      .then(rings)
      .then(declines)
      .then(endStands(A_DECLINE))
      .then(answers("b"))
      .then(endWorks(A_DECLINE))
      .expect(and { s.phase == Over, not(anEndEndsNoCallOfAnotherHold) })

  run endOfAnAnswerThatWasLostEndsTheCallOfTheNextProgramTest =
    init
      .then(rings)
      .then(answers("a"))
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(ends("a", 1))
      .then(endStands(1))
      .then(releases)
      .then(answers("b"))
      .then(endWorks(1))
      .expect(and { s.phase == Over, not(anEndEndsNoCallOfAnotherHold) })
}

module as_written {
  import call_handover(
    PROGRAMS = Set("a", "b"),
    KEY = Map("a" -> "k", "b" -> "j"),
    DIALER = "a",
    MAX_CHANGES = 4,
    LEFT_OUT = Set(),
  ).* from "./call_handover"

  run lateHeldIsOlderThanTheEventTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(opens("a", 1))
      .then(takesOver("b"))
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(greets("a"))
      .then(helloArrives("a"))
      .expect(and {
        aHoldIsReadFromTheNewestFact,
        s.owns("a") == Set(),
        s.knows.get("a").rev == 2,
      })

  run heldThatComesFirstGivesWayToTheEventTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(opens("a", 1))
      .then(greets("a"))
      .then(takesOver("b"))
      .then(helloArrives("a"))
      .expect(s.owns("a") == Set(1))
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .expect(and { aHoldIsReadFromTheNewestFact, s.owns("a") == Set() })

  run heldShowsItsOwnHoldWhenItIsWrittenLateTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(opens("a", 1))
      .then(takesOver("b"))
      .then(greets("a"))
      .expect(and {
        whatSaysHeldShowsItsHold,
        s.hello.get("a") == SaysHeld({ fact: s.knows.get("a"), of: 1 }),
      })
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .expect(reachedLateHeld)

  run lateReplyOfAnAnswerIsOlderThanTheReleaseTest =
    init
      .then(rings)
      .then(answers("a"))
      .then(releases)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(writes("a"))
      .then(replyArrives("a"))
      .expect(and { aHoldIsReadFromTheNewestFact, s.owns("a") == Set() })

  run replyOfAnAnswerShowsTheHoldOfItsMomentTest =
    init
      .then(rings)
      .then(answers("a"))
      .then(releases)
      .then(writes("a"))
      .expect(whatSaysHeldShowsItsHold)

  run lateDialReplyIsNoHoldTest =
    init
      .then(dials)
      .then(writes("a"))
      .then(takesOver("b"))
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(replyArrives("a"))
      .expect(and {
        aHoldIsReadFromTheNewestFact,
        s.owns("a") == Set(),
        s.tries("a") == Set(),
      })

  run dialReplyIsAWayInBeforeAnythingElseTest =
    init
      .then(dials)
      .then(writes("a"))
      .then(replyArrives("a"))
      .expect(and { s.owns("a") == Set(), s.tries("a") == Set(1) })
      .then(opens("a", 1))
      .expect(and { s.sockets == Set(1), aProgramUsesItsOwnHold })

  run wayInOfADialThatWasTakenIsRefusedTest =
    init
      .then(dials)
      .then(writes("a"))
      .then(takesOver("b"))
      .then(replyArrives("a"))
      .expect(s.tries("a") == Set(1))
      .then(opens("a", 1))
      .fail()

  run dialReplyAfterTheTakeBringsNoHoldTest =
    init
      .then(dials)
      .then(takesOver("b"))
      .then(writes("a"))
      .expect(s.reply.get("a") == SaysDialed(Unheld))

  run dialerKnowsItsCallAndDoesNotHoldItTest =
    init
      .then(dials)
      .then(takesOver("b"))
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .expect(and {
        reachedDialOfOneHeldByAnother,
        s.owns("a") == Set(),
        aHoldIsReadFromTheNewestFact,
      })
      .then(ends("a", 2))
      .fail()

  run takerLearnsItsHoldFromHeldTest =
    init
      .then(dials)
      .then(takesOver("b"))
      .then(greets("b"))
      .then(helloArrives("b"))
      .expect(s.owns("b") == Set(2))
      .then(ends("b", 2))
      .then(endWorks(2))
      .expect(and { s.phase == Over, aProgramUsesItsOwnHold, anEndEndsNoCallOfAnotherHold })

  run noTakeFollowsAnEndThatThePhoneMayHaveTakenTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(ends("a", 1))
      .then(endStands(1))
      .expect(reachedEndThatStands)
      .then(takesOver("b"))
      .fail()

  run noAnswerFollowsADeclineThatThePhoneMayHaveTakenTest =
    init
      .then(rings)
      .then(declines)
      .then(endStands(A_DECLINE))
      .expect(reachedDeclineThatStands)
      .then(answers("b"))
      .fail()

  run noAnswerFollowsAnEndThatOutlivesItsHoldTest =
    init
      .then(rings)
      .then(answers("a"))
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(ends("a", 1))
      .then(endStands(1))
      .then(releases)
      .expect(reachedEndThatOutlivesItsHold)
      .then(answers("b"))
      .fail()

  run answerFollowsADeclineThatThePhoneRefusedTest =
    init
      .then(rings)
      .then(declines)
      .then(endIsRefused(A_DECLINE))
      .then(answers("b"))
      .then(endWorks(A_DECLINE))
      .fail()

  run takeFollowsAnEndThatThePhoneRefusedTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(ends("a", 1))
      .then(endIsRefused(1))
      .then(takesOver("b"))
      .expect(s.phase == Live and s.holds == 2)
      .then(endWorks(1))
      .fail()

  run oldSocketSpeaksNoMoreAfterTheTakeTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(opens("a", 1))
      .then(speaks(1))
      .then(hears(1))
      .expect(reachedAudio)
      .then(takesOver("b"))
      .expect(reachedOldSocket)
      .then(speaks(1))
      .fail()

  run oldSocketHearsNoMoreAfterTheTakeTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(opens("a", 1))
      .then(takesOver("b"))
      .then(hears(1))
      .fail()

  run newSocketCarriesTheAudioAfterTheTakeTest =
    init
      .then(dials)
      .then(eventLeaves("a"))
      .then(eventArrives("a"))
      .then(opens("a", 1))
      .then(takesOver("b"))
      .then(speaks(2))
      .then(hears(2))
      .then(closes(1))
      .expect(and { s.sockets == Set(2), noAudioPassesAnEarlierHold })
}
