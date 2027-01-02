{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.puppetroid;
  adapters = lib.filterAttrs (_: a: a.chat.enable || a.calls.enable) cfg.adapters;

  program = name: a: lib.getExe' a.package "puppetroid-${name}";

  cli =
    name: a:
    pkgs.writeShellApplication {
      name = "puppetroid-${name}";
      runtimeInputs = [
        pkgs.coreutils
        pkgs.util-linux
      ];
      text = ''
        if [ "$(id -un)" = ${a.user} ]; then
          exec ${program name a} "$@"
        fi
        if [ "$(id -u)" != 0 ]; then
          echo "puppetroid-${name}: run this as root or as ${a.user}, or run puppetroid admin ${name} as a client" >&2
          exit 1
        fi
        exec setpriv --reuid ${a.user} --regid ${a.user} --init-groups -- ${program name a} "$@"
      '';
    };
in
{
  config = lib.mkIf (cfg.enable && adapters != { }) {
    assertions = lib.mapAttrsToList (name: a: {
      assertion = a.package != null;
      message = "puppetroid.adapters.${name}.package: the adapter runs puppetroid-${name} from its package.";
    }) adapters;

    users.users = lib.mapAttrs' (
      _: a:
      lib.nameValuePair a.user {
        isSystemUser = true;
        group = a.user;
      }
    ) adapters;
    users.groups = lib.mapAttrs' (_: a: lib.nameValuePair a.user { }) adapters;

    environment.systemPackages = lib.mapAttrsToList cli adapters;
  };
}
