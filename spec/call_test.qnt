module no_holder_check {
  import call(
    ADAPTERS = Set("agent", "reader"),
    HOLDER_ONLY = false,
    ONE_END = true,
    MAX_CUTS = 1,
  ).* from "./call"

  run anotherAdapterHearsTheCallTest =
    init
      .then(answer("agent"))
      .then(becomeActive)
      .then(linkUp)
      .then(open("reader"))
      .then(chunk)
      .expect(not(onlyTheHolderHears))
}

module two_ends {
  import call(
    ADAPTERS = Set("agent"),
    HOLDER_ONLY = true,
    ONE_END = false,
    MAX_CUTS = 1,
  ).* from "./call"

  run linkDropsAfterTheAdapterEndedTest =
    init
      .then(answer("agent"))
      .then(becomeActive)
      .then(linkUp)
      .then(chunk)
      .then(adapterEnds)
      .then(linkDrops)
      .then(ownerEnds)
      .expect(not(oneEnd))
}

module as_coded {
  import call(
    ADAPTERS = Set("agent", "reader"),
    HOLDER_ONLY = true,
    ONE_END = true,
    MAX_CUTS = 1,
  ).* from "./call"

  run anotherAdapterGetsNoAudioTest =
    init
      .then(answer("agent"))
      .then(becomeActive)
      .then(linkUp)
      .then(open("reader"))
      .fail()

  run linkThatDropsEndsTheCallTest =
    init
      .then(answer("agent"))
      .then(becomeActive)
      .then(linkUp)
      .then(open("agent"))
      .then(chunk)
      .then(linkDrops)
      .expect(and { s.connected == NOBODY, s.phase == "active" })
      .then(ownerEnds)
      .then(phoneEnds)
      .expect(and { s.phase == "ended", oneEnd })

  run linkDropsAfterTheAdapterEndedTest =
    init
      .then(answer("agent"))
      .then(becomeActive)
      .then(linkUp)
      .then(chunk)
      .then(adapterEnds)
      .then(linkDrops)
      .then(ownerEnds)
      .fail()

  run callThatAPersonAnsweredOutlivesTheLinkTest =
    init
      .then(becomeActive)
      .then(linkUp)
      .then(linkDrops)
      .expect(s.audio == "no audio yet")
      .then(ownerEnds)
      .fail()

  run callThatNobodyAttendsEndsTest =
    init
      .then(answer("agent"))
      .then(becomeActive)
      .then(linkUp)
      .then(open("agent"))
      .then(chunk)
      .then(close)
      .then(unattendedIsOver)
      .then(ownerEnds)
      .then(phoneEnds)
      .expect(and { s.phase == "ended", oneEnd })

  run callWithAnAudioConnectionIsAttendedTest =
    init
      .then(answer("agent"))
      .then(becomeActive)
      .then(linkUp)
      .then(open("agent"))
      .then(unattendedIsOver)
      .fail()

  run callThatAPersonAnsweredNeedsNoAdapterTest =
    init
      .then(becomeActive)
      .then(linkUp)
      .then(unattendedIsOver)
      .fail()

  run endThatWasLostGoesOverTheNextLinkTest =
    init
      .then(answer("agent"))
      .then(becomeActive)
      .then(waitIsOver)
      .then(ownerEnds)
      .then(usbDrops)
      .then(usbUp)
      .then(ownerEnds)
      .then(phoneEnds)
      .expect(s.phase == "ended")
}
