module call_service_replayed {
  import call_service(
    CLIENTS = Set("first", "second", "third"),
    TAKERS = Set("second", "third"),
    DIALERS = Set("first", "third"),
    MAX_DROPS = 2,
    LEFT_OUT = Set(),
  ).* from "./call_service"

  type Did =
    | Began
    | Answer
    | PhoneDecides
    | PhoneRefuses
    | ResultArrives
    | ResultNeverComes
    | BecomesActive
    | Connect
    | Take
    | TakeWithin
    | AudioOpens
    | WebsocketCloses
    | EndOverTheWebsocket
    | EndByRequest
    | DeclineByRequest
    | RequestEndsTheCall
    | RequestHasNoEffect
    | RequestIsObeyedWithoutEffect
    | RequestGetsNoWord
    | PhoneSaysWhatItTook
    | NobodyCame
    | TimePasses
    | TimeIsUp
    | EndWorks
    | PhoneTookNothing
    | EndHasNoEffect
    | EndStands
    | OtherPartyEnds
    | OwnerEnds
    | EndIsTold
    | OwnerIsLost
    | OwnerIsBack
    | ServiceDies
    | ServiceStarts
    | Deny
    | AnswerIsRefused
    | ConnectIsRefused
    | TakeIsRefused
    | EndRequestIsRefused
    | DeclineIsRefused
    | EndOverTheWebsocketIsIgnored
    | Dials
    | PhoneDials
    | PhoneRefusesTheDial
    | DialResultArrives
    | DialResultNeverComes
    | PickedUp
    | AnotherIdComesFirst
    | AnotherIdReplacesTheCall
    | DialIsRefused
    | DialIsRepeated

  var did: Did
  var by: Client
  var done: int
  var isOpen: bool

  action began = all {
    init,
    did' = Began,
    by' = NOBODY,
    done' = 0,
    isOpen' = false,
  }

  action beganFree = all {
    free,
    did' = Began,
    by' = NOBODY,
    done' = 0,
    isOpen' = false,
  }

  action beganEither = any { began, beganFree }

