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
    };
    build-system = {
      requires = [ "setuptools" ];
      build-backend = "setuptools.build_meta";
    };
  };
in
python3Packages.buildPythonPackage {
  pname = "puppetroid-adapter";
  inherit version;
  pyproject = true;

  src = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      ../../contract/chat-api.json
      ../../contract/chat-mcp.json
      ../../src/puppetroid/__init__.py
      ../../src/puppetroid/adapter
      ../../tests/adapter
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
  ];

  # The tests serve the API on the loopback address.
  __darwinAllowLocalNetworking = true;
}
