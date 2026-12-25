{
  lib,
  runCommand,
  python3,
  quint,
}:
let
  src = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      ../../contract
      ../../spec/call_service.qnt
      ../../spec/call_service_replay.qnt
      ../../spec/call_service_replay_test.qnt
      ../../src
      ../../tests/adapter/call_service
      ../../tests/audio_helper/clock.py
      ../../tests/credentials.py
      ../../tests/fakecompanion.py
      ../../tests/fakelink.py
      ../../tests/fakephone.py
      ../../tests/fakescreen.py
      ../../tests/fakeserver.py
      ../../tests/recorded.py
      ../../tests/test_bond.py
      ../../tests/test_call_audio.py
      ../../tests/test_call_ops.py
    ];
  };
  sampled = 40;
  fixed = 23;
in
runCommand "calls-replay"
  {
    nativeBuildInputs = [
      quint
      (python3.withPackages (ps: [ ps.aiohttp ]))
    ];
    __darwinAllowLocalNetworking = true;
  }
  ''
    export HOME=$TMPDIR PYTHONDONTWRITEBYTECODE=1
    export PYTHONPATH=${src}/src:${src}/tests:${src}/tests/adapter/call_service
    export CALL_SERVICE_TRACES=$PWD/traces
    mkdir traces
    sample() {
      quint run ${src}/spec/call_service_replay.qnt --main call_service_replayed \
        --init "$1" --step "$2" --seed 1 --max-steps 40 --verbosity 1 \
        --max-samples ${toString sampled} --n-traces ${toString sampled} \
        --out-itf "traces/$3_{seq}.itf.json"
    }
    sample began replayed ringing
    sample began replayedInACall talking
    sample beganFree replayed free
    sample beganFree replayedInADial dialed
    quint test ${src}/spec/call_service_replay_test.qnt --main replayed \
      --max-samples 1 --out-itf 'traces/{test}.itf.json'
    written=$(find traces -name '*.itf.json' | wc -l)
    echo "quint wrote $written traces"
    test "$written" = ${toString (4 * sampled + fixed)}
    python3 -m unittest model_replay
    touch $out
  ''
