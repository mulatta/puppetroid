{
  config,
  lib,
  utils,
  ...
}:
let
  inherit (lib) mkOption types;
  cfg = config.puppetroid;
  adapters = lib.filterAttrs (_: a: a.screenMcp.enable) cfg.adapters;
in
{
  options.puppetroid.adapters = mkOption {
    type = types.attrsOf (
      types.submodule (
        { name, config, ... }:
        {
          options.screenMcp = {
            enable = lib.mkEnableOption ''
              the adapter as an MCP server: the module runs
              `puppetroid adapter-mcp ${name}` as the service
              `puppetroid-${name}`, makes its user, and sets `screen` in
              {option}`requires`. An agent reads and drives the screen through
              its tools without a lease
            '';
            listen = mkOption {
              type = types.strMatching ".+:[0-9]+";
              default = "127.0.0.1:7442";
              example = "10.0.0.1:7442";
              description = ''
                The address and port of the MCP endpoint `/mcp`, as
                `HOST:PORT`. It has no TLS, so use an address that only the
                clients reach. The module opens no firewall port.
              '';
            };
            clients = mkOption {
              type = types.attrsOf (
                types.submodule {
                  options.tokenHash = mkOption {
                    type = types.strMatching "sha256:[0-9a-f]{64}";
                    example = "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08";
                    description = ''
                      The SHA-256 hash of the client's bearer token, made as for
                      {option}`chat.clients`.
                    '';
                  };
                }
              );
              default = { };
              description = ''
                The clients of the endpoint, by name. The adapter keeps the refs
                and the screens it showed for each client. Several conversations
                may share a client: each write names a screen that its own
                conversation got. A name starts with a lower-case letter and has
                up to 32 lower-case letters, digits and hyphens.
              '';
            };
          };
          config.requires = lib.mkIf config.screenMcp.enable { screen = true; };
        }
      )
    );
  };

  config = lib.mkIf (cfg.enable && adapters != { }) {
    assertions = lib.concatLists (
      lib.mapAttrsToList (
        name: a:
        let
          at = "puppetroid.adapters.${name}";
        in
        [
          {
            assertion = a.screenMcp.clients != { };
            message = "${at}.screenMcp.clients is empty, so the adapter would not start.";
          }
          {
            assertion = lib.all (client: builtins.match "[a-z][a-z0-9-]{0,31}" client != null) (
              lib.attrNames a.screenMcp.clients
            );
            message = "A name in ${at}.screenMcp.clients does not start with a lower-case letter and go on with up to 31 lower-case letters, digits and hyphens.";
          }
          {
            assertion = lib.allUnique (lib.mapAttrsToList (_: c: c.tokenHash) a.screenMcp.clients);
            message = "Two clients in ${at}.screenMcp.clients have the same tokenHash, so a token would not name one client.";
          }
          {
            assertion = !a.chat.enable;
            message = "${at}: screenMcp and chat each run the service puppetroid-${name}, so enable one of them.";
          }
        ]
      ) adapters
    );

    users.users = lib.mapAttrs' (
      _: a:
      lib.nameValuePair a.user {
        isSystemUser = true;
        group = a.user;
      }
    ) adapters;
    users.groups = lib.mapAttrs' (_: a: lib.nameValuePair a.user { }) adapters;

    systemd.services = lib.mapAttrs' (
      name: a:
      lib.nameValuePair "puppetroid-${name}" {
        description = "puppetroid ${name} MCP adapter";
        wantedBy = [ "multi-user.target" ];
        requires = [ "puppetroid.service" ];
        after = [
          "puppetroid.service"
          "network.target"
        ];
        serviceConfig = {
          ExecStart = utils.escapeSystemdExecArgs (
            [
              (lib.getExe cfg.package)
              "adapter-mcp"
              name
              "--listen"
              a.screenMcp.listen
            ]
            ++ lib.concatLists (
              lib.mapAttrsToList (client: c: [
                "--client"
                "${client}=${c.tokenHash}"
              ]) a.screenMcp.clients
            )
          );
          User = a.user;
          Group = a.user;
          UMask = "0077";
          Restart = "on-failure";
          RestartSec = 5;
        }
        // import ./sandbox.nix;
      }
    ) adapters;
  };
}
