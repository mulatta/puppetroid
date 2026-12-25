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
      .then(happens(BecomesActive))
      .then(happens(PhoneDecides))
      .then(happens(ResultArrives))
      .then(happens(EndOverTheWebsocketIsIgnored))
      .then(happens(WebsocketCloses))

  run serviceLetsGoOfTheCallOfAPersonTest =
    began
      .then(does(Answer, "first"))
      .then(happens(BecomesActive))
      .then(happens(PhoneDecides))
      .then(happens(ResultNeverComes))
      .then(happens(PhoneSaysWhoAnswered))
      .then(happens(NobodyCame))
      .then(happens(OwnerRefusesTheEnd))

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
      .then(does(EndByRequest, "first"))
      .then(happens(RequestHasNoEffect))
      .then(does(EndByRequest, "first"))
      .then(happens(Deny))
      .then(does(EndRequestIsRefused, "second"))
      .then(happens(RequestEndsTheCall))

  run declineEndsACallThatRingsTest =
    began
      .then(does(EndByRequest, "second"))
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
      .then(happens(PhoneSaysWhoAnswered))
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
      .then(happens(PhoneSaysWhoAnswered))
      .then(does(AnswerIsRefused, "second"))
      .then(happens(BecomesActive))
      .then(happens(OwnerEnds))

  run refusedEndOfAPersonsCallKeepsTheHoldForTheWaitTest =
    began
      .then(does(Answer, "first"))
      .then(happens(BecomesActive))
      .then(happens(PhoneDecides))
      .then(happens(ResultNeverComes))
      .then(happens(PhoneSaysWhoAnswered))
      .then(does(EndByRequest, "first"))
      .then(happens(RequestHasNoEffect))
      .then(happens(NobodyCame))
      .then(happens(OwnerRefusesTheEnd))
}
