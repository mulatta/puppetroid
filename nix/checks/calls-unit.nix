{
  lib,
  runCommand,
  python3,
}:
let
  src = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      ../../contract
      ../../docs/guide/calls-client.py
      ../../src
      ../../tests
    ];
  };
in
runCommand "calls-unit"
  {
    nativeBuildInputs = [ (python3.withPackages (ps: [ ps.aiohttp ])) ];
    __darwinAllowLocalNetworking = true;
  }
  ''
    export PYTHONPATH=${src}/src:${src}/tests PYTHONDONTWRITEBYTECODE=1
    python3 -m unittest discover -s ${src}/tests/adapter/call_service
    touch $out
  ''
