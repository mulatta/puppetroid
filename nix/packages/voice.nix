{
  lib,
  formats,
  python3Packages,
  pipecat-ai,
  ty,
}:
let
  version = "0.1.0";

  pyproject = (formats.toml { }).generate "pyproject.toml" {
    project = {
      name = "puppetroid-voice";
      inherit version;
      requires-python = ">=3.12";
      license = "AGPL-3.0-or-later";
      authors = [ { name = "Seungwon Lee"; } ];
      dependencies = [
        "aiohttp"
        "pipecat-ai"
      ];
      scripts.puppetroid-voice = "puppetroid_voice.cli:main";
    };
    build-system = {
      requires = [ "setuptools>=77" ];
      build-backend = "setuptools.build_meta";
    };
  };

  runtime = lib.fileset.unions [
    ../../LICENSE
    ../../src/puppetroid/__init__.py
    ../../src/puppetroid/call_client
    ../../src/puppetroid_voice
  ];
in
python3Packages.buildPythonPackage {
  pname = "puppetroid-voice";
  inherit version;
  pyproject = true;

  src = lib.fileset.toSource {
    root = ../../.;
    fileset = runtime;
  };

  passthru = {
    checkSrc = lib.fileset.toSource {
      root = ../../.;
      fileset = lib.fileset.unions [
        ../../LICENSE
        ../../src/puppetroid_voice/__init__.py
        ../../src/puppetroid_voice/answer.py
        ../../src/puppetroid_voice/brief.py
        ../../src/puppetroid_voice/session.py
        ../../src/puppetroid_voice/sound.py
        ../../src/puppetroid_voice/speech.py
        ../../tests/voice
      ];
    };
    domain = [
      "puppetroid_voice.answer"
      "puppetroid_voice.brief"
      "puppetroid_voice.session"
      "puppetroid_voice.sound"
      "puppetroid_voice.speech"
    ];
  };

  postPatch = ''
    cp ${pyproject} pyproject.toml
  '';

  build-system = [ python3Packages.setuptools ];

  dependencies = [
    python3Packages.aiohttp
    pipecat-ai
  ];

  doCheck = false;
  nativeCheckInputs = [
    python3Packages.unittestCheckHook
    ty
  ];
  unittestFlags = [
    "-s"
    "tests/voice"
  ];

  pythonImportsCheck = [
    "puppetroid_voice.brief"
    "puppetroid_voice.cli"
  ];

  meta = {
    license = lib.licenses.agpl3Plus;
    mainProgram = "puppetroid-voice";
  };
}
