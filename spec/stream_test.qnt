module two_reads {
  import stream(ITEMS = Set("i1"), MAX_SEQ = 3, BATCH = 2, ONE_SNAPSHOT = false).* from "./stream"

  run messageStoredBetweenTheReadsIsSkippedTest =
    init
      .then(readMessages)
      .then(store)
      .then(change("i1"))
      .then(readItems)
      .expect(and { s.after == 2, s.toldMessages == Set(), not(nothingSkipped) })
      .then(readMessages)
      .then(readItems)
      .expect(not(nothingSkipped))
}

module one_snapshot {
  import stream(ITEMS = Set("i1", "i2"), MAX_SEQ = 5, BATCH = 2, ONE_SNAPSHOT = true).* from "./stream"

  run messageStoredAfterTheReadIsToldByTheNextTest =
    init
      .then(change("i1"))
      .then(read)
      .then(store)
      .then(change("i1"))
      .then(read)
      .expect(and { s.after == 3, s.toldMessages == Set(2), s.toldChange.get("i1") == 3, nothingSkipped })

  run fullBatchHoldsBackLaterChangesTest =
    init
      .then(store)
      .then(store)
      .then(store)
      .then(change("i1"))
      .then(read)
      .expect(and { s.after == 2, s.toldChange.get("i1") == 0, nothingSkipped })
      .then(read)
      .expect(and { s.after == 4, s.toldMessages == Set(1, 2, 3), s.toldChange.get("i1") == 4, nothingSkipped })
}
