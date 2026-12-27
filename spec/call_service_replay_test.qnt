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
      .then(happens(EndHasNoEffect))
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
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(NobodyCame))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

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

  run connectedCallThatThePhoneDidNotTakeIsNobodysTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneRefuses))
      .then(happens(ResultNeverComes))
      .then(happens(PhoneSaysWhatItTook))
      .then(happens(BecomesActive))
      .then(does(Connect, "first"))
      .then(happens(PhoneTookNothing))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run waitForAWebsocketBeginsWithTheWordOnTheAnswerTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(BecomesActive))
      .then(happens(ResultNeverComes))
      .then(happens(NobodyCame))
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

  run refusedDeclineIsNotWhatEndsALaterCallTest =
    began
      .then(does(DeclineByRequest, "first"))
      .then(happens(RequestHasNoEffect))
      .then(happens(BecomesActive))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run declineKeepsTheCallFromAnAnswerUntilThePhoneRefusesItTest =
    began
      .then(does(DeclineByRequest, "first"))
      .then(does(AnswerIsRefused, "second"))
      .then(happens(RequestHasNoEffect))
      .then(does(Answer, "second"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))

  run declineThatThePhoneHasOutlivesTheOwnerConnectionTest =
    began
      .then(does(DeclineByRequest, "first"))
      .then(happens(RequestIsObeyedWithoutEffect))
      .then(does(AnswerIsRefused, "second"))
      .then(happens(OwnerIsLost))
      .then(happens(OwnerIsBack))
      .then(does(AnswerIsRefused, "third"))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run endThatThePhoneHasOutlivesItsHoldTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneRefuses))
      .then(happens(ResultNeverComes))
      .then(does(EndByRequest, "first"))
      .then(happens(RequestIsObeyedWithoutEffect))
      .then(happens(PhoneSaysWhatItTook))
      .then(happens(PhoneTookNothing))
      .then(does(AnswerIsRefused, "second"))
      .then(happens(EndHasNoEffect))
      .then(does(AnswerIsRefused, "second"))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run endOfTheServiceThatThePhoneHasOutlivesItsHoldTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneRefuses))
      .then(happens(ResultNeverComes))
      .then(happens(NobodyCame))
      .then(happens(EndStands))
      .then(happens(PhoneSaysWhatItTook))
      .then(happens(PhoneTookNothing))
      .then(does(AnswerIsRefused, "second"))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run anotherProgramOfTheHolderTakesTheCallWithoutTheRightTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))
      .then(does(TakeWithin, "first"))
      .then(happens(WebsocketCloses))
      .then(happens(AudioOpens))
      .then(does(TakeWithin, "first"))
      .then(does(EndRequestIsRefused, "second"))
      .then(happens(WebsocketCloses))
      .then(happens(AudioOpens))
      .then(does(EndByRequest, "first"))
      .then(happens(RequestEndsTheCall))
      .then(happens(EndIsTold))

  run callThatEndsBeforeTheWordOnItsAnswerKeepsItsHolderTest =
    began
      .then(does(Answer, "second"))
      .then(happens(OtherPartyEnds))
      .then(happens(EndIsTold))

  run websocketThatOpensLateShowsTheCallOfItsHandshakeTest =
    began
      .then(does(Answer, "first"))
      .then(does(Connect, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(happens(AudioOpens))

  run callThatEndsWhileItIsHiddenIsToldToNobodyTest =
    began
      .then(happens(Deny))
      .then(happens(OtherPartyEnds))
      .then(happens(EndIsTold))

  run callThatIsOverIsWithdrawnWhenItsNumberIsDeniedTest =
    began
      .then(happens(OtherPartyEnds))
      .then(happens(EndIsTold))
      .then(happens(Deny))

  run timeOfACallRunsFromWhereItConnectedTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(BecomesActive))
      .then(happens(ResultNeverComes))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))

  run answerThatWaitsHearsThatTheOwnerIsLostTest =
    began
      .then(does(Answer, "first"))
      .then(happens(OwnerIsLost))
      .then(happens(OwnerIsBack))

  run callThatIsDeniedGoesOnForItsHolderTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(happens(Deny))
      .then(happens(OtherPartyEnds))
      .then(happens(EndIsTold))

  run takeAfterAWhileKeepsTheWaitTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(EndRequestIsRefused, "second"))
      .then(does(EndRequestIsRefused, "third"))
      .then(does(AnswerIsRefused, "second"))
      .then(does(AnswerIsRefused, "third"))
      .then(does(Take, "second"))
      .then(happens(NobodyCame))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run websocketThatWaitsForTheAudioOfALostHoldIsRefusedTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(Connect, "first"))
      .then(does(Take, "second"))
      .then(happens(WebsocketCloses))
      .then(happens(AudioOpens))

  run websocketThatIsRefusedLeavesTheNextOneItsPlaceTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(Connect, "first"))
      .then(happens(WebsocketCloses))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))

  run audioThatBreaksOffClosesTheWebsocketTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))
      .then(happens(OtherPartyEnds))
      .then(happens(WebsocketCloses))
      .then(happens(EndIsTold))

  run endThatThePhoneObeysWithoutEffectStandsUntilTheCallIsOverTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))
      .then(does(EndByRequest, "first"))
      .then(does(TakeIsRefused, "second"))
      .then(happens(RequestIsObeyedWithoutEffect))
      .then(does(TakeIsRefused, "second"))
      .then(happens(EndHasNoEffect))
      .then(does(TakeIsRefused, "third"))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

  run endWithoutAWordStandsUntilTheCallIsOverTest =
    began
      .then(does(Answer, "first"))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(BecomesActive))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))
      .then(does(EndByRequest, "first"))
      .then(happens(RequestGetsNoWord))
      .then(does(TakeIsRefused, "third"))
      .then(happens(TimePasses))
      .then(does(TakeIsRefused, "second"))
      .then(happens(EndWorks))
      .then(happens(EndIsTold))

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

  run dialedCallThatIsReplacedByAnotherIdIsOverTest =
    beganFree
      .then(does(Dials, "first"))
      .then(happens(PhoneDials))
      .then(happens(DialResultArrives))
      .then(happens(PickedUp))
      .then(does(Connect, "first"))
      .then(happens(AudioOpens))
      .then(happens(AnotherIdReplacesTheCall))
      .then(happens(WebsocketCloses))
      .then(does(DialIsRepeated, "first"))

  run dialedCallThatShowsUnderAnotherIdBesideTheFirstIsOverTest =
    beganFree
      .then(does(Dials, "first"))
      .then(happens(PhoneDials))
      .then(happens(DialResultArrives))
      .then(happens(AnotherIdComesFirst))
      .then(does(DialIsRepeated, "first"))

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
