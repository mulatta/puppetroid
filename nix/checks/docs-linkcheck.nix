{
  lib,
  runCommand,
  testers,
}:
let
  root = ../..;

  documents = lib.fileset.fileFilter (file: file.hasExt "md") root;

  site =
    runCommand "puppetroid-documents"
      {
        __structuredAttrs = true;
        documents = lib.fileset.toSource {
          inherit root;
          fileset = documents;
        };
        others = map (lib.path.removePrefix root) (
          lib.fileset.toList (lib.fileset.difference root documents)
        );
      }
      ''
        cp -r --no-preserve=mode "$documents" "$out"
        cd "$out"
        for file in "''${others[@]}"; do
          mkdir -p "$(dirname "$file")"
          touch "$file"
        done
      '';
in
testers.lycheeLinkCheck {
  inherit site;
  extraConfig = {
    extensions = [ "md" ];
    # lychee applies only the first remap that matches a link.
    remap = [
      "^file://${site}(/|#|$) file://${site}$1"
      "^file:// file:///outside-the-repository/"
    ];
  };
}
