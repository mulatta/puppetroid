{
  lib,
  formats,
  python3Packages,
}:
let
  version = "0.1.0";

  pyproject = (formats.toml { }).generate "pyproject.toml" {
    project = {
      name = "puppetroid-adapter";
      inherit version;
      requires-python = ">=3.12";
      license = "AGPL-3.0-or-later";
      authors = [ { name = "Seungwon Lee"; } ];
    };
    build-system = {
      requires = [ "setuptools>=77" ];
      build-backend = "setuptools.build_meta";
    };
    tool.setuptools.package-data.puppetroid = [ "owner.json" ];
  };

  library = lib.fileset.unions [
    ../../LICENSE
    ../../contract/public/owner.json
    ../../src/puppetroid/__init__.py
    (lib.fileset.difference ../../src/puppetroid/adapter (
      lib.fileset.unions [
        ../../src/puppetroid/adapter/call_service
        ../../src/puppetroid/adapter/chat
        ../../src/puppetroid/adapter/kakaotalk
      ]
    ))
    ../../src/puppetroid/contract.py
    ../../src/puppetroid/owner.json
  ];

  runtime = lib.fileset.unions [
    library
    ../../src/puppetroid/adapter/chat
    (lib.fileset.difference ../../src/puppetroid/adapter/kakaotalk ../../src/puppetroid/adapter/kakaotalk/README.md)
  ];
in
python3Packages.buildPythonPackage {
  pname = "puppetroid-adapter";
  inherit version;
  pyproject = true;

  src = lib.fileset.toSource {
    root = ../../.;
    fileset = runtime;
  };

  passthru.librarySrc = lib.fileset.toSource {
    root = ../../.;
    fileset = library;
  };

  passthru.checkSrc = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      runtime
      ../../contract/public/chat-api.json
      ../../contract/public/chat-mcp.json
      ../../spec/outbox_file_test.qnt
      ../../tests/adapter/chat
      ../../tests/adapter/kakaotalk
    ];
  };

  postPatch = ''
    cp ${pyproject} pyproject.toml
  '';

  build-system = [ python3Packages.setuptools ];

  doCheck = false;
  nativeCheckInputs = [ python3Packages.unittestCheckHook ];
  unittestFlags = [
    "-s"
    "tests/adapter/chat"
  ];

  pythonImportsCheck = [
    "puppetroid.adapter"
    "puppetroid.adapter.chat.cli"
    "puppetroid.adapter.testing"
  ];

  # The tests serve the API on the loopback address.
  __darwinAllowLocalNetworking = true;

  meta.license = lib.licenses.agpl3Plus;
}
