module last_read_of_the_client {
  import shown_screen(
    CLIENT_OF = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    WRITES_NAME_A_SCREEN = false,
    TABLE_OF_ITS_CLIENT = true,
    NAMES_NEVER_RETURN = true,
    LOSS_EMPTIES_THE_TABLE = true,
    CALL_KEEPS_ITS_TABLE = true,
    MAX_VERSION = 3,
    MAX_NAME = 4,
    MAX_CALLS = 2,
    MAX_RIGHTS = 1,
  ).* from "./shown_screen"

  run lostAnswerThenRetryWritesTwiceTest =
    init
      .then(read("a1"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .then(write("a1"))
      .then(writeRuns({ conversation: "a1", client: "a", write: true, seen: 0, rights: 0 }, false))
      .then(write("a1"))
      .then(writeRuns({ conversation: "a1", client: "a", write: true, seen: 1, rights: 0 }, true))
      .expect(version == 2 and not(writesOnAGottenScreen))

  run otherConversationWritesUnreadTest =
    init
      .then(read("a1"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .then(write("a2"))
      .then(writeRuns({ conversation: "a2", client: "a", write: true, seen: 0, rights: 0 }, true))
      .expect(not(writesOnAGottenScreen))
}

module one_table_for_all {
  import shown_screen(
    CLIENT_OF = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    WRITES_NAME_A_SCREEN = true,
    TABLE_OF_ITS_CLIENT = false,
    NAMES_NEVER_RETURN = true,
    LOSS_EMPTIES_THE_TABLE = true,
    CALL_KEEPS_ITS_TABLE = true,
    MAX_VERSION = 3,
    MAX_NAME = 4,
    MAX_CALLS = 2,
    MAX_RIGHTS = 1,
  ).* from "./shown_screen"

  run nameOfAnotherClientWritesTest =
    init
      .then(read("a1"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .then(write("b1"))
      .then(writeRuns({ conversation: "b1", client: "b", write: true, seen: 0, rights: 0 }, true))
      .expect(not(writesOnAGottenScreen))
}

module counted_names {
  import shown_screen(
    CLIENT_OF = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    WRITES_NAME_A_SCREEN = true,
    TABLE_OF_ITS_CLIENT = true,
    NAMES_NEVER_RETURN = false,
    LOSS_EMPTIES_THE_TABLE = true,
    CALL_KEEPS_ITS_TABLE = true,
    MAX_VERSION = 3,
    MAX_NAME = 4,
    MAX_CALLS = 2,
    MAX_RIGHTS = 1,
  ).* from "./shown_screen"

  run nameReturnsAfterARestartTest =
    init
      .then(read("a1"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .then(othersWrite)
      .then(restart)
      .then(read("a2"))
      .then(readRuns({ conversation: "a2", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .then(write("a1"))
      .then(writeRuns({ conversation: "a1", client: "a", write: true, seen: 1, rights: 0 }, true))
      .expect(not(writesOnAGottenScreen))
}

module loss_keeps_the_table {
  import shown_screen(
    CLIENT_OF = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    WRITES_NAME_A_SCREEN = true,
    TABLE_OF_ITS_CLIENT = true,
    NAMES_NEVER_RETURN = true,
    LOSS_EMPTIES_THE_TABLE = false,
    CALL_KEEPS_ITS_TABLE = true,
    MAX_VERSION = 3,
    MAX_NAME = 4,
    MAX_CALLS = 2,
    MAX_RIGHTS = 1,
  ).* from "./shown_screen"

  run nameFromBeforeALossWritesTest =
    init
      .then(read("a1"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .then(loses("a"))
      .then(write("a1"))
      .then(writeRuns({ conversation: "a1", client: "a", write: true, seen: 0, rights: 1 }, true))
      .expect(not(writesOnNoScreenFromBeforeALoss))
}

module call_takes_the_newest_table {
  import shown_screen(
    CLIENT_OF = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    WRITES_NAME_A_SCREEN = true,
    TABLE_OF_ITS_CLIENT = true,
    NAMES_NEVER_RETURN = true,
    LOSS_EMPTIES_THE_TABLE = true,
    CALL_KEEPS_ITS_TABLE = false,
    MAX_VERSION = 3,
    MAX_NAME = 4,
    MAX_CALLS = 2,
    MAX_RIGHTS = 1,
  ).* from "./shown_screen"

  run readThatALossOvertookWritesTest =
    init
      .then(read("a1"))
      .then(loses("a"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .then(write("a1"))
      .then(writeRuns({ conversation: "a1", client: "a", write: true, seen: 0, rights: 1 }, true))
      .expect(not(writesOnNoScreenFromBeforeALoss))
}

module as_coded {
  import shown_screen(
    CLIENT_OF = Map("a1" -> "a", "a2" -> "a", "b1" -> "b"),
    WRITES_NAME_A_SCREEN = true,
    TABLE_OF_ITS_CLIENT = true,
    NAMES_NEVER_RETURN = true,
    LOSS_EMPTIES_THE_TABLE = true,
    CALL_KEEPS_ITS_TABLE = true,
    MAX_VERSION = 3,
    MAX_NAME = 4,
    MAX_CALLS = 2,
    MAX_RIGHTS = 1,
  ).* from "./shown_screen"

  run retryAfterALostAnswerIsStaleTest =
    init
      .then(read("a1"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .then(write("a1"))
      .then(writeRuns({ conversation: "a1", client: "a", write: true, seen: 0, rights: 0 }, false))
      .then(write("a1"))
      .then(isRefused({ conversation: "a1", client: "a", write: true, seen: 0, rights: 0 }))
      .expect(version == 1 and writesOnAGottenScreen)

  run conversationThatReadNothingCannotWriteTest =
    init
      .then(read("a1"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .expect(mayName("a1") == Set(0) and mayName("a2") == Set())

  run nameOfAnotherClientNamesNothingTest =
    init
      .then(read("a1"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .expect(mayName("b1") == Set())

  run nameFromBeforeARestartCannotWriteTest =
    init
      .then(read("a1"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .then(restart)
      .then(read("a2"))
      .then(readRuns({ conversation: "a2", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .expect(mayName("a1") == Set() and mayName("a2") == Set(0))

  run nameFromBeforeALossCannotWriteTest =
    init
      .then(read("a1"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .then(read("b1"))
      .then(readRuns({ conversation: "b1", client: "b", write: false, seen: NONE, rights: 0 }, true))
      .then(loses("a"))
      .expect(mayName("a1") == Set() and mayName("b1") == Set(0))

  run readThatALossOvertookNamesNothingTest =
    init
      .then(read("a1"))
      .then(loses("a"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .expect(mayName("a1") == Set())

  run writeThatALossOvertookIsRefusedTest =
    init
      .then(read("a1"))
      .then(readRuns({ conversation: "a1", client: "a", write: false, seen: NONE, rights: 0 }, true))
      .then(write("a1"))
      .then(loses("a"))
      .then(isRefused({ conversation: "a1", client: "a", write: true, seen: 0, rights: 0 }))
      .expect(version == 0)
}
