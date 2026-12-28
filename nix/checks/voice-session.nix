{
  lib,
  runCommand,
  curl,
  flac,
  python3,
  voice-bench,
  writeShellApplication,
  pipecat-ai,
  ty,
  name,
  arguments,
}:
let
  python = python3.withPackages (ps: [
    ps.aiohttp
    pipecat-ai
  ]);
  src = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      ../../contract
      ../../src/puppetroid
      ../../src/puppetroid_voice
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
      ../../tests/voice/bench
      ../../tests/voice/session
    ];
  };
  tests = "${src}/tests";
in
runCommand name
  {
    nativeBuildInputs = [
      curl
      flac
      python
      ty
    ];
    passthru.build = writeShellApplication {
      name = "voice-cascade";
      runtimeInputs = [ python ];
      text = ''
        export PYTHONPATH=${src}/src:${tests}/voice/session
        exec python3 ${tests}/voice/session/cascade.py "$@"
      '';
    };
    env.VOICE_BENCH_LINES = voice-bench.lines;
    __darwinAllowLocalNetworking = true;
  }
  ''
    export PYTHONPATH=${src}/src:${tests}:${tests}/adapter/call_service:${tests}/voice/bench:${tests}/voice/session
    export PYTHONDONTWRITEBYTECODE=1 HOME=$TMPDIR
    cd ${tests}/voice/session
    python3 ${arguments}
    touch $out
  ''
