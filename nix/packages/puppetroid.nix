{
  lib,
  python3Packages,
  android-tools,
  runCommand,
  scrcpy,
}:
let
  scrcpyServer = runCommand "scrcpy-server-${scrcpy.version}" { } ''
    cp ${scrcpy}/share/scrcpy/scrcpy-server $out
  '';
in
python3Packages.buildPythonApplication {
  pname = "puppetroid";
  version = "0.1.0";
  pyproject = true;

  src = lib.fileset.toSource {
    root = ../../.;
    fileset =
      lib.fileset.difference
        (lib.fileset.unions [
          ../../contract
          ../../docs/guide/write-an-adapter.md
          ../../nix/modules/commands.json
          ../../pyproject.toml
          ../../spec/owner.qnt
          ../../src
          ../../tests
        ])
        (
          lib.fileset.unions [
            ../../src/puppetroid/adapter/chat
            ../../src/puppetroid/adapter/call_service
            ../../src/puppetroid/audio_helper
            ../../tests/adapter
            (lib.fileset.difference ../../tests/audio_helper ../../tests/audio_helper/clock.py)
          ]
        );
  };

  build-system = [ python3Packages.setuptools ];

  doCheck = false;
  nativeCheckInputs = [ python3Packages.unittestCheckHook ];
  unittestFlags = [
    "-s"
    "tests"
  ];

  makeWrapperArgs = [
    "--prefix"
    "PATH"
    ":"
    (lib.makeBinPath [ android-tools ])
    "--set-default"
    "PUPPETROID_SCRCPY_SERVER"
    scrcpyServer
    "--set-default"
    "PUPPETROID_SCRCPY_VERSION"
    scrcpy.version
  ];

  meta.mainProgram = "puppetroid";

  # The tests serve MCP on the loopback address.
  __darwinAllowLocalNetworking = true;
}
