{
  config,
  lib,
  utils,
  ...
}:
let
  cfg = config.puppetroid;
  services = lib.filterAttrs (_: a: a.chat.enable || a.calls.enable) cfg.adapters;
in
{
  config = lib.mkIf cfg.enable {
    systemd.sockets = lib.mapAttrs' (
      name: _:
      lib.nameValuePair "puppetroid-${name}-command" {
        description = "puppetroid ${name} commands for the owner";
        wantedBy = [ "sockets.target" ];
        socketConfig = {
          ListenStream = "/run/puppetroid-commands/${name}.sock";
          Accept = true;
          SocketUser = "puppetroid";
          SocketMode = "0600";
        };
      }
    ) services;

    systemd.services = lib.mapAttrs' (
      name: a:
      lib.nameValuePair "puppetroid-${name}-command@" {
        description = "puppetroid ${name} command for the owner";
        serviceConfig = {
          ExecStart = utils.escapeSystemdExecArgs [
            (lib.getExe cfg.package)
            "adapter-cli"
            "serve"
            (lib.getExe' a.package "puppetroid-${name}")
          ];
          StandardInput = "socket";
          StandardOutput = "socket";
          StandardError = "journal";
          SyslogIdentifier = "puppetroid-${name}-command";
          User = a.user;
          Group = a.user;
          StateDirectory = "puppetroid-${name}";
          StateDirectoryMode = "0700";
          UMask = "0077";
        }
        // import ../sandbox.nix;
      }
    ) services;
  };
}
