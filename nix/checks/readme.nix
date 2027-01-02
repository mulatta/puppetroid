{
  lib,
  nixosSystem,
  runCommand,
  module,
}:
let
  text = builtins.readFile ../../README.md;

  matches = pattern: string: map lib.head (lib.filter lib.isList (builtins.split pattern string));

  guide = builtins.readFile ../../docs/guide/host-and-phone.md;
  accessPoint = lib.head (
    matches "```nix\n([^`]*)```" (lib.elemAt (lib.splitString "\n## Access point\n" guide) 1)
  );

  declarations = matches "```nix\n([^`]*)```" text ++ [ accessPoint ];
  prose = lib.concatStrings (lib.filter lib.isString (builtins.split "```[^`]*```" text));
  spans = matches "`([^`\n]+)`" prose;

  host =
    count:
    nixosSystem {
      system = "x86_64-linux";
      modules = [
        module
        {
          boot.loader.grub.enable = false;
          fileSystems."/" = {
            device = "none";
            fsType = "tmpfs";
          };
          system.stateVersion = "26.05";
        }
      ]
      ++ lib.imap1 (n: builtins.toFile "readme-${toString n}.nix") (lib.take count declarations);
    };

  options = map (option: option.name) (lib.optionAttrSetToDocList (host 0).options.puppetroid);
  ofHost = lib.importJSON ../modules/commands.json;
  ofClient = map lib.last (
    lib.filter lib.isList (
      builtins.split "(Command|_acts)\\([ \n]*\"([a-z]+)\"" (
        builtins.readFile ../../src/puppetroid_client/phone_commands.py
      )
    )
  );
  command = span: lib.elemAt (lib.splitString " " span) 1;

  unknown = lib.filter (
    span:
    if lib.hasPrefix "puppetroid." span then
      !lib.any (name: name == span || lib.hasPrefix "${span}." name) options
    else
      lib.hasPrefix "puppetroid-owner " span && !lib.elem (command span) ofHost
      || lib.hasPrefix "puppetroid " span && !lib.elem (command span) ofClient
  ) spans;

  evaluates = count: lib.isString (host count).config.system.build.toplevel.drvPath;
in
assert lib.assertMsg (declarations != [ ]) "README.md holds no declaration in a nix block.";
assert lib.assertMsg (unknown == [ ])
  "README.md names ${lib.concatStringsSep ", " unknown}, and the module has no such option and neither program such a command.";
assert lib.all evaluates (lib.range 1 (lib.length declarations));
runCommand "readme" { } "touch $out"
