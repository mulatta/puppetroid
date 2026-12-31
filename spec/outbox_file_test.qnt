module designed {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run sentOnceAndNothingStaysBehindTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(seen)
      .then(commit("file"))
      .then(removeBody(0))
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(0).arrived == 1, s.disk == Set(), s.phoneFiles == Set(), safety })

  run sameRequestTwiceIsOneFileTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 1)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(seen)
      .then(commit("file"))
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 2)))
      .expect(and { s.count == 1, s.rows.get(0).arrived == 1, s.disk == Set(0), safety })

  run crashInTheUploadSendsItAgainTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(crash)
      .then(start)
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(seen)
      .then(commit("file"))
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(0).arrived == 1, safety })

  run linkThatBreaksInTheUploadSendsItAgainTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(uploadFails)
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(seen)
      .then(commit("file"))
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(0).arrived == 1, safety })

  run phoneThatSharesNothingGetsItAgainTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(refusedBefore("file"))
      .then(commit("file"))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(seen)
      .then(commit("file"))
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(0).arrived == 1, safety })

  run crashAfterTheShareIsUnknownAndFinalTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(crash)
      .then(start)
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 1)))
      .expect(and { s.count == 1, s.rows.get(0).state == "unknown", s.rows.get(0).arrived == 1, s.disk == Set(), safety })

  run fileThatNobodySawIsUnknownTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(notSeen("file"))
      .then(commit("file"))
      .expect(and { s.rows.get(0).state == "unknown", s.rows.get(0).arrived == 1, safety })

  run appThatAsksFirstLeavesTheFileUnknownTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "asks"))
      .then(appFetches(0))
      .expect(not(canBeSeen))
      .then(notSeen("file"))
      .then(commit("file"))
      .then(personAnswers(0))
      .expect(and { s.rows.get(0).state == "unknown", s.rows.get(0).arrived == 1, safety })

  run appThatNeverOpensTheFileLeavesItUnknownTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "ignores"))
      .expect(not(canBeSeen))
      .then(notSeen("file"))
      .then(commit("file"))
      .expect(and { s.rows.get(0).state == "unknown", s.rows.get(0).arrived == 0, safety })

  run shareThatRunsAfterTheCrashFindsNoFileTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(crash)
      .then(start)
      .then(phoneActs(0, "posts"))
      .expect(and { s.rows.get(0).state == "unknown", s.rows.get(0).arrived == 0, safety })

  run chatDeniedInTheUploadGetsNothingTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(deny("x1"))
      .then(uploadArrives)
      .then(dropUpload)
      .then(removeBody(0))
      .expect(and { s.rows.get(0).state == "failed", s.phoneFiles == Set(), s.disk == Set(), not(s.sendable(0)), safety })

  run textWaitsForTheFileBeforeItTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(storeBody("k2", "x1", "text"))
      .then(insertRow(ask("k2", "text", 1)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .expect(and { not(s.sendable(1)), safety })

  run textGoesAfterTheFileTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(storeBody("k2", "x1", "text"))
      .then(insertRow(ask("k2", "text", 1)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(seen)
      .then(commit("file"))
      .then(claim(1))
      .then(askPhone("text"))
      .then(phoneActs(1, "posts"))
      .then(commit("text"))
      .expect(and { s.rows.get(1).state == "executed", s.rows.get(1).arrived == 1, safety })

  run fileThatFindsTheScreenInUseEndsAndIsNeverSharedTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(leaseRefused)
      .then(endInUse)
      .then(removeBody(0))
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 1)))
      .expect(and { s.count == 1, s.rows.get(0).state == "failed", s.rows.get(0).reason == IN_USE, s.rows.get(0).app == NO_APP, s.disk == Set(), s.phoneFiles == Set(), not(s.sendable(0)), safety })

  run crashBeforeTheRefusalIsStoredSendsItAgainTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(leaseRefused)
      .then(read(0))
      .then(crash)
      .then(start)
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(seen)
      .then(commit("file"))
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(0).arrived == 1, not(s.rows.get(0).toldFailed), safety })

  run textGoesAfterAFileThatFoundTheScreenInUseTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(storeBody("k2", "x1", "text"))
      .then(insertRow(ask("k2", "text", 1)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(leaseRefused)
      .then(endInUse)
      .then(claim(1))
      .then(askPhone("text"))
      .then(phoneActs(1, "posts"))
      .then(commit("text"))
      .expect(and { s.rows.get(0).reason == IN_USE, s.rows.get(1).state == "executed", s.rows.get(1).arrived == 1, safety })

  run fileThatWentNowhereOnceMayFindTheScreenInUseTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(refusedBefore("file"))
      .then(commit("file"))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(leaseRefused)
      .then(endInUse)
      .then(read(0))
      .expect(and { s.rows.get(0).toldInUse, s.rows.get(0).arrived == 0, safety })

  run chatDeniedBesideTheRefusalKeepsItsReasonTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(leaseRefused)
      .then(deny("x1"))
      .then(endInUse)
      .expect(and { s.rows.get(0).state == "failed", s.rows.get(0).reason == "", s.phoneFiles == Set(), safety })
}

module claim_before_upload {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = false,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run crashInTheUploadLeavesADoubtTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(crash)
      .then(start)
      .expect(and { s.rows.get(0).state == "unknown", s.rows.get(0).arrived == 0, not(unknownOnlyFromTheShareOn) })
}

module claim_in_memory {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = false,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run crashAfterTheShareSendsItTwiceTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(crash)
      .then(start)
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .expect(and { s.rows.get(0).arrived == 2, not(arrivesAtMostOnce) })
}

module unknown_goes_again {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = false,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run fileThatNobodySawGoesTwiceTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(notSeen("file"))
      .then(commit("file"))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .expect(and { s.rows.get(0).arrived == 2, not(arrivesAtMostOnce) })
}

module row_before_body {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = false,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run crashBeforeTheBodyLeavesARowWithoutItTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(crash)
      .then(start)
      .expect(and { s.rows.get(0).state == "queued", s.disk == Set(), not(waitingFileIsOnDisk) })
}

module body_by_content {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = false,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run endOfOneFileTakesTheOtherTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(storeBody("k2", "x1", "file"))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(seen)
      .then(commit("file"))
      .then(removeBody(0))
      .then(insertRow(ask("k2", "file", 0)))
      .expect(and { s.rows.get(1).state == "queued", s.disk == Set(), not(waitingFileIsOnDisk) })
}

module no_second_look {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = false,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run deniedChatGetsTheFileTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(deny("x1"))
      .then(uploadArrives)
      .then(read(0))
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .expect(and { s.rows.get(0).toldFailed, s.rows.get(0).arrived == 1, not(stateIsTrue) })
}

module two_chats {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1", "x2"),
    MAX_ROWS = 2,
    MAX_BODIES = 2,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  run bothSendersAreInterruptedAtOnceTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow({ key: "k1", chat: "x1", content: "file", body: 0 }))
      .then(storeBody("k2", "x2", "text"))
      .then(insertRow({ key: "k2", chat: "x2", content: "text", body: 1 }))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(claim(1))
      .then(askPhone("file"))
      .then(askPhone("text"))
      .expect(and { s.rows.get(0).state == "sending", s.rows.get(1).state == "sending", s.shares == Set(0, 1), safety })
      .then(crash)
      .then(start)
      .then(phoneActs(0, "posts"))
      .then(phoneActs(1, "posts"))
      .expect(and { s.rows.get(0).state == "unknown", s.rows.get(1).state == "unknown", s.rows.get(0).arrived == 0, s.rows.get(1).arrived == 1, safety })
}

