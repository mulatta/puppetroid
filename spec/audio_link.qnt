module audio_link {
  type Part = str
  type Pairing = str

  const CHECK_PASSKEYS: bool
  const BLUEZ_CLOSES: bool
  const ONE_LINK: bool
  const LETS_GO: bool
  const TALK_ENDS: bool
  const HEARS_SILENCE: bool
  const MAX_BREAKS: int
  const MAX_CALLS: int

  type World = {
    helper: Part,
    stack: Part,
    links: int,
    near: bool,
    hostBond: str,
    phoneBond: str,
    window: bool,
    pairing: Pairing,
    profile: bool,
    sco: bool,
    call: int,
    phase: str,
    held: bool,
    returned: bool,
    talk: int,
    leaked: bool,
    breaks: int,
  }

  var s: World

  pure val NO_CALL: int = 0

  def bonded: bool = s.hostBond == "phone" and s.phoneBond == "host"
  def works: bool = s.helper == "up" and s.stack == "up"
  def active: bool = s.phase == "active"
  def exposed: bool = s.window and s.stack != "down"
  def quiet: bool = not(s.sco) or not(works)

  pure def withoutLink(w: World): World = { ...w, profile: false, sco: false }

  pure def withoutHelper(w: World): World =
    { ...withoutLink(w), helper: "down", links: 0, pairing: "no" }

  pure def withoutCall(w: World): World = {
    ...w,
    phase: "none",
    held: false,
    returned: false,
    sco: false,
    talk: if (TALK_ENDS) NO_CALL else w.talk,
  }

  action init = s' = {
    helper: "down",
    stack: "down",
    links: 0,
    near: true,
    hostBond: "none",
    phoneBond: "none",
    window: false,
    pairing: "no",
    profile: false,
    sco: false,
    call: NO_CALL,
    phase: "none",
    held: false,
    returned: false,
    talk: NO_CALL,
    leaked: false,
    breaks: 0,
  }

  action breaks(broken: World): bool = all {
    s.breaks < MAX_BREAKS,
    s' = { ...broken, breaks: s.breaks + 1 },
  }

  action stackStarts: bool = all {
    s.stack == "down",
    s' = { ...s, stack: "up" },
  }

  action helperStarts: bool = all {
    s.helper == "down",
    s.stack == "up",
    s' = { ...s, helper: "up", links: 1, window: false },
  }

  action secondHelper: bool = all {
    not(ONE_LINK),
    s.links == 1,
    s' = { ...s, links: 2 },
  }

  action helperDies: bool = all {
    s.helper == "up",
    breaks(withoutHelper(s)),
  }

  action helperHangs: bool = all {
    s.helper == "up",
    breaks({ ...s, helper: "hung" }),
  }

  action watchdogKills: bool = all {
    s.helper == "hung",
    s' = withoutHelper(s),
  }

  action stackDies: bool = all {
    s.stack == "up",
    breaks({ ...withoutHelper(s), stack: "down" }),
  }

  action stackHangs: bool = all {
    s.stack == "up",
    breaks({ ...s, stack: "hung" }),
  }

  action hungStackIsKilled: bool = all {
    s.stack == "hung",
    s' = { ...withoutHelper(s), stack: "down" },
  }

  action phoneLeaves: bool = all {
    s.near,
    breaks({ ...withoutLink(s), near: false, pairing: "no" }),
  }

  action phoneReturns: bool = all {
    not(s.near),
    s' = { ...s, near: true },
  }

  action phoneForgets: bool = all {
    s.phoneBond == "host",
    breaks({ ...withoutLink(s), phoneBond: "none" }),
  }

  action reconcilePairs: bool = all {
    works,
    s.near,
    not(bonded),
    s.pairing == "no",
    s.phase == "none",
    s' = {
      ...withoutLink(s),
      hostBond: "none",
      phoneBond: "none",
      window: true,
      pairing: "looking",
    },
  }

  action phoneAsks: bool = all {
    s.pairing == "looking",
    exposed,
    s' = { ...s, pairing: "same passkey" },
  }

  action strangerAsks: bool = all {
    s.pairing == "looking",
    exposed,
    breaks({ ...s, pairing: "other passkey" }),
  }

  action confirm: bool = all {
    works,
    s.pairing == "same passkey",
    s' = { ...s, hostBond: "phone", phoneBond: "host", pairing: "no" },
  }

  action otherPasskey: bool = all {
    works,
    s.pairing == "other passkey",
    s' = if (CHECK_PASSKEYS) { ...s, pairing: "no" }
      else { ...s, hostBond: "stranger", phoneBond: "stranger", pairing: "no" },
  }

  action pairingFails: bool = all {
    s.pairing != "no",
    breaks({ ...s, pairing: "no" }),
  }

  action helperCloses: bool = all {
    works,
    s.window,
    s.pairing == "no",
    s' = { ...s, window: false },
  }

  action bluezCloses: bool = all {
    BLUEZ_CLOSES,
    s.stack == "up",
    s.window,
    s' = { ...s, window: false, pairing: "no" },
  }

  action connect: bool = all {
    works,
    s.near,
    bonded,
    not(s.profile),
    not(s.returned),
    s' = { ...s, profile: true },
  }

  action ring: bool = all {
    s.phase == "none",
    s.pairing == "no",
    s.call < MAX_CALLS,
    s' = { ...s, call: s.call + 1, phase: "ringing" },
  }

  action adapterAnswers: bool = all {
    s.phase == "ringing",
    s' = { ...s, phase: "active", held: true },
  }

  action personAnswers: bool = all {
    s.phase == "ringing",
    s' = { ...s, phase: "active" },
  }

  action adapterListens: bool = all {
    active,
    s.held,
    s.talk == NO_CALL,
    s' = { ...s, talk: s.call },
  }

  action phoneOpensSco: bool = all {
    active,
    s.profile,
    s.stack == "up",
    not(s.sco),
    s' = { ...s, sco: true },
  }

  action chunk: bool = all {
    works,
    s.sco,
    s.talk != NO_CALL,
    s' = { ...s, leaked: s.leaked or not(s.held) or s.talk != s.call },
  }

  action helperLetsGo: bool = all {
    LETS_GO,
    works,
    active,
    not(s.held),
    s.sco,
    s' = { ...withoutLink(s), returned: true },
  }

  action ownerHangsUp: bool = all {
    active,
    s.held,
    if (HEARS_SILENCE) quiet else (s.links == 0 or (works and not(s.sco))),
    s' = withoutCall(s),
  }

  action callEnds: bool = all {
    s.phase != "none",
    s' = withoutCall(s),
  }

  action step: bool = any {
    stackStarts,
    helperStarts,
    secondHelper,
    helperDies,
    helperHangs,
    watchdogKills,
    stackDies,
    stackHangs,
    hungStackIsKilled,
    phoneLeaves,
    phoneReturns,
    phoneForgets,
    reconcilePairs,
    phoneAsks,
    strangerAsks,
    confirm,
    otherPasskey,
    pairingFails,
    helperCloses,
    bluezCloses,
    connect,
    ring,
    adapterAnswers,
    personAnswers,
    adapterListens,
    phoneOpensSco,
    chunk,
    helperLetsGo,
    ownerHangsUp,
    callEnds,
  }

  val oneLink: bool = s.links <= 1
  val noStrangerIsBonded: bool = s.hostBond != "stranger" and s.phoneBond != "stranger"
  val onlyAHeldCallIsHeard: bool = not(s.leaked)
  val audioNeedsTheBond: bool = s.sco implies bonded

  temporal hostRepairsItself = and {
    weakFair(stackStarts, s),
    weakFair(helperStarts, s),
    weakFair(watchdogKills, s),
    weakFair(hungStackIsKilled, s),
  }

  temporal windowCloses =
    (hostRepairsItself and weakFair(bluezCloses, s))
      implies always(exposed implies eventually(not(exposed)))

  temporal linkComesBack = and {
    hostRepairsItself,
    weakFair(phoneReturns, s),
    weakFair(reconcilePairs, s),
    strongFair(phoneAsks, s),
    strongFair(confirm, s),
    weakFair(otherPasskey, s),
    weakFair(connect, s),
    weakFair(callEnds, s),
  } implies always(eventually(s.profile))

  temporal noHeldCallStaysQuiet =
    weakFair(ownerHangsUp, s) implies
      always((active and s.held and quiet) implies eventually(not(active and quiet)))

  temporal aPersonGetsTheCall =
    (hostRepairsItself and weakFair(helperLetsGo, s)) implies
      always((active and not(s.held) and s.sco) implies eventually(not(s.sco)))

  val reachedAudio: bool = s.sco and s.held and s.talk == s.call
  val reachedReturnedCall: bool = active and s.returned
  val reachedSecondBond: bool = bonded and s.breaks > 0
  val reachedHungInACall: bool = active and s.held and s.helper == "hung"
}

module audio_link_designed {
  import audio_link(
    CHECK_PASSKEYS = true,
    BLUEZ_CLOSES = true,
    ONE_LINK = true,
    LETS_GO = true,
    TALK_ENDS = true,
    HEARS_SILENCE = true,
    MAX_BREAKS = 4,
    MAX_CALLS = 3,
  ).*
}
