module designed {
  import outbox_lanes(
    FILES = Set("broken", "file"),
    REACH_THE_PHONE = Set("file"),
    TEXTS = Set("text", "behind"),
    CHAT = Map("broken" -> "x1", "behind" -> "x1", "file" -> "x2", "text" -> "x3"),
    LIMIT = 1,
    TEXTS_LEAVE_A_SLOT = true,
    ENDED_FILE_GIVES_ITS_SLOT_UP = true,
    TIMES_OUTLIVE_A_FULL_LIMIT = true,
    TIMES_OUTLIVE_A_LINK = true,
    NEW_FILES_GO_BEHIND = true,
  ).* from "./outbox_lanes"

  val safety: bool = and { limitIsKept, orderWithinChat, onlyAWaitingFileHoldsASlot }

  run limitIsFullAndFreeAgainAndAgainTest =
    init
      .then(3.reps(_ =>
        arrive("text")
          .then(claimText)
          .then(textSettles)
          .expect(and { s.count() == LIMIT, safety })
          .then(windowPassesAnEndedSend)
          .expect(and { s.count() == 0, safety })))

  run fileThatWaitsForASlotGoesBeforeALaterTextTest =
    init
      .then(arrive("text"))
      .then(arrive("file"))
      .then(claimText)
      .then(textSettles)
      .then(arrive("text"))
      .then(pickFile)
      .expect(and { s.count() == LIMIT, s.turn == "file", s.file == NOBODY, safety })
      .then(windowPassesAnEndedSend)
      .expect(and { s.canLeave("text"), not(s.textMayGo("text")), safety })
      .then(pickFile)
      .then(askForTheClaim("file"))
      .then(fileSettles)
      .then(windowPassesAnEndedSend)
      .expect(and { s.state.get("file") == "new", s.textMayGo("text"), safety })

  run fileThatFailedLetsATextGoAndGoesAgainTest =
    init
      .then(arrive("file"))
      .then(arrive("text"))
      .then(pickFile)
      .expect(and { not(s.textMayGo("text")), safety })
      .then(tryFails)
      .then(claimText)
      .then(textSettles)
      .then(waitEnds)
      .then(windowPassesAnEndedSend)
      .then(pickFile)
      .then(askForTheClaim("file"))
      .expect(and { s.state.get("file") == "sending", safety })

  run shareThatDidNotHappenGivesItsSlotBackTest =
    init
      .then(arrive("file"))
      .then(arrive("text"))
      .then(pickFile)
      .then(askForTheClaim("file"))
      .expect(and { s.count() == LIMIT, safety })
      .then(fileGoesAgain)
      .expect(and { s.count() == 0, s.canLeave("file"), s.textMayGo("text"), safety })

  run brokenFileGoesBehindTheOtherAlsoAfterAFullLimitTest =
    init
      .then(arrive("broken"))
      .then(arrive("file"))
      .then(arrive("text"))
      .then(pickFile)
      .then(tryFails)
      .then(claimText)
      .then(textSettles)
      .then(waitEnds)
      .then(pickFile)
      .then(windowPassesAnEndedSend)
      .then(pickFile)
      .expect(and { s.file == "file", safety })

  run fileThatBreaksItsLinkGoesBehindTheOtherTest =
    init
      .then(arrive("broken"))
      .then(arrive("file"))
      .then(pickFile)
      .then(loseLink)
      .then(waitEnds)
      .then(newLink)
      .then(pickFile)
      .expect(and { s.file == "file", safety })

  run turnOutlivesALinkThatIsLostBetweenTriesTest =
    init
      .then(arrive("text"))
      .then(arrive("file"))
      .then(claimText)
      .then(textSettles)
      .then(pickFile)
      .then(loseLink)
      .then(arrive("text"))
      .then(windowPassesAnEndedSend)
      .then(newLink)
      .expect(and { s.turn == "file", not(s.textMayGo("text")), safety })
      .then(pickFile)
      .expect(and { s.file == "file", safety })

  run fileThatFailedGoesBeforeANewOneTest =
    init
      .then(arrive("file"))
      .then(pickFile)
      .then(tryFails)
      .then(waitEnds)
      .then(arrive("broken"))
      .then(pickFile)
      .expect(and { s.file == "file", safety })

  run fileThatEndsInItsTryHoldsNoSlotTest =
    init
      .then(arrive("file"))
      .then(arrive("text"))
      .then(pickFile)
      .then(expireOrDeny("file"))
      .expect(and { s.file == "file", s.textMayGo("text"), safety })
}

module texts_take_each_slot {
  import outbox_lanes(
    FILES = Set("file"),
    REACH_THE_PHONE = Set("file"),
    TEXTS = Set("text"),
    CHAT = Map("file" -> "x2", "text" -> "x3"),
    LIMIT = 1,
    TEXTS_LEAVE_A_SLOT = false,
    ENDED_FILE_GIVES_ITS_SLOT_UP = true,
    TIMES_OUTLIVE_A_FULL_LIMIT = true,
    TIMES_OUTLIVE_A_LINK = true,
    NEW_FILES_GO_BEHIND = true,
  ).* from "./outbox_lanes"

  pure val AS_BEFORE: World = {
    line: ["file", "text"],
    state: Map("file" -> "queued", "text" -> "queued"),
    counted: Set(),
    used: 0,
    turn: NOBODY,
    file: NOBODY,
    text: NOBODY,
    ready: ["file"],
    resting: [],
    linked: true,
  }

  run round =
    pickFile
      .then(claimText)
      .then(askForTheClaim("file"))
      .then(textSettles)
      .then(waitEnds)
      .then(arrive("text"))
      .then(windowPassesAnEndedSend)

