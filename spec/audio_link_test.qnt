module no_comparison {
  import audio_link(
    CHECK_PASSKEYS = false,
    BLUEZ_CLOSES = true,
    ONE_LINK = true,
    LETS_GO = true,
    TALK_ENDS = true,
    HEARS_SILENCE = true,
    MAX_BREAKS = 2,
    MAX_CALLS = 2,
  ).* from "./audio_link"

  run paired =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(reconcilePairs)
      .then(phoneAsks)
      .then(confirm)
      .then(helperCloses)
      .then(connect)

  run aStrangerInRangeIsBondedTest =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(reconcilePairs)
      .then(strangerAsks)
      .then(otherPasskey)
      .expect(not(noStrangerIsBonded))
}

module only_the_helper_closes {
  import audio_link(
    CHECK_PASSKEYS = true,
    BLUEZ_CLOSES = false,
    ONE_LINK = true,
    LETS_GO = true,
    TALK_ENDS = true,
    HEARS_SILENCE = true,
    MAX_BREAKS = 2,
    MAX_CALLS = 2,
  ).* from "./audio_link"

  run paired =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(reconcilePairs)
      .then(phoneAsks)
      .then(confirm)
      .then(helperCloses)
      .then(connect)

  run theWindowOutlivesTheHelperTest =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(reconcilePairs)
      .then(helperDies)
      .expect(exposed)
      .then(bluezCloses)
      .fail()
}

module any_connection {
  import audio_link(
    CHECK_PASSKEYS = true,
    BLUEZ_CLOSES = true,
    ONE_LINK = false,
    LETS_GO = true,
    TALK_ENDS = true,
    HEARS_SILENCE = true,
    MAX_BREAKS = 2,
    MAX_CALLS = 2,
  ).* from "./audio_link"

  run paired =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(reconcilePairs)
      .then(phoneAsks)
      .then(confirm)
      .then(helperCloses)
      .then(connect)

  run aSecondHelperIsTakenTooTest =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(secondHelper)
      .expect(not(oneLink))
}

module keeps_every_call {
  import audio_link(
    CHECK_PASSKEYS = true,
    BLUEZ_CLOSES = true,
    ONE_LINK = true,
    LETS_GO = false,
    TALK_ENDS = true,
    HEARS_SILENCE = true,
    MAX_BREAKS = 2,
    MAX_CALLS = 2,
  ).* from "./audio_link"

  run paired =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(reconcilePairs)
      .then(phoneAsks)
      .then(confirm)
      .then(helperCloses)
      .then(connect)

  run aPersonHearsNothingTest =
    paired
      .then(ring)
      .then(personAnswers)
      .then(phoneOpensSco)
      .expect(s.sco)
      .then(helperLetsGo)
      .fail()
}

module talk_outlives_the_call {
  import audio_link(
    CHECK_PASSKEYS = true,
    BLUEZ_CLOSES = true,
    ONE_LINK = true,
    LETS_GO = true,
    TALK_ENDS = false,
    HEARS_SILENCE = true,
    MAX_BREAKS = 2,
    MAX_CALLS = 2,
  ).* from "./audio_link"

  run paired =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(reconcilePairs)
      .then(phoneAsks)
      .then(confirm)
      .then(helperCloses)
      .then(connect)

  run theNextCallIsHeardTest =
    paired
      .then(ring)
      .then(adapterAnswers)
      .then(phoneOpensSco)
      .then(adapterListens)
      .then(chunk)
      .expect(onlyAHeldCallIsHeard)
      .then(callEnds)
      .then(ring)
      .then(personAnswers)
      .then(phoneOpensSco)
      .then(chunk)
      .expect(not(onlyAHeldCallIsHeard))
}

module waits_for_a_drop {
  import audio_link(
    CHECK_PASSKEYS = true,
    BLUEZ_CLOSES = true,
    ONE_LINK = true,
    LETS_GO = true,
    TALK_ENDS = true,
    HEARS_SILENCE = false,
    MAX_BREAKS = 2,
    MAX_CALLS = 2,
  ).* from "./audio_link"

  run paired =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(reconcilePairs)
      .then(phoneAsks)
      .then(confirm)
      .then(helperCloses)
      .then(connect)

  run aHungHelperKeepsTheCallTest =
    paired
      .then(ring)
      .then(adapterAnswers)
      .then(phoneOpensSco)
      .then(helperHangs)
      .expect(quiet)
      .then(ownerHangsUp)
      .fail()
}

module designed {
  import audio_link(
    CHECK_PASSKEYS = true,
    BLUEZ_CLOSES = true,
    ONE_LINK = true,
    LETS_GO = true,
    TALK_ENDS = true,
    HEARS_SILENCE = true,
    MAX_BREAKS = 2,
    MAX_CALLS = 2,
  ).* from "./audio_link"

  run paired =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(reconcilePairs)
      .then(phoneAsks)
      .then(confirm)
      .then(helperCloses)
      .then(connect)

  run differentPasskeysBondNobodyTest =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(reconcilePairs)
      .then(strangerAsks)
      .then(otherPasskey)
      .expect(and { s.hostBond == "none", s.phoneBond == "none" })
      .then(helperCloses)
      .expect(not(exposed))

  run nobodyAsksOutsideTheWindowTest =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(phoneAsks)
      .fail()

  run bluezClosesTheWindowOfADeadHelperTest =
    init
      .then(stackStarts)
      .then(helperStarts)
      .then(reconcilePairs)
      .then(helperDies)
      .then(bluezCloses)
      .expect(not(exposed))

  run aBondThatExistsStartsNoPairingTest =
    paired
      .expect(bonded)
      .then(reconcilePairs)
      .fail()

  run aPhoneThatForgotTheBondIsPairedAgainTest =
    paired
      .then(phoneForgets)
      .then(connect)
      .fail()

  run theBondComesBackTest =
    paired
      .then(phoneForgets)
      .then(reconcilePairs)
      .then(phoneAsks)
      .then(confirm)
      .then(helperCloses)
      .then(connect)
      .expect(s.profile)

  run theLinkComesBackAfterTheStackTest =
    paired
      .then(stackDies)
      .expect(and { s.helper == "down", bonded })
      .then(stackStarts)
      .then(helperStarts)
      .then(connect)
      .expect(s.profile)

  run aPersonGetsTheCallTest =
    paired
      .then(ring)
      .then(personAnswers)
      .then(phoneOpensSco)
      .then(helperLetsGo)
      .expect(and { active, not(s.sco) })
      .then(connect)
      .fail()

  run theNextCallComesToTheHostAgainTest =
    paired
      .then(ring)
      .then(personAnswers)
      .then(phoneOpensSco)
      .then(helperLetsGo)
      .then(callEnds)
      .then(connect)
      .then(ring)
      .then(adapterAnswers)
      .then(phoneOpensSco)
      .expect(s.sco)

  run aHungHelperEndsTheCallTest =
    paired
      .then(ring)
      .then(adapterAnswers)
      .then(phoneOpensSco)
      .then(helperHangs)
      .then(ownerHangsUp)
      .expect(not(active))
}
