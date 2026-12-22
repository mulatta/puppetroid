module one_read_per_client {
  import shown_screen(
    CONVERSATIONS = Set("a1", "a2"),
    NAME_GIVEN = false,
    NAMES_NEVER_RETURN = true,
    WAIT_NAMES_NONE = false,
    MAX_VERSION = 3,
    MAX_NAME = 4,
    MAX_CALLS = 2,
  ).* from "./shown_screen"

  run lostAnswerThenRetryWritesTwiceTest =
    init
      .then(read("a1"))
      .then(readRuns({ id: 0, conversation: "a1", write: false, seen: NONE }, true))
      .then(write("a1"))
      .then(writeRuns({ id: 0, conversation: "a1", write: true, seen: 0 }, false))
      .then(write("a1"))
      .then(writeRuns({ id: 0, conversation: "a1", write: true, seen: 1 }, true))
      .expect(version == 2 and not(writesOnAGottenScreen))

  run otherConversationWritesUnreadTest =
    init
      .then(read("a1"))
      .then(readRuns({ id: 0, conversation: "a1", write: false, seen: NONE }, true))
      .then(write("a2"))
      .then(writeRuns({ id: 0, conversation: "a2", write: true, seen: 0 }, true))
      .expect(not(writesOnAGottenScreen))

  run waitLetsAWriteThroughTest =
    init
      .then(waits)
      .then(write("a1"))
      .then(writeRuns({ id: 0, conversation: "a1", write: true, seen: 0 }, true))
      .expect(not(writesOnAGottenScreen))
}

module counted_names {
  import shown_screen(
    CONVERSATIONS = Set("a1", "a2"),
    NAME_GIVEN = true,
    NAMES_NEVER_RETURN = false,
    WAIT_NAMES_NONE = true,
    MAX_VERSION = 3,
    MAX_NAME = 4,
    MAX_CALLS = 2,
  ).* from "./shown_screen"

  run nameReturnsAfterARestartTest =
    init
      .then(read("a1"))
      .then(readRuns({ id: 0, conversation: "a1", write: false, seen: NONE }, true))
      .then(othersWrite)
      .then(restart)
      .then(read("a2"))
      .then(readRuns({ id: 0, conversation: "a2", write: false, seen: NONE }, true))
      .then(write("a1"))
      .then(writeRuns({ id: 0, conversation: "a1", write: true, seen: 1 }, true))
      .expect(not(writesOnAGottenScreen))
}

module as_named {
  import shown_screen(
    CONVERSATIONS = Set("a1", "a2"),
    NAME_GIVEN = true,
    NAMES_NEVER_RETURN = true,
    WAIT_NAMES_NONE = true,
    MAX_VERSION = 3,
    MAX_NAME = 4,
    MAX_CALLS = 2,
  ).* from "./shown_screen"

  run retryAfterALostAnswerIsStaleTest =
    init
      .then(read("a1"))
      .then(readRuns({ id: 0, conversation: "a1", write: false, seen: NONE }, true))
      .then(write("a1"))
      .then(writeRuns({ id: 0, conversation: "a1", write: true, seen: 0 }, false))
      .then(write("a1"))
      .then(writeIsStale({ id: 0, conversation: "a1", write: true, seen: 0 }))
      .expect(version == 1 and writesOnAGottenScreen)

  run retryBesideItsFirstIsStaleTest =
    init
      .then(read("a1"))
      .then(readRuns({ id: 0, conversation: "a1", write: false, seen: NONE }, true))
      .then(write("a1"))
      .then(write("a1"))
      .then(writeRuns({ id: 1, conversation: "a1", write: true, seen: 0 }, true))
      .then(writeIsStale({ id: 0, conversation: "a1", write: true, seen: 0 }))
      .expect(version == 1 and calls == Set() and writesOnAGottenScreen)

  run conversationThatReadNothingCannotWriteTest =
    init
      .then(read("a1"))
      .then(readRuns({ id: 0, conversation: "a1", write: false, seen: NONE }, true))
      .then(waits)
      .expect(mayName("a1") == Set(0) and mayName("a2") == Set())

  run nameFromBeforeARestartCannotWriteTest =
    init
      .then(read("a1"))
      .then(readRuns({ id: 0, conversation: "a1", write: false, seen: NONE }, true))
      .then(restart)
      .then(read("a2"))
      .then(readRuns({ id: 0, conversation: "a2", write: false, seen: NONE }, true))
      .expect(mayName("a1") == Set() and mayName("a2") == Set(0))
}
