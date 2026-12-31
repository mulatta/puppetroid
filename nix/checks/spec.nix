{
  lib,
  linkFarm,
  runCommand,
  quint,
}:
let
  models = {
    write_turn = {
      imports = [ "owner" ];
      script = ''
        tests write_turn_test.qnt
        quint run write_turn.qnt --main write_turn_2x2 --max-samples 2000 --max-steps 40 \
          --invariants oneWriter writersHoldTurn noLeaseBeforeReturnRun seenOnItsVersion warmOnlyWhenIdle holdKeepsOthersOut refusedOnlyWhileUsed neverGrantedWhileUsed nobodyAsksBesideAUser
        reached write_turn.qnt write_turn_2x2
        quint verify write_turn.qnt --main write_turn_2x2 --backend tlc \
          --invariants oneWriter writersHoldTurn noLeaseBeforeReturnRun seenOnItsVersion warmOnlyWhenIdle holdKeepsOthersOut refusedOnlyWhileUsed neverGrantedWhileUsed nobodyAsksBesideAUser
        for t in returnsToIdle everyHoldEnds; do
          quint verify write_turn.qnt --main write_turn_1x2 --backend tlc --temporal $t
        done
      '';
    };
    wait_queue.script = ''
      tests wait_queue_test.qnt
      reached wait_queue.qnt wait_queue_as_coded
      quint verify wait_queue.qnt --main wait_queue_as_coded --backend tlc \
        --invariants inOrder whoWaitedGoesBeforeTheAgent --temporal everyWaiterGetsTheTurn
    '';
    shown_screen.script = ''
      tests shown_screen_test.qnt
      reached shown_screen.qnt shown_screen_as_coded
      quint verify shown_screen.qnt --main shown_screen_as_coded --backend tlc \
        --invariants writesOnAGottenScreen
    '';
    screen_apps.script = ''
      tests screen_apps_test.qnt
      reached screen_apps.qnt screen_apps_as_coded
      quint verify screen_apps.qnt --main screen_apps_as_coded --backend tlc \
        --invariants touchesOnlyWhatItAskedFor showsOnlyWhatItAskedFor
    '';
    outbox.script = ''
      tests outbox_test.qnt
      quint run outbox.qnt --main outbox_code --max-samples 20000 --max-steps 60 \
        --invariants oncePerClientKey itemHoldsItsRequest restFailsAfterAFailure lostChatNamesTheFirstPieceThatWaits noPieceWithoutTheOneBefore noPieceExpiresBeforeItsTurn handedAtMostOnce outcomeMatchesPhone toldTruth streamIsCurrent failedHasReason noSessionEndedFailure noQueuedItemThatCannotGo orderWithinChat windowIsKept replyStaysInItsSession noReplyRefusedForAKeyTheCompanionHolds heldKeyIsATarget
      for m in outbox_tlc:anyStep outbox_two_clients:sendAmongLosses; do
        quint verify outbox.qnt --main ''${m%:*} --step ''${m#*:} --backend tlc \
          --invariants oncePerClientKey itemHoldsItsRequest restFailsAfterAFailure lostChatNamesTheFirstPieceThatWaits noPieceWithoutTheOneBefore noPieceExpiresBeforeItsTurn handedAtMostOnce outcomeMatchesPhone toldTruth failedHasReason noSessionEndedFailure noQueuedItemThatCannotGo orderWithinChat windowIsKept replyStaysInItsSession noReplyRefusedForAKeyTheCompanionHolds heldKeyIsATarget
      done
      quint verify outbox.qnt --main outbox_settles --step anyStep --backend tlc --temporal itemsSettle
    '';
    outbox_file.script = ''
      tests outbox_file_test.qnt
      for m in designed new_files two_chats; do
        quint verify outbox_file.qnt --main outbox_file_$m --backend tlc \
          --invariants arrivesAtMostOnce aKeyArrivesAtMostOnce stateIsTrue inUseIsFinal toldInUseIsNeverShared unknownOnlyFromTheShareOn waitingFileIsOnDisk orderWithinChat phoneHoldsOnlyTheUpload
      done
      for t in rowsSettle bodiesGo; do
        quint verify outbox_file.qnt --main outbox_file_settles --backend tlc --temporal $t
      done
    '';
    outbox_lanes.script = ''
      tests outbox_lanes_test.qnt
      for m in one_send two_sends; do
        quint verify outbox_lanes.qnt --main outbox_lanes_$m --backend tlc \
          --invariants limitIsKept orderWithinChat onlyAWaitingFileHoldsASlot
        for t in filesGetTheirClaim textsGetTheirClaim; do
          quint verify outbox_lanes.qnt --main outbox_lanes_$m --backend tlc --temporal $t
        done
      done
    '';
    stream.script = ''
      tests stream_test.qnt
      quint verify stream.qnt --main stream_code --backend tlc --invariants nothingSkipped --temporal everythingTold
    '';
    call.script = ''
      tests call_test.qnt
      reached call.qnt call_as_coded
      invariants=(onlyTheHolderHears onlyTheClaimantSpeaks everyCallCanBeEnded noNameForAStranger unknownStaysUnknown aHeldEndDeclinesNothing aSecondCallIsPrivate aHeldCallOutlivesASecondOne anAnswerHasItsHolder aReservationLeavesTheCallRinging oneEndAtATime noConnectionWithoutAudio oneDialForOneRequest aDialHasTheLink noDialIsSentBesideACall activeIsNotSaidEarly theAdapterKnowsEachOutgoingCall)
      quint verify call.qnt --main call_as_coded --backend tlc --invariants "''${invariants[@]}"
      quint verify call.qnt --main call_with_one_break --backend tlc --invariants "''${invariants[@]}" \
        --temporal noCallThatNothingEnds,noCallWithoutALink,noCallIsLeftOnHold,noConnectionWithoutThePhone,noRingWithoutAnEnd
    '';
    call_service.script = ''
      tests call_service_test.qnt
      reached call_service.qnt call_service_as_coded 200000 either
      quint verify call_service.qnt --main call_service_as_coded --init either --backend tlc \
        --invariants oneHolder onlyTheHolderHears noAudioWithoutTheOwner noTailWithoutTheOwner onlyWhoAnsweredEnds anEndDeclinesNothing noEndOvertakesItsAnswer onlyWhoMayTakesAHeldCall onlyAudioStopsTheWait aHeldCallIsServed oneSendForOneDial onlyWhoMayDials aFailedDialPlacedNoCall aDialedCallIsItsDialersFromTheStart onlyAnAnsweredCallWaits \
        --temporal aConnectedCallGetsAudioOrEnds,everyConnectedCallEnds,noCallIsKeptByAnEnd
    '';
    call_service_replay = {
      imports = [ "call_service" ];
      script = ''
        tests call_service_replay_test.qnt --max-samples 1
        quint run call_service_replay.qnt --main call_service_replayed --init beganEither --step replayed \
          --max-samples 2000 --max-steps 40 --seed 1 --verbosity 1 | tee reached
        if grep -q 'no trace reached' reached; then
          exit 1
        fi
      '';
    };
    call_order.script = ''
      tests call_order_test.qnt
      reached call_order.qnt call_order_as_written
      quint verify call_order.qnt --main call_order_as_written --backend tlc \
        --invariants theNewestIsKept theNewestEndIsKept aLaterPairIsALaterChange
    '';
    call_identity.script = ''
      tests call_identity_test.qnt
      reached call_identity.qnt call_identity_as_written
      quint verify call_identity.qnt --main call_identity_as_written --backend tlc \
        --invariants anOldHoldEndsNothingAndCarriesNoAudio anEndDeclinesNothing aKeyMakesOneHold aRequestActsInItsRunAlone aGivenUpKeyHoldsNothing anEndThatWorkedSaysSoAgain aProgramUsesItsOwnHold aDialIsItsProgramsAlone
    '';
    call_handover.script = ''
      tests call_handover_test.qnt
      reached call_handover.qnt call_handover_as_written
      quint verify call_handover.qnt --main call_handover_as_written --backend tlc \
        --invariants aHoldIsReadFromTheNewestFact aProgramUsesItsOwnHold noAudioPassesAnEarlierHold anEndEndsNoCallOfAnotherHold whatSaysHeldShowsItsHold
    '';
    audio_link.script = ''
      tests audio_link_test.qnt
      reached audio_link.qnt audio_link_designed
      quint verify audio_link.qnt --main audio_link_designed --backend tlc \
        --invariants theLinkComesUpOnlyWhenWanted noAnswerWithoutTheLink noDialWithoutTheLink noDialThatTheDeviceDoesNotDeclare aHeldCallOutlivesAnotherCall noPairingStartsInACall noAnswerIsRefusedInHaste
      for t in anAppsCallLeavesTheHost anAnsweredCallHasAudioOrEnds theHostIsReadyAgain theLinkIsUpUnlessAnAppCalls aFaultIsFound; do
        quint verify audio_link.qnt --main audio_link_designed --backend tlc --temporal $t
      done
    '';
    pairing.script = ''
      tests pairing_test.qnt
      reached pairing.qnt pairing_designed
      quint verify pairing.qnt --main pairing_designed --backend tlc --invariants noStrangerGetsTheLink
      for t in theWindowCloses noStrangerStaysBonded aMissingBondIsMade; do
        quint verify pairing.qnt --main pairing_designed --backend tlc --temporal $t
      done
    '';
  };
in
linkFarm "spec" (
  lib.mapAttrs (
    name:
    {
      imports ? [ ],
      script,
    }:
    let
      src = lib.fileset.toSource {
        root = ../../spec;
        fileset = lib.fileset.unions (
          map (file: ../../spec + "/${file}.qnt") (
            [
              name
              "${name}_test"
            ]
            ++ imports
          )
        );
      };
    in
    runCommand "spec-${name}" { nativeBuildInputs = [ quint ]; } ''
      cp ${src}/* .
      export HOME=$TMPDIR
      port=$((10000 + RANDOM % 20000))
      quint() {
        if [ "$1" = verify ]; then
          set -- "$@" --server-endpoint "localhost:$port"
        fi
        command quint "$@"
      }
      tests() {
        local names name
        names=$(grep -oE '^module \w+' "$1" | cut -d' ' -f2)
        for name in $names; do
          quint test "$1" --main "$name" "''${@:2}"
        done
      }
      reached() {
        local spec=$1 main=$2 samples=''${3:-20000} init=''${4:-init} names name
        names=$(grep -oE 'val reached\w+' "$spec" | cut -d' ' -f2)
        for name in $names; do
          quint run "$spec" --main "$main" --init "$init" --max-samples "$samples" --max-steps 40 \
            --seed 1 --verbosity 1 --observation "$name"
        done
      }
      ${script}
      touch $out
    ''
  ) models
)
