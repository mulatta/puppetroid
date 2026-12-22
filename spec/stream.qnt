module stream {
  type Item = str

  const ITEMS: Set[Item]
  const MAX_SEQ: int
  const BATCH: int
  const ONE_SNAPSHOT: bool

  type World = {
    seq: int,
    messages: Set[int],
    changed: Item -> int,
    after: int,
    reading: bool,
    found: Set[int],
    toldMessages: Set[int],
    toldChange: Item -> int,
  }

  var s: World

  pure def items(w: World): Set[int] =
    ITEMS.map(i => w.changed.get(i)).exclude(Set(0))

  pure def firstAfter(seqs: Set[int], after: int): Set[int] = {
    val later = seqs.filter(q => q > after)
    later.filter(q => later.filter(p => p < q).size() < BATCH)
  }

  pure def last(seqs: Set[int]): int = seqs.fold(0, (a, b) => if (a > b) a else b)

  pure def completeTo(read: Set[int]): int = if (read.size() == BATCH) last(read) else MAX_SEQ

  pure def tell(w: World, messages: Set[int], items: Set[int]): World = {
    val ends = Set(completeTo(messages), completeTo(items))
    val told = messages.union(items).filter(q => ends.forall(end => q <= end))
    { ...w,
      after: last(told.union(Set(w.after))),
      reading: false,
      found: Set(),
      toldMessages: w.toldMessages.union(told.intersect(messages)),
      toldChange: ITEMS.mapBy(i =>
        if (told.contains(w.changed.get(i))) w.changed.get(i) else w.toldChange.get(i)),
    }
  }

  action init = s' = {
    seq: 0,
    messages: Set(),
    changed: ITEMS.mapBy(_ => 0),
    after: 0,
    reading: false,
    found: Set(),
    toldMessages: Set(),
    toldChange: ITEMS.mapBy(_ => 0),
  }

  action store: bool = all {
    s.seq < MAX_SEQ,
    s' = { ...s, seq: s.seq + 1, messages: s.messages.union(Set(s.seq + 1)) },
  }

  action change(i: Item): bool = all {
    s.seq < MAX_SEQ,
    s' = { ...s, seq: s.seq + 1, changed: s.changed.set(i, s.seq + 1) },
  }

  action read: bool = all {
    ONE_SNAPSHOT,
    s' = s.tell(firstAfter(s.messages, s.after), firstAfter(s.items(), s.after)),
  }

  action readMessages: bool = all {
    not(ONE_SNAPSHOT),
    not(s.reading),
    s' = { ...s, reading: true, found: firstAfter(s.messages, s.after) },
  }

  action readItems: bool = all {
    s.reading,
    s' = s.tell(s.found, firstAfter(s.items(), s.after)),
  }

  action step: bool = {
    nondet i = ITEMS.oneOf()
    any { store, change(i), read, readMessages, readItems }
  }

  val nothingSkipped: bool = and {
    s.messages.forall(q => q <= s.after implies s.toldMessages.contains(q)),
    ITEMS.forall(i => s.changed.get(i) <= s.after implies s.toldChange.get(i) == s.changed.get(i)),
  }

  temporal everythingTold = weakFair(read, s) implies and {
    1.to(MAX_SEQ).forall(q => always(s.messages.contains(q) implies eventually(s.toldMessages.contains(q)))),
    ITEMS.forall(i => eventually(always(s.toldChange.get(i) == s.changed.get(i)))),
  }
}

module stream_code {
  import stream(ITEMS = Set("i1", "i2"), MAX_SEQ = 6, BATCH = 2, ONE_SNAPSHOT = true).*
}
