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
      (import ./call-files.nix { inherit lib; })
      ../../docs/guide/call-service.md
      ../../docs/guide/calls-client.py
      ../../docs/guide/calls-line.md
      ../../docs/guide/calls-line.py
      ../../tests/adapter/call_service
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
