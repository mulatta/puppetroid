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
    | AudioOpens
    | WebsocketCloses
    | EndOverTheWebsocket
    | EndByRequest
    | DeclineByRequest
    | RequestEndsTheCall
    | RequestHasNoEffect
    | PhoneSaysWhatItTook
    | NobodyCame
    | TimePasses
    | TimeIsUp
    | EndWorks
    | PhoneTookNothing
    | EndHasNoEffect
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
    | DialIsRefused
    | DialIsRepeated

  var did: Did
  var by: Client
  var done: int

  action began = all {
    init,
    did' = Began,
    by' = NOBODY,
    done' = 0,
  }

  action beganFree = all {
    free,
    did' = Began,
    by' = NOBODY,
    done' = 0,
  }

  action beganEither = any { began, beganFree }

  action does(d: Did, c: Client): bool = all {
    if (d == Answer) answer(c)
    else if (d == PhoneDecides) phoneDecides
    else if (d == PhoneRefuses) phoneRefuses
    else if (d == ResultArrives) resultArrives
    else if (d == ResultNeverComes) resultNeverComes
    else if (d == BecomesActive) becomesActive
    else if (d == Connect) connect(c)
    else if (d == Take) take(c)
    else if (d == AudioOpens) audioOpens
    else if (d == WebsocketCloses) websocketCloses
    else if (d == EndOverTheWebsocket) endOverTheWebsocket
    else if (d == EndByRequest) endByRequest(c)
    else if (d == DeclineByRequest) declineByRequest(c)
    else if (d == RequestEndsTheCall) requestEndsTheCall
    else if (d == RequestHasNoEffect) requestHasNoEffect
    else if (d == PhoneSaysWhatItTook) phoneSaysWhatItTook
    else if (d == NobodyCame) nobodyCame
    else if (d == TimePasses) timePasses
    else if (d == TimeIsUp) timeIsUp
    else if (d == EndWorks) endWorks
    else if (d == PhoneTookNothing) phoneTookNothing
    else if (d == EndHasNoEffect) endHasNoEffect
    else if (d == OtherPartyEnds) otherPartyEnds
    else if (d == OwnerEnds) ownerEnds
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
    else if (d == EndOverTheWebsocketIsIgnored) endOverTheWebsocketIsIgnored
    else if (d == Dials) dial(c)
    else if (d == PhoneDials) phoneDials
    else if (d == PhoneRefusesTheDial) phoneRefusesTheDial
    else if (d == DialResultArrives) dialResultArrives
    else if (d == DialResultNeverComes) dialResultNeverComes
    else if (d == PickedUp) pickedUp
    else if (d == DialIsRefused) dialIsRefused(c)
    else all { d == DialIsRepeated, dialIsRepeated(c) },
    did' = d,
    by' = c,
    done' = done + 1,
  }

  action happens(d: Did): bool = does(d, NOBODY)

  action replayed = {
    nondet c = CLIENTS.oneOf()
    any {
      does(Answer, c),
      happens(PhoneDecides),
      happens(PhoneRefuses),
      happens(ResultArrives),
      happens(ResultNeverComes),
      happens(BecomesActive),
      does(Connect, c),
      does(Take, c),
      happens(AudioOpens),
      happens(WebsocketCloses),
      happens(EndOverTheWebsocket),
      does(EndByRequest, c),
      does(DeclineByRequest, c),
      happens(RequestEndsTheCall),
      happens(RequestHasNoEffect),
      happens(PhoneSaysWhatItTook),
      happens(NobodyCame),
      happens(TimePasses),
      happens(TimeIsUp),
      happens(EndWorks),
      happens(PhoneTookNothing),
      happens(EndHasNoEffect),
      happens(OtherPartyEnds),
      happens(OwnerEnds),
      happens(EndIsTold),
      happens(OwnerIsLost),
      happens(OwnerIsBack),
      happens(ServiceDies),
      happens(ServiceStarts),
      happens(Deny),
      does(AnswerIsRefused, c),
      does(ConnectIsRefused, c),
      does(TakeIsRefused, c),
      does(EndRequestIsRefused, c),
      does(DeclineIsRefused, c),
      happens(EndOverTheWebsocketIsIgnored),
      does(Dials, c),
      happens(PhoneDials),
      happens(PhoneRefusesTheDial),
      happens(DialResultArrives),
      happens(DialResultNeverComes),
      happens(PickedUp),
      does(DialIsRefused, c),
      does(DialIsRepeated, c),
    }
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
  observation reachedByAudioOpens = did == AudioOpens
  observation reachedByWebsocketCloses = did == WebsocketCloses
  observation reachedByEndOverTheWebsocket = did == EndOverTheWebsocket
  observation reachedByEndByRequest = did == EndByRequest
  observation reachedByDeclineByRequest = did == DeclineByRequest
  observation reachedByRequestEndsTheCall = did == RequestEndsTheCall
  observation reachedByRequestHasNoEffect = did == RequestHasNoEffect
  observation reachedByPhoneSaysWhatItTook = did == PhoneSaysWhatItTook
  observation reachedByNobodyCame = did == NobodyCame
  observation reachedByTimePasses = did == TimePasses
  observation reachedByTimeIsUp = did == TimeIsUp
  observation reachedByEndWorks = did == EndWorks
  observation reachedByPhoneTookNothing = did == PhoneTookNothing
  observation reachedByEndHasNoEffect = did == EndHasNoEffect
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
  observation reachedByDialIsRefused = did == DialIsRefused
  observation reachedByDialIsRepeated = did == DialIsRepeated
}
