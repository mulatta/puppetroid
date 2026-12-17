{
  runCommand,
  quint,
}:
runCommand "spec" { nativeBuildInputs = [ quint ]; } ''
  cp -r ${../spec} spec
  chmod -R u+w spec
  cd spec
  export HOME=$TMPDIR
  for m in no_wait no_persist no_confirm chosen; do
    quint test write_turn_test.qnt --main $m
  done
  quint run write_turn.qnt --main write_turn_2x2 --max-samples 2000 --max-steps 40 \
    --invariants oneWriter writersHoldTurn noLeaseBeforeReturnRun
  quint verify write_turn.qnt --main write_turn_2x2 --backend tlc \
    --invariants oneWriter writersHoldTurn noLeaseBeforeReturnRun
  quint verify write_turn.qnt --main write_turn_1x2 --backend tlc --temporal returnsToIdle
  touch $out
''
