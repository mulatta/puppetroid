module last_told_wins {
  import call_order(
    IDS = Set("c", "d"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("keep_the_larger"),
  ).* from "./call_order"

  run lateEventUndoesANewerReplyTest =
    init
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(callEnds("c"))
      .then(replyLeaves("c"))
      .then(replyArrives)
      .expect(theNewestIsKept)
      .then(eventArrives)
      .expect(not(theNewestIsKept))

  run lateReplyUndoesANewerEventTest =
    init
      .then(callShows("c"))
      .then(replyLeaves("c"))
      .then(callChanges("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .then(replyArrives)
      .expect(not(theNewestIsKept))
}

module run_is_forgotten {
  import call_order(
    IDS = Set("c", "d"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("the_run_is_kept"),
  ).* from "./call_order"

  run factOfTheNewRunLooksOlderTest =
    init
      .then(callShows("c"))
      .then(callChanges("c"))
      .then(callChanges("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .then(restarts)
      .then(callShows("c"))
      .then(replyLeaves("c"))
      .expect(not(aLaterPairIsALaterChange))
      .then(replyArrives)
      .expect(not(theNewestIsKept))
}

module silent_change {
  import call_order(
    IDS = Set("c", "d"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("a_change_takes_a_revision"),
  ).* from "./call_order"

  run changeOfTheListIsNotLearnedTest =
    init
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .then(listChanges("c"))
      .then(replyLeaves("c"))
      .then(replyArrives)
      .expect(not(theNewestIsKept))
}

module counter_of_a_call {
  import call_order(
    IDS = Set("c", "d"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("one_counter_for_all_calls"),
  ).* from "./call_order"

  run callThatComesBackLooksOlderTest =
    init
      .then(callShows("c"))
      .then(callChanges("c"))
      .then(callEnds("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .then(callComesBack("c"))
      .then(replyLeaves("c"))
      .expect(not(aLaterPairIsALaterChange))
      .then(replyArrives)
      .expect(not(theNewestIsKept))
}

module absence_without_a_revision {
  import call_order(
    IDS = Set("c", "d"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("an_absence_has_a_revision"),
  ).* from "./call_order"

  run lateListHidesACallThatShowedSinceTest =
    init
      .then(listLeaves)
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .expect(s.known.get("c").on)
      .then(replyArrives)
      .expect(and { not(s.known.get("c").on), not(theNewestIsKept) })

  run lateNotFoundHidesACallThatShowedSinceTest =
    init
      .then(notFoundLeaves("c"))
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .then(replyArrives)
      .expect(and { not(s.known.get("c").on), not(theNewestIsKept) })
}

module list_is_forgotten {
  import call_order(
    IDS = Set("c", "d"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("a_list_is_kept"),
  ).* from "./call_order"

  run lateReplyShowsACallThatTheListNeverNamedTest =
    init
      .then(callShows("c"))
      .then(replyLeaves("c"))
      .then(callEnds("c"))
      .then(streamBegins)
      .then(eventArrives)
      .expect(theNewestIsKept)
      .then(replyArrives)
      .expect(and { s.known.get("c").on, not(theNewestIsKept) })

  run repeatedFactShowsACallThatTheListEndedTest =
    init
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(replyLeaves("c"))
      .then(eventArrives)
      .expect(s.known.get("c").on)
      .then(callEnds("c"))
      .then(streamBegins)
      .then(eventArrives)
      .expect(and { not(s.known.get("c").on), theNewestIsKept })
      .then(replyArrives)
      .expect(and { s.known.get("c").on, not(theNewestIsKept) })

  run lateReplyShowsASecondCallThatWasNeverSeenTest =
    init
      .then(callShows("c"))
      .then(callShows("d"))
      .then(replyLeaves("d"))
      .then(callEnds("d"))
      .then(streamBegins)
      .then(eventArrives)
      .expect(and { s.known.get("c").on, not(s.known.get("d").on) })
      .then(replyArrives)
      .expect(and { s.known.get("d").on, not(theNewestIsKept) })
}

module end_under_a_list {
  import call_order(
    IDS = Set("c", "d"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("an_end_outlives_a_list"),
  ).* from "./call_order"

  run listTakesAwayHowACallEndedTest =
    init
      .then(callShows("c"))
      .then(callEnds("c"))
      .then(replyLeaves("c"))
      .then(callShows("d"))
      .then(streamBegins)
      .then(eventArrives)
      .then(replyArrives)
      .expect(and { s.ended.get("c").rev == 0, not(theNewestEndIsKept) })
}

module not_found_for_every_call {
  import call_order(
    IDS = Set("c", "d"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("a_not_found_denies_one_call"),
  ).* from "./call_order"

  run notFoundForOneCallHidesAnotherTest =
    init
      .then(callShows("d"))
      .then(eventLeaves("d"))
      .then(eventArrives)
      .then(callShows("c"))
      .then(callEnds("c"))
      .then(notFoundLeaves("c"))
      .then(replyArrives)
      .expect(and { not(s.known.get("d").on), not(theNewestIsKept) })
}

module earlier_run_stays {
  import call_order(
    IDS = Set("c", "d"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set("a_larger_run_drops_every_call"),
  ).* from "./call_order"

  run callOfTheEarlierRunStaysOnTest =
    init
      .then(callShows("d"))
      .then(eventLeaves("d"))
      .then(eventArrives)
      .then(restarts)
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .expect(and { s.known.get("d").on, not(theNewestIsKept) })
}

module as_written {
  import call_order(
    IDS = Set("c", "d"),
    MAX_CHANGES = 6,
    MAX_RUNS = 2,
    LEFT_OUT = Set(),
  ).* from "./call_order"

  run laterFactIsKeptWhenTheEventComesLastTest =
    init
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(callEnds("c"))
      .then(replyLeaves("c"))
      .then(replyArrives)
      .then(eventArrives)
      .expect(and { theNewestIsKept, not(s.known.get("c").on), s.known.get("c").rev == 2 })

  run laterFactIsKeptWhenTheReplyComesLastTest =
    init
      .then(callShows("c"))
      .then(replyLeaves("c"))
      .then(callChanges("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .then(replyArrives)
      .expect(and { theNewestIsKept, s.known.get("c").rev == 2 })

  run factOfAnEarlierRunIsDroppedTest =
    init
      .then(callShows("c"))
      .then(callChanges("c"))
      .then(callChanges("c"))
      .then(eventLeaves("c"))
      .then(restarts)
      .then(listLeaves)
      .then(replyArrives)
      .then(eventArrives)
      .expect(and { theNewestIsKept, s.known.get("c").runs == 2, not(s.known.get("c").on) })

  run factOfTheNewRunIsKeptTest =
    init
      .then(callShows("c"))
      .then(callChanges("c"))
      .then(callChanges("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .then(restarts)
      .then(callShows("c"))
      .then(replyLeaves("c"))
      .expect(aLaterPairIsALaterChange)
      .then(replyArrives)
      .expect(and { theNewestIsKept, s.known.get("c").runs == 2, s.known.get("c").rev == 1 })

  run callOfTheEarlierRunIsDroppedWithTheNewRunTest =
    init
      .then(callShows("d"))
      .then(eventLeaves("d"))
      .then(eventArrives)
      .then(restarts)
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .expect(and { theNewestIsKept, s.known.get("c").on, not(s.known.get("d").on) })

  run changeOfTheListIsLearnedTest =
    init
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .then(listChanges("c"))
      .then(replyLeaves("c"))
      .then(replyArrives)
      .expect(and { theNewestIsKept, s.known.get("c").rev == 2 })

  run callThatComesBackIsNewerTest =
    init
      .then(callShows("c"))
      .then(callChanges("c"))
      .then(callEnds("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .then(callComesBack("c"))
      .then(replyLeaves("c"))
      .then(replyArrives)
      .expect(and { theNewestIsKept, s.known.get("c").on, s.known.get("c").rev == 4 })

  run lateListIsDroppedTest =
    init
      .then(listLeaves)
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .then(replyArrives)
      .expect(and { theNewestIsKept, s.known.get("c").on })

  run lateNotFoundIsDroppedTest =
    init
      .then(notFoundLeaves("c"))
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(eventArrives)
      .then(replyArrives)
      .expect(and { theNewestIsKept, s.known.get("c").on })

  run laterListEndsTheCallTest =
    init
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(callEnds("c"))
      .then(listLeaves)
      .then(eventArrives)
      .expect(s.known.get("c").on)
      .then(replyArrives)
      .expect(and { theNewestIsKept, not(s.known.get("c").on) })

  run listDeniesACallThatItNeverNamedTest =
    init
      .then(callShows("c"))
      .then(replyLeaves("c"))
      .then(callEnds("c"))
      .then(streamBegins)
      .then(eventArrives)
      .then(replyArrives)
      .expect(and { theNewestIsKept, not(s.known.get("c").on) })

  run listDeniesACallThatItEndedWhenAFactIsRepeatedTest =
    init
      .then(callShows("c"))
      .then(eventLeaves("c"))
      .then(replyLeaves("c"))
      .then(eventArrives)
      .then(callEnds("c"))
      .then(streamBegins)
      .then(eventArrives)
      .then(replyArrives)
      .expect(and { theNewestIsKept, not(s.known.get("c").on) })

  run listDeniesASecondCallThatWasNeverSeenTest =
    init
      .then(callShows("c"))
      .then(callShows("d"))
      .then(replyLeaves("d"))
      .then(callEnds("d"))
      .then(streamBegins)
      .then(eventArrives)
      .then(replyArrives)
      .expect(and { theNewestIsKept, s.known.get("c").on, not(s.known.get("d").on) })

  run callThatShowsAfterTheListIsKeptTest =
    init
      .then(callShows("c"))
      .then(callEnds("c"))
      .then(streamBegins)
      .then(callComesBack("c"))
      .then(replyLeaves("c"))
      .then(replyArrives)
      .expect(s.known.get("c").on)
      .then(eventArrives)
      .expect(and { theNewestIsKept, s.known.get("c").on, s.known.get("c").rev == 3 })

  run callInAListKeepsItsOwnPairTest =
    init
      .then(callShows("c"))
      .then(callShows("d"))
      .then(streamBegins)
      .then(eventArrives)
      .expect(and { s.known.get("c").rev == 1, s.known.get("d").rev == 2 })

  run endIsKeptUnderALaterListTest =
    init
      .then(callShows("c"))
      .then(callEnds("c"))
      .then(replyLeaves("c"))
      .then(callShows("d"))
      .then(streamBegins)
      .then(eventArrives)
      .expect(and { not(s.known.get("c").on), s.known.get("c").rev == 3 })
      .then(replyArrives)
      .expect(and {
        theNewestIsKept,
        theNewestEndIsKept,
        s.ended.get("c").rev == 2,
        not(s.known.get("c").on),
      })

  run notFoundDeniesItsCallAloneTest =
    init
      .then(callShows("d"))
      .then(eventLeaves("d"))
      .then(eventArrives)
      .then(callShows("c"))
      .then(replyLeaves("c"))
      .then(replyArrives)
      .then(callEnds("c"))
      .then(notFoundLeaves("c"))
      .then(replyArrives)
      .expect(and { theNewestIsKept, s.known.get("d").on, not(s.known.get("c").on) })
}

module run_is_used_again {
  import call_order(
    IDS = Set("c", "d"),
    MAX_CHANGES = 8,
    MAX_RUNS = 3,
    LEFT_OUT = Set("a_run_is_used_once"),
  ).* from "./call_order"

  run factOfTheFirstRunLooksNewInTheThirdTest =
    init
      .then(callShows("d"))
      .then(callShows("c"))
      .then(callChanges("c"))
      .then(eventLeaves("c"))
      .then(restarts)
      .then(callShows("d"))
      .then(restarts)
      .then(callShows("d"))
      .then(listLeaves)
      .then(replyArrives)
      .expect(and { s.known.get("d").on, not(s.known.get("c").on) })
      .then(eventArrives)
      .expect(and { s.known.get("c").on, not(theNewestIsKept) })
}

module three_runs_as_written {
  import call_order(
    IDS = Set("c", "d"),
    MAX_CHANGES = 8,
    MAX_RUNS = 3,
    LEFT_OUT = Set(),
  ).* from "./call_order"

  run factOfTheFirstRunIsDroppedInTheThirdTest =
    init
      .then(callShows("d"))
      .then(callShows("c"))
      .then(callChanges("c"))
      .then(eventLeaves("c"))
      .then(restarts)
      .then(callShows("d"))
      .then(restarts)
      .then(callShows("d"))
      .then(listLeaves)
      .then(replyArrives)
      .expect(and { s.known.get("d").on, not(s.known.get("c").on) })
      .then(eventArrives)
      .expect(and { theNewestIsKept, s.known.get("d").runs == 3, not(s.known.get("c").on) })
}