  run fileNeverGetsItsClaimTest =
    init
      .then(arrive("file"))
      .then(arrive("text"))
      .then(round)
      .expect(s == AS_BEFORE)
      .then(round)
      .expect(s == AS_BEFORE)
}

module ended_file_keeps_its_slot {
  import outbox_lanes(
    FILES = Set("file"),
    REACH_THE_PHONE = Set("file"),
    TEXTS = Set("text"),
    CHAT = Map("file" -> "x2", "text" -> "x3"),
    LIMIT = 1,
    TEXTS_LEAVE_A_SLOT = true,
    ENDED_FILE_GIVES_ITS_SLOT_UP = false,
    TIMES_OUTLIVE_A_FULL_LIMIT = true,
    TIMES_OUTLIVE_A_LINK = true,
    NEW_FILES_GO_BEHIND = true,
  ).* from "./outbox_lanes"

  run textWaitsForAFileThatWillNotGoTest =
    init
      .then(arrive("file"))
      .then(arrive("text"))
      .then(pickFile)
      .then(expireOrDeny("file"))
      .expect(and { s.count() == 0, not(s.textMayGo("text")), not(onlyAWaitingFileHoldsASlot) })
}

module times_are_lost_at_a_full_limit {
  import outbox_lanes(
    FILES = Set("broken", "file"),
    REACH_THE_PHONE = Set("file"),
    TEXTS = Set("text"),
    CHAT = Map("broken" -> "x1", "file" -> "x2", "text" -> "x3"),
    LIMIT = 1,
    TEXTS_LEAVE_A_SLOT = true,
    ENDED_FILE_GIVES_ITS_SLOT_UP = true,
    TIMES_OUTLIVE_A_FULL_LIMIT = false,
    TIMES_OUTLIVE_A_LINK = true,
    NEW_FILES_GO_BEHIND = true,
  ).* from "./outbox_lanes"

  pure val AS_BEFORE: World = {
    line: ["broken", "file", "text"],
    state: Map("broken" -> "queued", "file" -> "queued", "text" -> "queued"),
    counted: Set(),
    used: 0,
    turn: "broken",
    file: NOBODY,
    text: NOBODY,
    ready: ["broken", "file"],
    resting: [],
    linked: true,
  }

  run round =
    pickFile
      .then(tryFails)
      .then(claimText)
      .then(textSettles)
      .then(arrive("text"))
      .then(pickFile)
      .then(windowPassesAnEndedSend)

  run brokenFileGoesFirstForEverTest =
    init
      .then(arrive("broken"))
      .then(arrive("file"))
      .then(arrive("text"))
      .then(round)
      .expect(s == AS_BEFORE)
      .then(round)
      .expect(s == AS_BEFORE)
}

module times_are_lost_with_the_link {
  import outbox_lanes(
    FILES = Set("broken", "file"),
    REACH_THE_PHONE = Set("file"),
    TEXTS = Set("text"),
    CHAT = Map("broken" -> "x1", "file" -> "x2", "text" -> "x3"),
    LIMIT = 1,
    TEXTS_LEAVE_A_SLOT = true,
    ENDED_FILE_GIVES_ITS_SLOT_UP = true,
    TIMES_OUTLIVE_A_FULL_LIMIT = true,
    TIMES_OUTLIVE_A_LINK = false,
    NEW_FILES_GO_BEHIND = true,
  ).* from "./outbox_lanes"

  pure val AS_BEFORE: World = {
    line: ["broken", "file"],
    state: Map("broken" -> "queued", "file" -> "queued", "text" -> "new"),
    counted: Set(),
    used: 0,
    turn: NOBODY,
    file: NOBODY,
    text: NOBODY,
    ready: [],
    resting: [],
    linked: true,
  }

  run round =
    pickFile
      .then(loseLink)
      .then(newLink)

  run fileThatBreaksTheLinkGoesFirstForEverTest =
    init
      .then(arrive("broken"))
      .then(arrive("file"))
      .then(round)
      .expect(s == AS_BEFORE)
      .then(round)
      .expect(s == AS_BEFORE)
}

module new_files_go_first {
  import outbox_lanes(
    FILES = Set("broken", "file"),
    REACH_THE_PHONE = Set("file"),
    TEXTS = Set("text"),
    CHAT = Map("broken" -> "x1", "file" -> "x2", "text" -> "x3"),
    LIMIT = 1,
    TEXTS_LEAVE_A_SLOT = true,
    ENDED_FILE_GIVES_ITS_SLOT_UP = true,
    TIMES_OUTLIVE_A_FULL_LIMIT = true,
    TIMES_OUTLIVE_A_LINK = true,
    NEW_FILES_GO_BEHIND = false,
  ).* from "./outbox_lanes"

  pure val AS_BEFORE: World = {
    line: ["file", "broken"],
    state: Map("broken" -> "queued", "file" -> "queued", "text" -> "new"),
    counted: Set(),
    used: 0,
    turn: NOBODY,
    file: NOBODY,
    text: NOBODY,
    ready: ["file"],
    resting: [],
    linked: true,
  }

  run round =
    pickFile
      .then(tryFails)
      .then(expireOrDeny("broken"))
      .then(arrive("broken"))

  run fileThatFailedOnceIsNotTriedAgainTest =
    init
      .then(arrive("file"))
      .then(pickFile)
      .then(tryFails)
      .then(waitEnds)
      .then(arrive("broken"))
      .then(round)
      .expect(s == AS_BEFORE)
      .then(round)
      .expect(s == AS_BEFORE)
}
