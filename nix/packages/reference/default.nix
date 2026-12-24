{
  lib,
  runCommand,
  writeShellApplication,
  coreutils,
  python3,
  nixosOptionsDoc,
  nixosSystem,
  module,
}:
let
  root = ../../..;

  src = lib.fileset.toSource {
    inherit root;
    fileset = lib.fileset.unions [
      (root + "/contract")
      ./render.py
    ];
  };
  render = "python3 ${src}/nix/packages/reference/render.py";

  inherit
    (nixosSystem {
      system = "x86_64-linux";
      modules = [ module ];
    })
    options
    ;

  inRepository =
    declaration:
    let
      prefix = "${toString root}/";
      path = lib.removePrefix prefix (toString declaration);
    in
    lib.throwIfNot (lib.hasPrefix prefix (toString declaration))
      "${toString declaration} declares an option outside this repository"
      {
        name = path;
        url = "../../${path}";
      };

  optionsDoc = nixosOptionsDoc {
    options = {
      inherit (options) puppetroid;
    };
    transformOptions = option: option // { declarations = map inRepository option.declarations; };
  };

  pages = runCommand "puppetroid-reference" { nativeBuildInputs = [ python3 ]; } ''
    ${render} pages ${src} $out
    {
      cat <<'HEAD'
    # The options of the NixOS module

    This page is generated from the options that [`nix/modules`](../../nix/modules) declares. Do not edit it. Change an option there, then run `nix run .#reference` to write the page again.

    HEAD
      cat ${optionsDoc.optionsCommonMark}
    } > $out/options.md
  '';

  openapi = runCommand "chat-api.openapi.json" { nativeBuildInputs = [ python3 ]; } ''
    ${render} openapi ${src} > $out
  '';
in
writeShellApplication {
  name = "puppetroid-reference";
  runtimeInputs = [ coreutils ];
  passthru = { inherit pages openapi; };
  text = ''
    if [ ! -f flake.nix ] || [ ! -d contract ]; then
      echo "run this at the root of the repository" >&2
      exit 1
    fi
    mkdir -p docs/reference
    install -m 644 ${pages}/* docs/reference/
    for file in docs/reference/*; do
      if [ ! -e ${pages}/"''${file##*/}" ]; then
        echo "$file is not generated: remove it, or the check reference fails" >&2
      fi
    done
  '';
  meta.license = lib.licenses.agpl3Plus;
}
