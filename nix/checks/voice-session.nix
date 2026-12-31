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
}:
let
  python = python3.withPackages (ps: [
    ps.aiohttp
    ps.pytest
    ps.pytest-xdist
    pipecat-ai
  ]);
  src = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      (import ./call-files.nix { inherit lib; })
      ../../contract/public/voice-api.json
      ../../src/puppetroid_voice
      ../../tests/adapter/call_service/between.py
      ../../tests/adapter/call_service/line_scene.py
      ../../tests/voice/bench
      ../../tests/voice/session
    ];
  };
  tests = "${src}/tests";
in
runCommand "voice-session"
  {
    nativeBuildInputs = [
      curl
      flac
      python
      ty
    ];
    passthru = {
      build = writeShellApplication {
        name = "voice-cascade";
        runtimeInputs = [ python ];
        text = ''
          export PYTHONPATH=${src}/src:${tests}/voice/session
          exec python3 ${tests}/voice/session/cascade.py "$@"
        '';
      };
      listen = writeShellApplication {
        name = "voice-listen";
        runtimeInputs = [ python ];
        text = ''
          export PYTHONPATH=${src}/src
          exec python3 ${tests}/voice/bench/listen.py "$@"
        '';
      };
    };
    env.VOICE_BENCH_LINES = voice-bench.lines;
    __darwinAllowLocalNetworking = true;
  }
  ''
    export PYTHONPATH=${src}/src:${tests}:${tests}/adapter/call_service:${tests}/voice/bench:${tests}/voice/session
    export PYTHONDONTWRITEBYTECODE=1 HOME=$TMPDIR
    cd ${tests}/voice/session
    python3 -m pytest -q -p no:cacheprovider -n 8 --dist worksteal .
    touch $out
  ''
