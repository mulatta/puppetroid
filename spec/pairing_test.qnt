module no_comparison {
  import pairing(MAX_BREAKS = 3, LEFT_OUT = Set("passkeys_are_compared")).* from "./pairing"

  run theOneInBetweenIsBondedTest =
    init
      .then(ownerPairs)
      .then(strangerStandsBetween)
      .then(ownerCompares)
      .then(answerArrives)
      .expect(not(noStrangerIsBonded))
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
      .expect(not(noStrangerIsBonded))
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
      .then(strangerStandsBetween)
      .then(ownerCompares)
      .then(answerArrives)
      .expect(and { s.bond == "none", not(s.window) })

  run aStrangerAloneGetsNoAnswerTest =
    init
      .then(ownerPairs)
      .then(strangerAsks)
      .then(ownerCompares)
      .fail()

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
