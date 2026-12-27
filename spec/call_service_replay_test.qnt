module replayed {
  import call_service_replayed.* from "./call_service_replay"

  run clientWithoutTheRightTakesNothingAndATakerHearsTest =
    began
      .then(does(Answer, "second"))
      .then(does(AnswerIsRefused, "third"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(Connect, "second"))
      .then(happens(AudioOpens))
      .then(does(TakeIsRefused, "first"))
      .then(does(ConnectIsRefused, "first"))
      .then(does(EndRequestIsRefused, "first"))
      .then(does(AnswerIsRefused, "first"))
      .then(does(Take, "third"))
      .then(happens(WebsocketCloses))
      .then(happens(AudioOpens))
      .then(happens(EndOverTheWebsocket))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run takeWithoutAudioKeepsTheWaitAndAnEndingCallIsNotTakenTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(Take, "second"))
      .then(happens(NobodyCame))
      .then(does(TakeIsRefused, "third"))
      .then(happens(EndHasNoEffect))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run laterTakeAddsNoTimeTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))
      .then(happens(TimePasses))
      .then(does(Take, "second"))
      .then(happens(WebsocketCloses))
      .then(happens(AudioOpens))
      .then(happens(TimePasses))
      .then(does(Take, "third"))
      .then(happens(WebsocketCloses))
      .then(happens(AudioOpens))
      .then(happens(TimeIsUp))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run clientWhoWasRefusedEndsNothingTest =
    began
      .then(does(Answer, "first"))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))
      .then(happens(PhoneRefuses))
      .then(happens(ResultArrives))
      .then(happens(EndOverTheWebsocketIsIgnored))
      .then(happens(WebsocketCloses))

  run answerThatThePhoneDidNotTakeGivesTheCallBackTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneRefuses))
      .then(happens(ResultNeverComes))
      .then(happens(PhoneSaysWhatItTook))
      .then(happens(NobodyCame))
      .then(happens(PhoneTookNothing))
      .then(does(Answer, "second"))

  run callThatConnectsAndThatNobodyHoldsIsEndedTest =
    began
      .then(happens(BecomesActive))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run refusedAnswerLeavesAConnectedCallToTheServiceTest =
    began
      .then(does(Answer, "first"))
      .then(happens(BecomesActive))
      .then(happens(PhoneRefuses))
      .then(happens(ResultArrives))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run callOutlivesTheOwnerConnectionTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))
      .then(happens(OwnerIsLost))
      .then(happens(WebsocketCloses))
      .then(happens(OwnerIsBack))
      .then(happens(EndWorks))

  run ownerEndsTheCallOfAServiceThatDiedTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))
      .then(happens(ServiceDies))
      .then(happens(OwnerEnds))
      .then(happens(ServiceStarts))
      .then(happens(OwnerIsBack))

  run declineIsSentAgainAndEndsACallThatWasDeniedTest =
    began
      .then(does(DeclineByRequest, "first"))
      .then(happens(RequestHasNoEffect))
      .then(does(DeclineByRequest, "first"))
      .then(happens(Deny))
      .then(does(DeclineIsRefused, "second"))
      .then(happens(RequestEndsTheCall))

  run endDeclinesNothingAndADeclineEndsACallThatRingsTest =
    began
      .then(does(EndRequestIsRefused, "second"))
      .then(does(DeclineByRequest, "second"))
      .then(happens(RequestEndsTheCall))
      .then(happens(EndIsTold))

  run endWithoutEffectLeavesTheCallToATakeTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(EndByRequest, "first"))
      .then(happens(RequestHasNoEffect))
      .then(does(Take, "second"))
      .then(happens(OtherPartyEnds))
      .then(happens(EndIsTold))

  run secondWebsocketTakesThePlaceTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))
      .then(does(Connect, "first"))
      .then(happens(WebsocketCloses))
      .then(happens(AudioOpens))

  run answerOfAServiceThatDiedHoldsTheCallUntilThePhoneSaysTest =
    began
      .then(does(Answer, "first"))
      .then(happens(ServiceDies))
      .then(happens(ServiceStarts))
      .then(happens(OwnerIsBack))
      .then(does(AnswerIsRefused, "second"))
      .then(happens(PhoneSaysWhatItTook))
      .then(does(Answer, "second"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))

  run callThatADeadServiceAnsweredIsNotAnsweredAgainTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ServiceDies))
      .then(happens(ServiceStarts))
      .then(happens(OwnerIsBack))
      .then(does(AnswerIsRefused, "second"))
      .then(happens(PhoneSaysWhatItTook))
      .then(does(AnswerIsRefused, "second"))
      .then(happens(BecomesActive))
      .then(happens(OwnerEnds))

  run endOfAnAnswerThatThePhoneDidNotTakeGivesTheCallBackTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneRefuses))
      .then(happens(ResultNeverComes))
      .then(happens(PhoneSaysWhatItTook))
      .then(does(EndByRequest, "first"))
      .then(happens(PhoneTookNothing))

  run dialedCallIsItsDialersAndIsTakenOnceItIsPickedUpTest =
    beganFree
      .then(does(DialIsRefused, "second"))
      .then(does(Dials, "first"))
      .then(does(DialIsRefused, "third"))
      .then(happens(PhoneDials))
      .then(happens(DialResultArrives))
      .then(does(TakeIsRefused, "second"))
      .then(does(EndRequestIsRefused, "third"))
      .then(does(DialIsRefused, "third"))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))
      .then(happens(PickedUp))
      .then(does(DialIsRepeated, "first"))
      .then(does(Take, "third"))
      .then(happens(WebsocketCloses))
      .then(happens(AudioOpens))
      .then(happens(EndOverTheWebsocket))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run sentDialIsUnknownAfterARestartAndItsCallIsEndedTest =
    beganFree
      .then(does(Dials, "first"))
      .then(happens(PhoneDials))
      .then(happens(ServiceDies))
      .then(happens(ServiceStarts))
      .then(does(DialIsRepeated, "first"))
      .then(happens(OwnerIsBack))
      .then(does(DialIsRepeated, "first"))
      .then(happens(EndWorks))

  run lateCallOfAnUnknownDialIsEndedTest =
    beganFree
      .then(does(Dials, "first"))
      .then(happens(DialResultNeverComes))
      .then(does(DialIsRepeated, "first"))
      .then(happens(PhoneDials))
      .then(happens(PickedUp))
      .then(happens(EndHasNoEffect))
      .then(happens(EndWorks))

  run refusedDialFailedTest =
    beganFree
      .then(does(Dials, "first"))
      .then(happens(PhoneRefusesTheDial))
      .then(happens(DialResultArrives))
      .then(does(DialIsRepeated, "first"))

  run dialerCancelsACallThatNobodyPickedUpTest =
    beganFree
      .then(does(Dials, "third"))
      .then(happens(PhoneDials))
      .then(happens(DialResultArrives))
      .then(does(EndByRequest, "third"))
      .then(happens(RequestEndsTheCall))
      .then(happens(EndIsTold))

  run callThatEndsBeforeTheResultIsPlacedAndOverTest =
    beganFree
      .then(does(Dials, "first"))
      .then(happens(PhoneDials))
      .then(happens(OtherPartyEnds))
      .then(happens(DialResultArrives))
      .then(happens(EndIsTold))

  run pickedUpCallWithoutAWebsocketIsEndedTest =
    beganFree
      .then(does(Dials, "first"))
      .then(happens(PhoneDials))
      .then(happens(DialResultArrives))
      .then(happens(PickedUp))
      .then(happens(NobodyCame))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run pickedUpCallBesideAWebsocketWithoutAudioIsEndedTest =
    beganFree
      .then(does(Dials, "first"))
      .then(happens(PhoneDials))
      .then(happens(DialResultArrives))
      .then(does(Connect, "first"))
      .then(happens(PickedUp))
      .then(happens(NobodyCame))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run answeredCallBesideAWebsocketWithoutAudioIsEndedTest =
    began
      .then(does(Answer, "first"))
      .then(does(Connect, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(NobodyCame))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run dialedCallOutlivesTheOwnerConnectionAndIsEndedTest =
    beganFree
      .then(does(Dials, "first"))
      .then(happens(PhoneDials))
      .then(happens(DialResultArrives))
      .then(happens(PickedUp))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))
      .then(happens(OwnerIsLost))
      .then(happens(WebsocketCloses))
      .then(happens(OwnerIsBack))
      .then(happens(EndWorks))

  run ownerLostWithADialOnItsWayTest =
    beganFree
      .then(does(Dials, "first"))
      .then(happens(PhoneDials))
      .then(happens(OwnerIsLost))
      .then(does(DialIsRepeated, "first"))
      .then(happens(OwnerIsBack))
      .then(happens(EndWorks))

  run declineOfAnyClientEndsTheCallThatTheOwnerCountsForADeadServiceTest =
    began
      .then(does(Answer, "first"))
      .then(happens(ServiceDies))
      .then(happens(ServiceStarts))
      .then(happens(OwnerIsBack))
      .then(does(DeclineByRequest, "second"))
      .then(happens(RequestEndsTheCall))

  run declineOfAnyClientEndsTheCallThatThePhoneTookForADeadServiceTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ServiceDies))
      .then(happens(ServiceStarts))
      .then(happens(OwnerIsBack))
      .then(does(DeclineByRequest, "second"))
      .then(happens(BecomesActive))
      .then(happens(RequestEndsTheCall))

  run declineOfAnyClientDeclinesOnceThePhoneSaysThatItTookNothingTest =
    began
      .then(does(Answer, "first"))
      .then(happens(ServiceDies))
      .then(happens(ServiceStarts))
      .then(happens(OwnerIsBack))
      .then(happens(PhoneSaysWhatItTook))
      .then(does(DeclineByRequest, "second"))
      .then(happens(RequestEndsTheCall))
}
