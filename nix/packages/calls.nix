{
  lib,
  formats,
  python3Packages,
  flac,
}:
let
  version = "0.1.0";

  pyproject = (formats.toml { }).generate "pyproject.toml" {
    project = {
      name = "puppetroid-calls";
      inherit version;
      requires-python = ">=3.12";
      license = "AGPL-3.0-or-later";
      authors = [ { name = "Seungwon Lee"; } ];
      dependencies = [ "aiohttp" ];
      scripts.puppetroid-calls = "puppetroid.adapter.call_service.cli:main";
    };
    build-system = {
      requires = [ "setuptools>=77" ];
      build-backend = "setuptools.build_meta";
    };
  };
in
python3Packages.buildPythonApplication {
  pname = "puppetroid-calls";
  inherit version;
  pyproject = true;

  src = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      ../../LICENSE
      ../../src/puppetroid/__init__.py
      (lib.fileset.difference ../../src/puppetroid/adapter (
        lib.fileset.unions [
          ../../src/puppetroid/adapter/chat
          ../../src/puppetroid/adapter/kakaotalk
        ]
      ))
    ];
  };

  postPatch = ''
    cp ${pyproject} pyproject.toml
  '';

  build-system = [ python3Packages.setuptools ];
  dependencies = [ python3Packages.aiohttp ];

  makeWrapperArgs = [
    "--prefix"
    "PATH"
    ":"
    (lib.makeBinPath [ flac ])
  ];

  doCheck = false;

  meta = {
    mainProgram = "puppetroid-calls";
    license = lib.licenses.agpl3Plus;
  };
}
