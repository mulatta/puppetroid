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
  checkClients = import ./clients.nix { inherit lib; };
  packageName = import ../package-name.nix { inherit lib; };
  beyond =
    a:
    lib.optionals (lib.isList a.screenMcp.apps && lib.isList a.screenMcp.capture) (
      lib.subtractLists a.screenMcp.apps a.screenMcp.capture
    );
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
              `puppetroid adapter-mcp ${name}` from the puppetroid package as
              the service `puppetroid-${name}`, and makes its user. An agent
              reads and drives the {option}`screenMcp.apps` through its tools
              without a lease, and keeps the screen between two calls, see
              {option}`puppetroid.devices.<name>.holdIdle`. It and
              {option}`chat.enable` both name that service, so one adapter
              that sets both fails evaluation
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
            apps = mkOption {
              type = types.nullOr (types.either (types.enum [ "all" ]) (types.listOf packageName));
              default = null;
              defaultText = lib.literalMD "none, and evaluation fails until it is set";
              example = [ "com.example.shop" ];
              description = ''
                The packages of the apps that the agent may open, read and act
                on, or `"all"` for the whole screen. The host has to choose,
                because an agent with the whole screen can read and write in a
                messenger whose chats another adapter keeps from it. So
                evaluation fails while this is not set or is an empty list. The
                settings, the launcher, the notification shade and a permission dialog
                are apps too. While an app is in front that the list lacks, the
                agent can go home or open an app of the list, and it is not
                told which app that is. The owner holds the adapter to the
                list, see
                [The apps of an adapter](../design/screen.md#the-apps-of-an-adapter),
                which also says what a list does not stop. Each app of the list
                adds `apps.<package>.state = "installed"` to
                {option}`requires`, and `"all"` adds `screen = true`. The list
                holds for every client. Two lists need two adapters.
              '';
            };
            capture = mkOption {
              type = types.either (types.enum [ "all" ]) (types.listOf packageName);
              default = [ ];
              example = [ "com.example.map" ];
              description = ''
                The packages of the apps that the agent may take a picture of
                and tap by a point of that picture, for an app that draws its
                content without nodes, such as a map. `"all"` is every app
                that {option}`screenMcp.apps` lets the agent use. None by
                default, whatever {option}`screenMcp.apps` holds,
                because a picture shows more than the nodes and goes to the
                provider of the agent's model. A notification that covers the
                app is in the picture too. An app that
                {option}`screenMcp.apps` lacks fails evaluation. See
                [A picture of the screen](../design/screen.md#a-picture-of-the-screen).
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
                      {option}`chat.clients`. Two clients do not share a hash,
                      or evaluation fails.
                    '';
                  };
                }
              );
              default = { };
              description = ''
                The clients of the endpoint, by name. The adapter keeps the refs
                and the screens it showed for each client. Several conversations
                may share a client: each write names a screen that its own
                conversation got. At least one client is declared, and a name
                matches `[a-z][a-z0-9-]{0,31}`, or evaluation fails.
              '';
            };
          };
          config.requires =
            let
              inherit (config.screenMcp) enable apps;
            in
            lib.mkIf (enable && apps != null) (
              if apps == "all" then
                { screen = true; }
              else
                {
                  apps = lib.genAttrs apps (_: {
                    state = "installed";
                  });
                }
            );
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
            assertion = a.screenMcp.apps != null;
            message = "${at}.screenMcp.apps is not set. List the packages that the agent may use, such as [ \"com.example.shop\" ], or write \"all\" to give it every app of the phone, the settings and each messenger included.";
          }
          {
            assertion = a.screenMcp.apps != [ ];
            message = "${at}.screenMcp.apps is empty, so the agent could open nothing. List the packages that it may use, or write \"all\".";
          }
          {
            assertion = beyond a == [ ];
            message = "${at}.screenMcp.capture: ${lib.concatStringsSep ", " (beyond a)} is not in screenMcp.apps, so the agent may not use it. Add it there, or remove it here.";
          }
          {
            assertion = !a.chat.enable;
            message = "${at}: screenMcp and chat each run the service puppetroid-${name}, so enable one of them.";
          }
        ]
        ++ checkClients "${at}.screenMcp" a.screenMcp.clients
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
        // import ../sandbox.nix;
      }
    ) adapters;
  };
}