module fetch_is_enough {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("asks"),
    EVIDENCE = Set("fetched"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run fileThatTheAppAsksAboutIsToldAsSentTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "asks"))
      .then(appFetches(0))
      .then(seen)
      .then(commit("file"))
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(0).arrived == 0, not(stateIsTrue) })
}

module match_is_enough {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("ignores"),
    EVIDENCE = Set("matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run olderFileIsTakenForTheNewOneTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "ignores"))
      .then(seen)
      .then(commit("file"))
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(0).arrived == 0, not(stateIsTrue) })
}

module match_of_new_files {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("keeps"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = false,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run fileThatTheAppKeepsIsUnknownTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "keeps"))
      .then(appFetches(0))
      .expect(not(canBeSeen))
      .then(notSeen("file"))
      .then(commit("file"))
      .expect(and { s.rows.get(0).state == "unknown", s.rows.get(0).arrived == 0, safety })
}

module match_of_older_files {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("keeps"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run fileThatTheAppKeepsBesideAnOlderOneIsToldAsSentTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "keeps"))
      .then(appFetches(0))
      .then(seen)
      .then(commit("file"))
      .expect(and { s.rows.get(0).state == "executed", s.rows.get(0).arrived == 0, not(stateIsTrue) })
}

module in_use_from_silence {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = true,
    TOLD_BEFORE_STORED = false,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run silenceAfterTheShareIsToldAsInUseTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .then(notSeen("file"))
      .then(commit("file"))
      .then(read(0))
      .expect(and { s.rows.get(0).toldInUse, s.rows.get(0).arrived == 1, not(toldInUseIsNeverShared) })
}

module told_before_stored {
  import outbox_file(
    KEYS = Set("k1", "k2"),
    FILES = Set("file"),
    TEXTS = Set("text"),
    CHATS = Set("x1"),
    MAX_ROWS = 2,
    MAX_BODIES = 3,
    CLAIM_AFTER_UPLOAD = true,
    CLAIM_STORED = true,
    UNKNOWN_IS_FINAL = true,
    BODY_BEFORE_ROW = true,
    BODY_PER_REQUEST = true,
    CHECK_AGAIN_AT_CLAIM = true,
    APPS = Set("posts", "asks", "ignores"),
    EVIDENCE = Set("fetched", "matches"),
    OLDER_FILE_MATCHES = true,
    IN_USE_FROM_SILENCE = false,
    TOLD_BEFORE_STORED = true,
  ).* from "./outbox_file"

  pure def ask(k: Key, c: Content, n: int): Request = { key: k, chat: "x1", content: c, body: n }

  run crashAfterTheAnswerSharesTheFileTest =
    init
      .then(storeBody("k1", "x1", "file"))
      .then(insertRow(ask("k1", "file", 0)))
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(leaseRefused)
      .then(read(0))
      .then(crash)
      .then(start)
      .then(beginUpload(0))
      .then(uploadArrives)
      .then(claim(0))
      .then(askPhone("file"))
      .then(phoneActs(0, "posts"))
      .then(appFetches(0))
      .expect(and { s.rows.get(0).toldInUse, s.rows.get(0).arrived == 1, not(toldInUseIsNeverShared) })
}
