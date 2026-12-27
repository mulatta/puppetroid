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
  written = 53;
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
    mkdir sampled written
    sample() {
      quint run ${src}/spec/call_service_replay.qnt --main call_service_replayed \
        --init "$1" --step "$2" --seed 1 --max-steps 40 --verbosity 1 \
        --max-samples ${toString sampled} --n-traces ${toString sampled} \
        --out-itf "sampled/$3_{seq}.itf.json"
    }
    sample began replayed ringing
    sample began replayedInACall talking
    sample beganFree replayed free
    sample beganFree replayedInADial dialed
    quint test ${src}/spec/call_service_replay_test.qnt --main replayed \
      --max-samples 1 --out-itf 'written/{test}.itf.json'
    test "$(find sampled -name '*.itf.json' | wc -l)" = ${toString (4 * sampled)}
    test "$(find written -name '*.itf.json' | wc -l)" = ${toString written}
    replay=${src}/tests/adapter/call_service
    python3 $replay/model_replay.py written sampled
    python3 $replay/replay_breakages.py written sampled
    touch $out
  ''
