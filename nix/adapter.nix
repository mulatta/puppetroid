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
    root = ../.;
    fileset = lib.fileset.unions [
      ../src/puppetroid/__init__.py
      ../src/puppetroid/adapter.py
    ];
  };

  postPatch = ''
    cp ${pyproject} pyproject.toml
  '';

  build-system = [ python3Packages.setuptools ];

  pythonImportsCheck = [ "puppetroid.adapter" ];
}
