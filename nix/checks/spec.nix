{
  runCommand,
  quint,
}:
runCommand "spec" { nativeBuildInputs = [ quint ]; } ''
  cp -r ${../../spec} spec
  chmod -R u+w spec
  cd spec
  export HOME=$TMPDIR
  port=$((10000 + RANDOM % 20000))
  quint() {
    if [ "$1" = verify ]; then
      set -- "$@" --server-endpoint "localhost:$port"
    fi
    command quint "$@"
  }
  for m in no_wait no_persist no_confirm no_popup_stop no_unplug_count late_version chosen as_today; do
    quint test write_turn_test.qnt --main $m
  done
  quint run write_turn.qnt --main write_turn_2x2 --max-samples 2000 --max-steps 40 \
    --invariants oneWriter writersHoldTurn noLeaseBeforeReturnRun seenOnItsVersion warmOnlyWhenIdle
  reached() {
    local spec=$1 main=$2 samples=''${3:-20000} init=''${4:-init} names name
    names=$(grep -oE 'val reached\w+' "$spec" | cut -d' ' -f2)
    for name in $names; do
      quint run "$spec" --main "$main" --init "$init" --max-samples "$samples" --max-steps 40 \
        --seed 1 --verbosity 1 --observation "$name"
    done
  }
  reached write_turn.qnt write_turn_2x2
  quint verify write_turn.qnt --main write_turn_2x2 --backend tlc \
    --invariants oneWriter writersHoldTurn noLeaseBeforeReturnRun seenOnItsVersion warmOnlyWhenIdle
  quint verify write_turn.qnt --main write_turn_1x2 --backend tlc --temporal returnsToIdle
  for m in any_order first_come; do
    quint test wait_queue_test.qnt --main $m
  done
  reached wait_queue.qnt wait_queue_as_coded
  quint verify wait_queue.qnt --main wait_queue_as_coded --backend tlc \
    --invariants inOrder --temporal everyWaiterGetsTheTurn
  for m in one_read_per_client counted_names as_named; do
    quint test shown_screen_test.qnt --main $m
  done
  reached shown_screen.qnt shown_screen_as_coded
  quint verify shown_screen.qnt --main shown_screen_as_coded --backend tlc \
    --invariants writesOnAGottenScreen
  for m in as_coded check_before_insert clock_before_claim clock_before_claim_expiry_stored expiry_told_unstored keys_unstated keys_unstated_refused rest_goes_on lifetime_from_the_request; do
    quint test outbox_test.qnt --main $m
  done
  quint run outbox.qnt --main outbox_code --max-samples 20000 --max-steps 60 \
    --invariants oncePerClientKey itemHoldsItsRequest restFailsAfterAFailure lostChatNamesTheFirstPieceThatWaits noPieceWithoutTheOneBefore noPieceExpiresBeforeItsTurn handedAtMostOnce outcomeMatchesPhone toldTruth streamIsCurrent failedHasReason noSessionEndedFailure noQueuedItemThatCannotGo orderWithinChat windowIsKept replyStaysInItsSession noReplyRefusedForAKeyTheCompanionHolds heldKeyIsATarget
  for m in outbox_tlc:anyStep outbox_two_clients:sendAmongLosses; do
    quint verify outbox.qnt --main ''${m%:*} --step ''${m#*:} --backend tlc \
      --invariants oncePerClientKey itemHoldsItsRequest restFailsAfterAFailure lostChatNamesTheFirstPieceThatWaits noPieceWithoutTheOneBefore noPieceExpiresBeforeItsTurn handedAtMostOnce outcomeMatchesPhone toldTruth failedHasReason noSessionEndedFailure noQueuedItemThatCannotGo orderWithinChat windowIsKept replyStaysInItsSession noReplyRefusedForAKeyTheCompanionHolds heldKeyIsATarget
  done
  quint verify outbox.qnt --main outbox_settles --step anyStep --backend tlc --temporal itemsSettle
  for m in claim_before_upload claim_in_memory unknown_goes_again row_before_body body_by_content no_second_look designed two_chats; do
    quint test outbox_file_test.qnt --main $m
  done
  for m in designed two_chats; do
    quint verify outbox_file.qnt --main outbox_file_$m --backend tlc \
      --invariants arrivesAtMostOnce aKeyArrivesAtMostOnce stateIsTrue unknownOnlyFromTheShareOn waitingFileIsOnDisk orderWithinChat phoneHoldsOnlyTheUpload
  done
  for t in rowsSettle bodiesGo; do
    quint verify outbox_file.qnt --main outbox_file_settles --backend tlc --temporal $t
  done
  for m in texts_take_each_slot ended_file_keeps_its_slot times_are_lost_at_a_full_limit times_are_lost_with_the_link new_files_go_first designed; do
    quint test outbox_lanes_test.qnt --main $m
  done
  for m in one_send two_sends; do
    quint verify outbox_lanes.qnt --main outbox_lanes_$m --backend tlc \
      --invariants limitIsKept orderWithinChat onlyAWaitingFileHoldsASlot
    for t in filesGetTheirClaim textsGetTheirClaim; do
      quint verify outbox_lanes.qnt --main outbox_lanes_$m --backend tlc --temporal $t
    done
  done
  for m in two_reads one_snapshot; do
    quint test stream_test.qnt --main $m
  done
  quint verify stream.qnt --main stream_code --backend tlc --invariants nothingSkipped --temporal everythingTold
  for m in no_holder_check no_check_on_reload refusal_keeps_the_holder list_cuts_off_an_answer call_that_nobody_holds_stays silence_at_the_start_only one_end_ever grace_skips_an_end two_ends held_end_overtakes_the_answer held_end_overtakes_the_list end_spares_an_unnamed_call any_number_takes_the_name unknown_dial_names_a_call unread_link_counts_as_up call_that_ends_goes_unlisted second_call_is_carried dialing_goes_unsaid second_call_counts_as_silence second_call_in_a_break_is_carried a_hold_counts_as_audio a_drop_ends_a_paused_call lost_link_keeps_the_audio unnamed_call_goes_unsaid owner_dials_again dial_beside_a_call phone_dials_beside_a_call dial_without_the_link dialing_is_said_as_active list_skips_a_dialed_call grace_spares_an_unnamed_call companion_forgets_a_lost_call a_ring_without_end as_coded; do
    quint test call_test.qnt --main $m
  done
  reached call.qnt call_as_coded
  invariants=(onlyTheHolderHears onlyTheClaimantSpeaks everyCallCanBeEnded noNameForAStranger unknownStaysUnknown aHeldEndDeclinesNothing aSecondCallIsPrivate aHeldCallOutlivesASecondOne anAnswerHasItsHolder aReservationLeavesTheCallRinging oneEndAtATime noConnectionWithoutAudio oneDialForOneRequest aDialHasTheLink noDialIsSentBesideACall activeIsNotSaidEarly theAdapterKnowsEachOutgoingCall)
  quint verify call.qnt --main call_as_coded --backend tlc --invariants "''${invariants[@]}"
  quint verify call.qnt --main call_with_one_break --backend tlc --invariants "''${invariants[@]}" \
    --temporal noCallThatNothingEnds,noCallWithoutALink,noCallIsLeftOnHold,noConnectionWithoutThePhone,noRingWithoutAnEnd
  for m in last_answer_wins anyone_ends end_overtakes_the_answer one_end_ever lost_owner_keeps_the_audio lost_owner_keeps_the_tail held_end_declines anyone_takes take_from_nobody ending_call_is_somebodys end_goes_with_its_hold old_websocket_stays take_leaves_the_audio take_starts_the_wait_anew each_take_adds_time refused_end_stays end_is_taken_back anyone_dials same_key_dials_again restart_dials_again silence_is_a_failure dialing_waits websocket_spares_the_wait dialed_call_is_nobodys unheld_call_stays end_declines old_websocket_ends as_coded; do
    quint test call_service_test.qnt --main $m
  done
  reached call_service.qnt call_service_as_coded 200000 either
  quint verify call_service.qnt --main call_service_as_coded --init either --backend tlc \
    --invariants oneHolder onlyTheHolderHears noAudioWithoutTheOwner noTailWithoutTheOwner onlyWhoAnsweredEnds anEndDeclinesNothing noEndOvertakesItsAnswer onlyWhoMayTakesAHeldCall onlyAudioStopsTheWait aHeldCallIsServed oneSendForOneDial onlyWhoMayDials aFailedDialPlacedNoCall aDialedCallIsItsDialersFromTheStart onlyAnAnsweredCallWaits \
    --temporal aConnectedCallGetsAudioOrEnds,everyConnectedCallEnds,noCallIsKeptByAnEnd
  quint test call_service_replay_test.qnt --main replayed --max-samples 1
  quint run call_service_replay.qnt --main call_service_replayed --init beganEither --step replayed \
    --max-samples 2000 --max-steps 40 --seed 1 --verbosity 1 | tee reached
  if grep -q 'no trace reached' reached; then
    exit 1
  fi
  for m in last_told_wins run_is_forgotten silent_change counter_of_a_call absence_without_a_revision list_is_forgotten end_under_a_list not_found_for_every_call earlier_run_stays run_is_used_again as_written three_runs_as_written; do
    quint test call_order_test.qnt --main $m
  done
  reached call_order.qnt call_order_as_written
  quint verify call_order.qnt --main call_order_as_written --backend tlc \
    --invariants theNewestIsKept theNewestEndIsKept aLaterPairIsALaterChange
  for m in token_is_enough end_turns_away websocket_outlives_its_hold key_holds_again hold_values_start_anew run_is_not_named given_up_key_holds used_keys_go_with_the_call hold_before_the_end any_hold_of_the_token dialing_call_is_mine dial_key_for_all as_written; do
    quint test call_identity_test.qnt --main $m
  done
  reached call_identity.qnt call_identity_as_written
  quint verify call_identity.qnt --main call_identity_as_written --backend tlc \
    --invariants anOldHoldEndsNothingAndCarriesNoAudio anEndDeclinesNothing aKeyMakesOneHold aRequestActsInItsRunAlone aGivenUpKeyHoldsNothing anEndThatWorkedSaysSoAgain aProgramUsesItsOwnHold aDialIsItsProgramsAlone
  for m in status_proves_a_hold dial_reply_is_the_call dial_key_is_a_hold audio_outlives_the_hold answer_is_written_late end_is_taken_back end_goes_with_its_hold as_written; do
    quint test call_handover_test.qnt --main $m
  done
  reached call_handover.qnt call_handover_as_written
  quint verify call_handover.qnt --main call_handover_as_written --backend tlc \
    --invariants aHoldIsReadFromTheNewestFact aProgramUsesItsOwnHold noAudioPassesAnEarlierHold anEndEndsNoCallOfAnotherHold whatSaysHeldShowsItsHold
  for m in up_for_a_call_only up_in_an_apps_call radio_stays_on both_sides_open waits_for_good answers_at_once keeps_the_last_wish no_word_of_an_apps_call the_wish_lasts leaves_a_loose_call ends_the_held_call pairs_at_any_time waits_for_a_drop a_hold_counts_as_audio the_mode_explains_a_hold nobody_looks refuses_without_the_host forgets_the_bond dials_at_once dials_after_a_reload designed; do
    quint test audio_link_test.qnt --main $m
  done
  reached audio_link.qnt audio_link_designed
  quint verify audio_link.qnt --main audio_link_designed --backend tlc \
    --invariants theLinkComesUpOnlyWhenWanted noAnswerWithoutTheLink noDialWithoutTheLink noDialThatTheDeviceDoesNotDeclare aHeldCallOutlivesAnotherCall noPairingStartsInACall noAnswerIsRefusedInHaste
  for t in anAppsCallLeavesTheHost anAnsweredCallHasAudioOrEnds theHostIsReadyAgain theLinkIsUpUnlessAnAppCalls aFaultIsFound; do
    quint verify audio_link.qnt --main audio_link_designed --backend tlc --temporal $t
  done
  for m in no_comparison a_name_is_read any_bond_counts any_phone_will_do a_yes_for_anyone only_the_helper_closes the_host_alone_is_asked designed; do
    quint test pairing_test.qnt --main $m
  done
  reached pairing.qnt pairing_designed
  quint verify pairing.qnt --main pairing_designed --backend tlc --invariants noStrangerGetsTheLink
  for t in theWindowCloses noStrangerStaysBonded aMissingBondIsMade; do
    quint verify pairing.qnt --main pairing_designed --backend tlc --temporal $t
  done
  touch $out
''
