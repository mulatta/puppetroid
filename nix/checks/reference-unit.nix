{
  lib,
  runCommand,
  python3,
}:
let
  src = lib.fileset.toSource {
    root = ../packages/reference;
    fileset = lib.fileset.fileFilter (file: file.hasExt "py") ../packages/reference;
  };
in
runCommand "reference-unit" { nativeBuildInputs = [ python3 ]; } ''
  export PYTHONDONTWRITEBYTECODE=1
  python3 -m unittest discover -s ${src}
  touch $out
''
