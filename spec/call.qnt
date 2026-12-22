module call {
  type Adapter = str
  type Phase = str
  type Audio = str

  const ADAPTERS: Set[Adapter]
  const HOLDER_ONLY: bool
  const ONE_END: bool
  const MAX_CUTS: int

  pure val NOBODY: Adapter = "nobody"

  type World = {
    phase: Phase,
    holder: Adapter,
    link: bool,
    audio: Audio,
    connected: Adapter,
    usb: bool,
    cuts: int,
    ending: bool,
    ends: int,
    leaked: bool,
  }

  var s: World

  def held: bool = s.phase == "active" and s.holder != NOBODY

  pure def ended(w: World): World =
    { ...w, phase: "ended", audio: "ended", connected: NOBODY, ending: false }

  pure def lost(w: World): World = { ...w, audio: "ended", connected: NOBODY }

  action init = s' = {
    phase: "ringing",
    holder: NOBODY,
    link: false,
    audio: "no audio yet",
    connected: NOBODY,
    usb: true,
    cuts: 0,
    ending: false,
    ends: 0,
    leaked: false,
  }

  action answer(a: Adapter): bool = all {
    s.phase == "ringing",
    s.holder == NOBODY,
    s.usb,
    s' = { ...s, holder: a },
  }

  action becomeActive: bool = all {
    s.phase == "ringing",
    s' = { ...s, phase: "active" },
  }

  action open(a: Adapter): bool = all {
    s.phase != "ended",
    not(HOLDER_ONLY) or a == s.holder,
    s.connected == NOBODY,
    s.audio != "ended",
    s.link,
    s' = { ...s, connected: a },
  }

  action close: bool = all {
    s.connected != NOBODY,
    s' = { ...s, connected: NOBODY },
  }

  action linkUp: bool = all {
    not(s.link),
    s' = { ...s, link: true },
  }

  action linkDrops: bool = all {
    s.link,
    s' = if (held) { ...lost(s), link: false } else { ...s, link: false },
  }

  action chunk: bool = all {
    held,
    s.link,
    s.audio != "ended",
    s' = {
      ...s,
      audio: "carrying",
      leaked: s.leaked or not(Set(NOBODY, s.holder).contains(s.connected)),
    },
  }

  action waitIsOver: bool = all {
    held,
    s.audio == "no audio yet",
    s' = lost(s),
  }

  action unattendedIsOver: bool = all {
    held,
    s.connected == NOBODY,
    s.audio != "ended",
    s' = lost(s),
  }

  action sendEnd: bool = all {
    s.phase != "ended",
    s.usb,
    not(ONE_END) or not(s.ending),
    s' = { ...s, ending: true, ends: s.ends + 1 },
  }

  action ownerEnds: bool = all {
    held,
    s.audio == "ended",
    sendEnd,
  }

  action adapterEnds: bool = all {
    s.ends <= 1,
    sendEnd,
  }

  action phoneEnds: bool = all {
    s.ending,
    s' = ended(s),
  }

  action otherPartyEnds: bool = all {
    s.phase != "ended",
    s' = ended(s),
  }

  action usbDrops: bool = all {
    s.usb,
    s.cuts < MAX_CUTS,
    s' = { ...s, usb: false, cuts: s.cuts + 1, ending: false, ends: 0 },
  }

  action usbUp: bool = all {
    not(s.usb),
    s' = { ...s, usb: true },
  }

  action graceIsOver: bool = all {
    not(s.usb),
    held,
    s' = ended(s),
  }

  action step: bool = {
    nondet a = ADAPTERS.oneOf()
    any {
      answer(a),
      becomeActive,
      open(a),
      close,
      linkUp,
      linkDrops,
      chunk,
      waitIsOver,
      unattendedIsOver,
      ownerEnds,
      adapterEnds,
      phoneEnds,
      otherPartyEnds,
      usbDrops,
      usbUp,
      graceIsOver,
    }
  }

  val onlyTheHolderHears: bool = not(s.leaked)
  val oneEnd: bool = s.ends <= 1
  val noConnectionWithoutAudio: bool = s.audio == "ended" implies s.connected == NOBODY

  temporal ownerAndPhoneGoOn = and {
    weakFair(waitIsOver, s),
    weakFair(unattendedIsOver, s),
    weakFair(ownerEnds, s),
    weakFair(phoneEnds, s),
    weakFair(usbUp, s),
  }

  temporal noCallWithoutALink = ownerAndPhoneGoOn implies and {
    always((held and s.audio == "ended") implies eventually(s.phase == "ended")),
    always((held and s.audio == "no audio yet") implies eventually(s.audio != "no audio yet")),
  }

  temporal noCallWithoutAnAdapter = ownerAndPhoneGoOn implies
    always((held and s.connected == NOBODY) implies
      eventually(s.connected != NOBODY or s.phase == "ended"))

  val reachedAudio: bool = s.audio == "carrying" and s.connected == s.holder
  val reachedEndOverASecondLink: bool = and {
    s.phase == "active",
    s.audio == "ended",
    s.cuts > 0,
    s.ending,
  }
}

module call_as_coded {
  import call(
    ADAPTERS = Set("agent", "reader"),
    HOLDER_ONLY = true,
    ONE_END = true,
    MAX_CUTS = 2,
  ).*
}
