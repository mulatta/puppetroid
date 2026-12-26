{
  lib,
  formats,
  python3Packages,
}:
let
  version = "0.1.0";

  pyproject = (formats.toml { }).generate "pyproject.toml" {
    project = {
      name = "puppetroid-audio";
      inherit version;
      requires-python = ">=3.12";
      license = "AGPL-3.0-or-later";
      authors = [ { name = "Seungwon Lee"; } ];
      dependencies = [ "dbus-fast" ];
      scripts = {
        puppetroid-audio = "puppetroid.audio_helper.main:main";
        puppetroid-audio-off = "puppetroid.audio_helper.main:off";
      };
    };
    build-system = {
      requires = [ "setuptools>=77" ];
      build-backend = "setuptools.build_meta";
    };
  };

  runtime = lib.fileset.unions [
    ../../LICENSE
    ../../src/puppetroid/__init__.py
    (lib.fileset.difference ../../src/puppetroid/adapter (
      lib.fileset.unions [
        ../../src/puppetroid/adapter/call_service
        ../../src/puppetroid/adapter/chat
        ../../src/puppetroid/adapter/kakaotalk
      ]
    ))
    ../../src/puppetroid/audio_helper
    ../../src/puppetroid/tell.py
  ];
in
python3Packages.buildPythonApplication {
  pname = "puppetroid-audio";
  inherit version;
  pyproject = true;

  src = lib.fileset.toSource {
    root = ../../.;
    fileset = runtime;
  };

  passthru.checkSrc = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.union runtime ../../tests/audio_helper;
  };

  postPatch = ''
    cp ${pyproject} pyproject.toml
  '';

  build-system = [ python3Packages.setuptools ];
  dependencies = [ python3Packages.dbus-fast ];

  doCheck = false;
  nativeCheckInputs = [ python3Packages.unittestCheckHook ];
  unittestFlags = [
    "-s"
    "tests/audio_helper"
  ];

  pythonImportsCheck = [ "puppetroid.audio_helper.main" ];

  meta = {
    mainProgram = "puppetroid-audio";
    license = lib.licenses.agpl3Plus;
  };
}
