{
  lib,
  formats,
  python3Packages,
}:
let
  version = "0.1.0";

  pyproject = (formats.toml { }).generate "pyproject.toml" {
    project = {
      name = "puppetroid-client";
      inherit version;
      requires-python = ">=3.12";
      license = "AGPL-3.0-or-later";
      authors = [ { name = "Seungwon Lee"; } ];
      scripts.puppetroid = "puppetroid_client.cli:main";
    };
    build-system = {
      requires = [ "setuptools>=77" ];
      build-backend = "setuptools.build_meta";
    };
    tool.setuptools.packages.find = {
      where = [ "src" ];
      include = [ "puppetroid_client" ];
    };
  };
in
python3Packages.buildPythonApplication {
  pname = "puppetroid-client";
  inherit version;
  pyproject = true;

  src = lib.fileset.toSource {
    root = ../../.;
    fileset = lib.fileset.unions [
      ../../LICENSE
      ../../src/puppetroid/adapter/screen.py
      ../../src/puppetroid/drawing.py
      ../../src/puppetroid/lines.py
      ../../src/puppetroid/printed.py
      ../../src/puppetroid_client
    ];
  };

  postPatch = ''
    cp ${pyproject} pyproject.toml
  '';

  build-system = [ python3Packages.setuptools ];

  pythonImportsCheck = [ "puppetroid_client.cli" ];

  meta = {
    description = "Command line for a phone and its chats that needs only a token";
    mainProgram = "puppetroid";
    license = lib.licenses.agpl3Plus;
  };
}
