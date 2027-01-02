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

  forAdapters = lib.fileset.unions [
    ../../src/puppetroid/adapter/calls.py
    ../../src/puppetroid/adapter/notifications.py
    ../../src/puppetroid/adapter/numbers.py
    ../../src/puppetroid/adapter/sms.py
    ../../src/puppetroid/adapter/state.py
    ../../src/puppetroid/adapter/testing.py
  ];

  runtime =
    lib.fileset.difference
      (lib.fileset.unions [
        ../../LICENSE
        ../../contract/public/owner.json
        ../../pyproject.toml
        ../../src
      ])
      (
        lib.fileset.unions [
          forAdapters
          ../../src/puppetroid/adapter/chat
          ../../src/puppetroid/adapter/call_service
          ../../src/puppetroid/adapter/kakaotalk
          ../../src/puppetroid/audio_helper
          ../../src/puppetroid/call_client
          ../../src/puppetroid_client
          ../../src/puppetroid_voice
        ]
      );
in
python3Packages.buildPythonApplication {
  pname = "puppetroid";
  version = "0.1.0";
  pyproject = true;

  src = lib.fileset.toSource {
    root = ../../.;
    fileset = runtime;
  };

  passthru.checkSrc = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      runtime
      forAdapters
      ../../contract/internal
      ../../contract/public/gateway-api.json
      ../../contract/public/mcp.json
      ../../docs/guide/write-an-adapter.md
      ../../nix/modules/commands.json
      ../../spec/owner.qnt
      ../../src/puppetroid_client
      (lib.fileset.difference ../../tests (
        lib.fileset.unions [
          ../../tests/adapter
          ../../tests/client
          ../../tests/voice
          (lib.fileset.difference ../../tests/audio_helper ../../tests/audio_helper/clock.py)
        ]
      ))
    ];
  };

  build-system = [ python3Packages.setuptools ];

  doCheck = false;
  nativeCheckInputs = [ python3Packages.unittestCheckHook ];
  unittestFlags = [
    "-s"
    "tests"
  ];

  pythonImportsCheck = [ "puppetroid.cli" ];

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

  meta = {
    mainProgram = "puppetroid-owner";
    license = lib.licenses.agpl3Plus;
  };

  # The tests serve MCP on the loopback address.
  __darwinAllowLocalNetworking = true;
}
