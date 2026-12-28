{
  lib,
  runCommand,
  python3,
  name,
  arguments,
  flac,
}:
let
  src = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      ../../contract
      ../../docs/guide/call-service.md
      ../../docs/guide/calls-client.py
      ../../docs/guide/calls-line.md
      ../../docs/guide/calls-line.py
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
in
runCommand name
  {
    nativeBuildInputs = [
      (python3.withPackages (ps: [ ps.aiohttp ]))
      flac
    ];
    __darwinAllowLocalNetworking = true;
  }
  ''
    export PYTHONPATH=${src}/src:${src}/tests PYTHONDONTWRITEBYTECODE=1
    cd ${src}
    python3 ${arguments}
    touch $out
  ''
