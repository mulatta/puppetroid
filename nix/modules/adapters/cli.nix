{
  config,
  lib,
  pkgs,
  utils,
  ...
}:
let
  cfg = config.puppetroid;
  adapters = lib.filterAttrs (_: a: a.chat.enable || a.calls.enable) cfg.adapters;

  program = name: a: lib.getExe' a.package "puppetroid-${name}";

  cliSocket = name: "/run/puppetroid-${name}/cli.sock";

  sandbox = import ../sandbox.nix;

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
          case " $(id -nG) " in
            *" puppetroid-operators "*)
              exec ${lib.getExe cfg.package} adapter-cli call ${cliSocket name} -- "$@"
              ;;
          esac
          echo "puppetroid-${name}: run this as root, as ${a.user}, or as one of puppetroid.operators" >&2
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

    systemd.services = lib.mkIf (cfg.operators != [ ]) (
      lib.mapAttrs' (
        name: a:
        lib.nameValuePair "puppetroid-${name}-cli@" {
          description = "puppetroid ${name} CLI for an operator";
          serviceConfig = {
            ExecStart = utils.escapeSystemdExecArgs [
              (lib.getExe cfg.package)
              "adapter-cli"
              "serve"
              (program name a)
            ];
            StandardInput = "socket";
            StandardOutput = "socket";
            StandardError = "journal";
            SyslogIdentifier = "puppetroid-${name}-cli";
            User = a.user;
            Group = a.user;
            StateDirectory = "puppetroid-${name}";
            StateDirectoryMode = "0700";
            UMask = "0077";
          }
          // sandbox;
        }
      ) adapters
    );

    security.polkit =
      let
        units = lib.mapAttrsToList (name: _: "puppetroid-${name}.service") adapters;
      in
      lib.mkIf (cfg.operators != [ ]) {
        enable = true;
        extraConfig = ''
          polkit.addRule(function (action, subject) {
            if (action.id == "org.freedesktop.systemd1.manage-units" &&
                subject.isInGroup("puppetroid-operators") &&
                ${builtins.toJSON units}.indexOf(action.lookup("unit")) >= 0 &&
                ["start", "stop", "restart"].indexOf(action.lookup("verb")) >= 0) {
              return polkit.Result.YES;
            }
          });
        '';
      };

    systemd.sockets = lib.mkIf (cfg.operators != [ ]) (
      lib.mapAttrs' (
        name: _:
        lib.nameValuePair "puppetroid-${name}-cli" {
          description = "puppetroid ${name} CLI socket for operators";
          wantedBy = [ "sockets.target" ];
          socketConfig = {
            ListenStream = cliSocket name;
            Accept = true;
            SocketGroup = "puppetroid-operators";
            SocketMode = "0660";
          };
        }
      ) adapters
    );
  };
}
