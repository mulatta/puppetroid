{
  config,
  lib,
  pkgs,
  utils,
  ...
}:
let
  inherit (lib) mkOption types;
  cfg = config.puppetroid;
  adapters = lib.filterAttrs (_: a: a.chat.enable) cfg.adapters;

  program = name: a: lib.getExe' a.package "puppetroid-${name}";

  cliSocket = name: "/run/puppetroid-${name}/cli.sock";

  sandbox = {
    CapabilityBoundingSet = "";
    LockPersonality = true;
    MemoryDenyWriteExecute = true;
    NoNewPrivileges = true;
    PrivateDevices = true;
    PrivateTmp = true;
    ProcSubset = "pid";
    ProtectClock = true;
    ProtectControlGroups = true;
    ProtectHome = true;
    ProtectHostname = true;
    ProtectKernelLogs = true;
    ProtectKernelModules = true;
    ProtectKernelTunables = true;
    ProtectProc = "invisible";
    ProtectSystem = "strict";
    RemoveIPC = true;
    RestrictAddressFamilies = [
      "AF_UNIX"
      "AF_INET"
      "AF_INET6"
    ];
    RestrictNamespaces = true;
    RestrictRealtime = true;
    RestrictSUIDSGID = true;
    SystemCallArchitectures = "native";
    SystemCallFilter = [
      "@system-service"
      "~@privileged"
      "~@resources"
    ];
  };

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
  options.puppetroid.adapters = mkOption {
    type = types.attrsOf (
      types.submodule (
        { name, ... }:
        {
          imports = [ (lib.mkRenamedOptionModule [ "conversation" ] [ "chat" ]) ];

          options.warnings = mkOption {
            type = types.listOf types.str;
            default = [ ];
            internal = true;
          };

          options.chat = {
            enable = lib.mkEnableOption ''
              the adapter as a chat adapter: the module runs
              `puppetroid-${name} serve` from {option}`package` as the service
              `puppetroid-${name}`, makes its user, and puts a command of the
              same name on the PATH that runs the program as that user
            '';
            listen = mkOption {
              type = types.strMatching ".+:[0-9]+";
              default = "127.0.0.1:7441";
              example = "10.0.0.1:7441";
              description = ''
                The address and port of the API, as `HOST:PORT`. The API has no
                TLS, so use an address that only the clients reach. The module
                opens no firewall port.
              '';
            };
            replyLifetime = mkOption {
              type = types.ints.positive;
              default = 600;
              description = ''
                The seconds that a queued reply may wait. A reply that the
                adapter could not hand to the phone within that time is not
                sent. It ends as `failed` with the reason `expired`.
              '';
            };
            maxFileBytes = mkOption {
              type = types.ints.positive;
              default = 20971520;
              description = ''
                The bytes of the largest received file that the adapter keeps.
                A message with a larger one is stored without it and says
                `too_large`. The device's `media.maxFileBytes` applies first.
              '';
            };
            maxTotalBytes = mkOption {
              type = types.ints.positive;
              default = 104857600;
              description = ''
                The bytes of received files that the adapter keeps in all, in
                `files` under its state directory. Over this total the oldest
                files go, and their messages say `evicted`.
              '';
            };
            clients = mkOption {
              type = types.attrsOf (
                types.submodule {
                  options.tokenHash = mkOption {
                    type = types.strMatching "sha256:[0-9a-f]{64}";
                    example = "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08";
                    description = ''
                      The SHA-256 hash of the client's bearer token. The token
                      stays out of the configuration, and its hash may be public
                      when the token has 256 random bits:

                      ```sh
                      token=$(openssl rand -hex 32)
                      printf 'sha256:%s\n' "$(printf %s "$token" | sha256sum | cut -d ' ' -f 1)"
                      ```
                    '';
                  };
                }
              );
              default = { };
              description = ''
                The clients of the API, by name. A client is served only the
                chats that `puppetroid-${name} chats client <chat-id> <client>`
                gave it on this machine. A name starts with a lower-case letter
                and has up to 32 lower-case letters, digits and hyphens.
              '';
            };
          };
        }
      )
    );
  };

  config = lib.mkMerge [
    {
      warnings = lib.concatLists (
        lib.mapAttrsToList (name: a: map (w: "puppetroid.adapters.${name}: ${w}") a.warnings) cfg.adapters
      );
    }
    (lib.mkIf (cfg.enable && adapters != { }) {
      assertions = lib.concatLists (
        lib.mapAttrsToList (
          name: a:
          let
            at = "puppetroid.adapters.${name}";
          in
          [
            {
              assertion = a.package != null;
              message = "${at}.package: a chat adapter runs puppetroid-${name} from its package.";
            }
            {
              assertion = a.chat.maxFileBytes <= a.chat.maxTotalBytes;
              message = "${at}.chat.maxFileBytes is above maxTotalBytes, so the adapter would not start.";
            }
            {
              assertion = a.chat.clients != { };
              message = "${at}.chat.clients is empty, so the adapter would not start.";
            }
            {
              assertion = lib.all (client: builtins.match "[a-z][a-z0-9-]{0,31}" client != null) (
                lib.attrNames a.chat.clients
              );
              message = "A name in ${at}.chat.clients does not start with a lower-case letter and go on with up to 31 lower-case letters, digits and hyphens.";
            }
            {
              assertion = lib.allUnique (lib.mapAttrsToList (_: c: c.tokenHash) a.chat.clients);
              message = "Two clients in ${at}.chat.clients have the same tokenHash, so a token would not name one client.";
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

      environment.systemPackages = lib.mapAttrsToList cli adapters;

      systemd.services =
        lib.mapAttrs' (
          name: a:
          lib.nameValuePair "puppetroid-${name}" {
            description = "puppetroid ${name} adapter";
            wantedBy = [ "multi-user.target" ];
            requires = [ "puppetroid.service" ];
            after = [
              "puppetroid.service"
              "network.target"
            ];
            serviceConfig = {
              ExecStart = utils.escapeSystemdExecArgs (
                [
                  (program name a)
                  "serve"
                  "--listen"
                  a.chat.listen
                ]
                ++ lib.concatLists (
                  lib.mapAttrsToList (client: c: [
                    "--client"
                    "${client}=${c.tokenHash}"
                  ]) a.chat.clients
                )
                ++ [
                  "--reply-lifetime"
                  (toString a.chat.replyLifetime)
                  "--max-file-bytes"
                  (toString a.chat.maxFileBytes)
                  "--max-total-bytes"
                  (toString a.chat.maxTotalBytes)
                ]
              );
              User = a.user;
              Group = a.user;
              StateDirectory = "puppetroid-${name}";
              StateDirectoryMode = "0700";
              UMask = "0077";
              Restart = "on-failure";
              RestartSec = 5;
            }
            // sandbox;
          }
        ) adapters
        // lib.optionalAttrs (cfg.operators != [ ]) (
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
    })
  ];
}
