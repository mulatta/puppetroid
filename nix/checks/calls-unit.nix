{
  lib,
  runCommand,
  python3,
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
runCommand "calls-unit"
  {
    nativeBuildInputs = [
      (python3.withPackages (ps: [
        ps.aiohttp
        ps.pytest
        ps.pytest-xdist
      ]))
      flac
    ];
    __darwinAllowLocalNetworking = true;
  }
  ''
    export PYTHONPATH=${src}/src:${src}/tests PYTHONDONTWRITEBYTECODE=1
    cd ${src}
    python3 -m pytest -q -p no:cacheprovider -n 8 --dist worksteal tests/adapter/call_service
    touch $out
  ''
