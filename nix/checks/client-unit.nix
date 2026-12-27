{
  lib,
  runCommand,
  python3,
  puppetroid-adapter,
  puppetroid-client,
}:
let
  src = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      ../../tests/adapter/chat/adapter.py
      ../../tests/adapter/chat/invented.py
      ../../tests/adapter/chat/invented.toml
      ../../tests/client
    ];
  };
in
runCommand "client-unit"
  {
    nativeBuildInputs = [ (python3.withPackages (_: [ puppetroid-adapter ])) ];
    env.PUPPETROID_CLIENT = lib.getExe puppetroid-client;
    __darwinAllowLocalNetworking = true;
  }
  ''
    export PYTHONDONTWRITEBYTECODE=1
    python3 -m unittest discover -s ${src}/tests/client
    touch $out
  ''