  action takeWithin(c: Client): bool = all {
    s.running,
    s.seen == "on",
    s.phase == Active,
    s.timed,
    s.holder == c,
    not(isEnding),
    s' = {
      ...s,
      seat: if (s.seat == NOBODY) c else s.seat,
      next: if (s.seat == NOBODY) s.next else c,
      audio: NOBODY,
      tail: s.trails(),
      late: s.late and s.moved,
      moved: true,
      stale: s.stale or s.seat != NOBODY,
    },
  }

  def ownerHasIt: bool = or {
    s.phase != Ringing,
    s.holder == NOBODY,
    not(s.isFree()),
  }

  action requestIsObeyedWithoutEffect: bool = all {
    s.owner,
    s.seen == "on",
    s.isLive(),
    ownerHasIt,
    not(requestIsRefused),
    requestStands,
  }

  action requestGetsNoWord: bool = all {
    s.request == "none",
    not(s.vacant),
    not(s.late),
    s.phase == Active implies s.audio != NOBODY,
    requestIsObeyedWithoutEffect,
  }

  action callGetsAnotherId: bool = all {
    s.running,
    s.owner,
    s.seen == "on",
    s.dial == Placed,
    s.isLive(),
    s.asked == "nothing",
    s.ending == "no",
    s' = s.ended().over(),
  }

  def opensNext(d: Did): bool =
    if (d == AudioOpens) true
    else if (d == WebsocketCloses or d == ServiceDies) false
    else isOpen

  def ownerMayBeFirst: bool =
    s.next == NOBODY and not(s.vacant and s.ending == "no" and s.seen == "on")

  action does(d: Did, c: Client): bool = all {
    if (d == Answer) answer(c)
    else if (d == PhoneDecides) phoneDecides
    else if (d == PhoneRefuses) phoneRefuses
    else if (d == ResultArrives) resultArrives
    else if (d == ResultNeverComes) resultNeverComes
    else if (d == BecomesActive) becomesActive
    else if (d == Connect) connect(c)
    else if (d == Take) take(c)
    else if (d == TakeWithin) takeWithin(c)
    else if (d == AudioOpens) audioOpens
    else if (d == WebsocketCloses) websocketCloses
    else if (d == EndOverTheWebsocket) all { isOpen, s.next == NOBODY, endOverTheWebsocket }
    else if (d == EndByRequest) endByRequest(c)
    else if (d == DeclineByRequest) declineByRequest(c)
    else if (d == RequestEndsTheCall) all { ownerHasIt, requestEndsTheCall }
    else if (d == RequestHasNoEffect) all { s.owner, ownerHasIt, requestHasNoEffect }
    else if (d == RequestIsObeyedWithoutEffect) requestIsObeyedWithoutEffect
    else if (d == RequestGetsNoWord) requestGetsNoWord
    else if (d == PhoneSaysWhatItTook) phoneSaysWhatItTook
    else if (d == NobodyCame) all { not(s.late), nobodyCame }
    else if (d == TimePasses) all { s.audio != NOBODY, timePasses }
    else if (d == TimeIsUp) timeIsUp
    else if (d == EndWorks) all { ownerHasIt, endWorks }
    else if (d == PhoneTookNothing) all { s.phase == Ringing or s.asked == "nothing", phoneTookNothing }
    else if (d == EndHasNoEffect) all { ownerHasIt, s.asked == "nothing", endHasNoEffect }
    else if (d == EndStands) all { ownerHasIt, s.asked == "nothing", endStands }
    else if (d == OtherPartyEnds) otherPartyEnds
    else if (d == OwnerEnds) all { ownerMayBeFirst, ownerEnds }
    else if (d == EndIsTold) endIsTold
    else if (d == OwnerIsLost) ownerIsLost
    else if (d == OwnerIsBack) ownerIsBack
    else if (d == ServiceDies) serviceDies
    else if (d == ServiceStarts) serviceStarts
    else if (d == Deny) deny
    else if (d == AnswerIsRefused) answerIsRefused(c)
    else if (d == ConnectIsRefused) connectIsRefused(c)
    else if (d == TakeIsRefused) takeIsRefused(c)
    else if (d == EndRequestIsRefused) endRequestIsRefused(c)
    else if (d == DeclineIsRefused) declineIsRefused(c)
    else if (d == EndOverTheWebsocketIsIgnored) all { isOpen, endOverTheWebsocketIsIgnored }
    else if (d == Dials) dial(c)
    else if (d == PhoneDials) phoneDials
    else if (d == PhoneRefusesTheDial) phoneRefusesTheDial
    else if (d == DialResultArrives) dialResultArrives
    else if (d == DialResultNeverComes) dialResultNeverComes
    else if (d == PickedUp) pickedUp
    else if (d == AnotherIdComesFirst) callGetsAnotherId
    else if (d == AnotherIdReplacesTheCall) callGetsAnotherId
    else if (d == DialIsRefused) dialIsRefused(c)
    else all { d == DialIsRepeated, dialIsRepeated(c) },
    did' = d,
    by' = c,
    done' = done + 1,
    isOpen' = opensNext(d),
  }

  action happens(d: Did): bool = does(d, NOBODY)

  action goesOn(c: Client): bool = any {
    does(Answer, c),
    happens(PhoneDecides),
    happens(PhoneRefuses),
    happens(ResultArrives),
    happens(ResultNeverComes),
    happens(BecomesActive),
    does(Connect, c),
    does(Take, c),
    does(TakeWithin, c),
    happens(AudioOpens),
    happens(WebsocketCloses),
    happens(EndOverTheWebsocket),
    does(EndByRequest, c),
    does(DeclineByRequest, c),
    happens(RequestEndsTheCall),
    happens(RequestHasNoEffect),
    happens(RequestIsObeyedWithoutEffect),
    happens(RequestGetsNoWord),
    happens(PhoneSaysWhatItTook),
    happens(NobodyCame),
    happens(TimePasses),
    happens(TimeIsUp),
    happens(EndWorks),
    happens(PhoneTookNothing),
    happens(EndHasNoEffect),
    happens(EndStands),
    happens(OwnerEnds),
    happens(EndIsTold),
    happens(OwnerIsBack),
    happens(ServiceStarts),
    does(Dials, c),
    happens(PhoneDials),
    happens(PhoneRefusesTheDial),
    happens(DialResultArrives),
    happens(DialResultNeverComes),
    happens(PickedUp),
  }

  action goesWrong: bool = any {
    happens(OtherPartyEnds),
    happens(AnotherIdComesFirst),
    happens(AnotherIdReplacesTheCall),
    happens(OwnerIsLost),
    happens(ServiceDies),
    happens(Deny),
  }

  action changesNothing(c: Client): bool = any {
    does(AnswerIsRefused, c),
    does(ConnectIsRefused, c),
    does(TakeIsRefused, c),
    does(EndRequestIsRefused, c),
    does(DeclineIsRefused, c),
    happens(EndOverTheWebsocketIsIgnored),
    does(DialIsRefused, c),
    does(DialIsRepeated, c),
  }

  action replayed = {
    nondet c = CLIENTS.oneOf()
    nondet dice = 1.to(12).oneOf()
    if (dice == 1) any { goesWrong, changesNothing(c), goesOn(c) }
    else if (dice == 2) changesNothing(c)
    else goesOn(c)
  }

  action replayedInADial =
    if (done == 0) does(Dials, "first")
    else if (done == 1) happens(PhoneDials)
    else if (done == 2) happens(DialResultArrives)
    else replayed

  action replayedInACall =
    if (done == 0) does(Answer, "first")
    else if (done == 1) happens(PhoneDecides)
    else if (done == 2) happens(ResultArrives)
    else if (done == 3) happens(BecomesActive)
    else if (done == 4) does(Connect, "first")
    else if (done == 5) happens(AudioOpens)
    else replayed

  observation reachedByAnswer = did == Answer
  observation reachedByPhoneDecides = did == PhoneDecides
  observation reachedByPhoneRefuses = did == PhoneRefuses
  observation reachedByResultArrives = did == ResultArrives
  observation reachedByResultNeverComes = did == ResultNeverComes
  observation reachedByBecomesActive = did == BecomesActive
  observation reachedByConnect = did == Connect
  observation reachedByTake = did == Take
  observation reachedByTakeWithin = did == TakeWithin
  observation reachedByAudioOpens = did == AudioOpens
  observation reachedByWebsocketCloses = did == WebsocketCloses
  observation reachedByEndOverTheWebsocket = did == EndOverTheWebsocket
  observation reachedByEndByRequest = did == EndByRequest
  observation reachedByDeclineByRequest = did == DeclineByRequest
  observation reachedByRequestEndsTheCall = did == RequestEndsTheCall
  observation reachedByRequestHasNoEffect = did == RequestHasNoEffect
  observation reachedByRequestIsObeyedWithoutEffect = did == RequestIsObeyedWithoutEffect
  observation reachedByRequestGetsNoWord = did == RequestGetsNoWord
  observation reachedByPhoneSaysWhatItTook = did == PhoneSaysWhatItTook
  observation reachedByNobodyCame = did == NobodyCame
  observation reachedByTimePasses = did == TimePasses
  observation reachedByTimeIsUp = did == TimeIsUp
  observation reachedByEndWorks = did == EndWorks
  observation reachedByPhoneTookNothing = did == PhoneTookNothing
  observation reachedByEndHasNoEffect = did == EndHasNoEffect
  observation reachedByEndStands = did == EndStands
  observation reachedByOtherPartyEnds = did == OtherPartyEnds
  observation reachedByOwnerEnds = did == OwnerEnds
  observation reachedByEndIsTold = did == EndIsTold
  observation reachedByOwnerIsLost = did == OwnerIsLost
  observation reachedByOwnerIsBack = did == OwnerIsBack
  observation reachedByServiceDies = did == ServiceDies
  observation reachedByServiceStarts = did == ServiceStarts
  observation reachedByDeny = did == Deny
  observation reachedByAnswerIsRefused = did == AnswerIsRefused
  observation reachedByConnectIsRefused = did == ConnectIsRefused
  observation reachedByTakeIsRefused = did == TakeIsRefused
  observation reachedByEndRequestIsRefused = did == EndRequestIsRefused
  observation reachedByDeclineIsRefused = did == DeclineIsRefused
  observation reachedByEndOverTheWebsocketIsIgnored = did == EndOverTheWebsocketIsIgnored
  observation reachedByDials = did == Dials
  observation reachedByPhoneDials = did == PhoneDials
  observation reachedByPhoneRefusesTheDial = did == PhoneRefusesTheDial
  observation reachedByDialResultArrives = did == DialResultArrives
  observation reachedByDialResultNeverComes = did == DialResultNeverComes
  observation reachedByPickedUp = did == PickedUp
  observation reachedByAnotherIdComesFirst = did == AnotherIdComesFirst
  observation reachedByAnotherIdReplacesTheCall = did == AnotherIdReplacesTheCall
  observation reachedByDialIsRefused = did == DialIsRefused
  observation reachedByDialIsRepeated = did == DialIsRepeated
}
