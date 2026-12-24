module no_comparison {
  import pairing(MAX_BREAKS = 3, LEFT_OUT = Set("passkeys_are_compared")).* from "./pairing"

  run theOneInBetweenIsBondedTest =
    init
      .then(ownerPairs)
      .then(strangerStandsBetween)
      .then(ownerCompares)
      .then(answerArrives)
      .expect(not(noStrangerGetsTheLink))
}

module a_name_is_read {
  import pairing(MAX_BREAKS = 3, LEFT_OUT = Set("the_name_is_no_passkey")).* from "./pairing"

  run aNameThatHoldsThePasskeyBondsTheStrangerTest =
    init
      .then(ownerPairs)
      .then(strangerShows(1, NONE, 1))
      .then(ownerCompares)
      .then(answerArrives)
      .expect(not(noStrangerGetsTheLink))
}

module any_bond_counts {
  import pairing(MAX_BREAKS = 3, LEFT_OUT = Set("only_the_confirmed_one_counts")).* from "./pairing"

  run aStrangerThatNobodyConfirmedGetsTheLinkTest =
    init
      .then(ownerPairs)
      .then(strangerBondsUnasked)
      .expect(not(noStrangerGetsTheLink))
      .then(helperRemovesAStranger)
      .fail()
}

module any_phone_will_do {
  import pairing(MAX_BREAKS = 3, LEFT_OUT = Set("the_owner_knows_the_phone")).* from "./pairing"

  run theNextHelperTakesTheStrangerTest =
    init
      .then(ownerPairs)
      .then(strangerBondsUnasked)
      .then(helperDies)
      .then(helperStarts)
      .expect(not(noStrangerGetsTheLink))
}

module a_yes_for_anyone {
  import pairing(MAX_BREAKS = 3, LEFT_OUT = Set("answer_names_its_passkey")).* from "./pairing"

  run aLateYesBondsTheStrangerTest =
    init
      .then(ownerPairs)
      .then(phoneAsks)
      .then(ownerCompares)
      .then(phoneGivesUp)
      .then(ownerPairs)
      .then(strangerAsks)
      .then(answerArrives)
      .expect(not(noStrangerGetsTheLink))
}

module only_the_helper_closes {
  import pairing(MAX_BREAKS = 3, LEFT_OUT = Set("bluez_closes_the_window")).* from "./pairing"

  run theWindowOutlivesTheHelperTest =
    init
      .then(ownerPairs)
      .then(helperDies)
      .expect(s.window)
      .then(bluezClosesTheWindow)
      .fail()
}

module the_host_alone_is_asked {
  import pairing(MAX_BREAKS = 2, LEFT_OUT = Set("both_ends_are_compared")).* from "./pairing"

  run aBondThatThePhoneLostStaysLostTest =
    init
      .then(ownerPairs)
      .then(phoneAsks)
      .then(ownerCompares)
      .then(answerArrives)
      .then(phoneLosesItsBond)
      .then(ownerPairs)
      .fail()
}

module designed {
  import pairing(MAX_BREAKS = 3, LEFT_OUT = Set()).* from "./pairing"

  run thePhoneIsBondedTest =
    init
      .then(ownerPairs)
      .then(phoneAsks)
      .then(ownerCompares)
      .then(answerArrives)
      .expect(and { s.bond == "phone", not(s.window) })
      .then(ownerPairs)
      .fail()

  run aLateYesBondsNobodyTest =
    init
      .then(ownerPairs)
      .then(phoneAsks)
      .then(ownerCompares)
      .then(phoneGivesUp)
      .expect(not(s.window))
      .then(ownerPairs)
      .then(strangerAsks)
      .then(answerArrives)
      .expect(and { s.bond == "none", s.asker == "stranger" })

  run differentPasskeysBondNobodyTest =
    init
      .then(ownerPairs)
      .then(strangerShows(1, 2, 1))
      .then(ownerCompares)
      .then(answerArrives)
      .expect(and { s.bond == "none", not(s.window) })

  run aStrangerAloneGetsNoAnswerTest =
    init
      .then(ownerPairs)
      .then(strangerAsks)
      .then(ownerCompares)
      .fail()

  run aNameThatHoldsThePasskeyBondsNobodyTest =
    init
      .then(ownerPairs)
      .then(strangerShows(1, NONE, 1))
      .then(ownerCompares)
      .then(answerArrives)
      .expect(and { s.bond == "none", not(s.window) })

  run aStrangerThatNobodyConfirmedIsRemovedTest =
    init
      .then(ownerPairs)
      .then(strangerBondsUnasked)
      .expect(noStrangerGetsTheLink)
      .then(helperRemovesAStranger)
      .expect(s.bond == "none")

  run aStrangerIsRemovedAlsoByTheNextHelperTest =
    init
      .then(ownerPairs)
      .then(strangerBondsUnasked)
      .then(helperDies)
      .then(helperStarts)
      .expect(noStrangerGetsTheLink)
      .then(helperRemovesAStranger)
      .expect(s.bond == "none")

  run aPhoneWithAnOldBondIsBondedInOneWindowTest =
    init
      .then(ownerPairs)
      .then(phoneAsks)
      .then(ownerCompares)
      .then(answerArrives)
      .then(bondIsLost)
      .then(ownerPairs)
      .then(phoneDropsItsOldBond)
      .then(phoneAsks)
      .then(ownerCompares)
      .then(answerArrives)
      .expect(s.bond == "phone")

  run aBondThatThePhoneLostIsMadeAgainTest =
    init
      .then(ownerPairs)
      .then(phoneAsks)
      .then(ownerCompares)
      .then(answerArrives)
      .then(phoneLosesItsBond)
      .then(ownerPairs)
      .then(phoneAsks)
      .then(ownerCompares)
      .then(answerArrives)
      .expect(s.bond == "phone" and s.kept)

  run nobodyAsksBesideAnotherTest =
    init
      .then(ownerPairs)
      .then(phoneAsks)
      .then(strangerAsks)
      .fail()

  run nobodyAsksOutsideAWindowTest = init.then(phoneAsks).fail()

  run bluezClosesTheWindowOfADeadHelperTest =
    init
      .then(ownerPairs)
      .then(helperDies)
      .then(bluezClosesTheWindow)
      .expect(not(s.window))
}
