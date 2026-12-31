{
  config,
  lib,
  utils,
  ...
}:
let
  inherit (lib) mkOption types;
  cfg = config.puppetroid;
  adapters = lib.filterAttrs (_: a: a.chat.enable) cfg.adapters;

  program = name: a: lib.getExe' a.package "puppetroid-${name}";

  checkClients = import ./clients.nix { inherit lib; };

  selectorStep = import ../selector-step.nix { inherit lib; };

  given = lib.filterAttrs (_: value: value != null);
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
              `bin/puppetroid-${name} serve` from {option}`package` as the service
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
                sent. It ends as `failed` with the reason `expired`. For a
                reply in several pieces, the time of each later piece counts
                from the send of the piece before it.
              '';
            };
            sendsPerMinute = mkOption {
              type = types.nullOr (types.ints.between 1 60000);
              default = null;
              example = 20;
              description = ''
                At most how many messages the service sends in a minute, for
                all chats and all clients together, the operator's `send`
                included. With `null`, the service has no limit. The phone
                takes one message at a time, so the pace is what the phone
                and the app take. The adapter knows no limit of the app. A
                host that wants to slow the service sets a number from 1 to
                60000, as `serve --sends-per-minute` takes it. A reply of a
                client that waits longer than {option}`chat.replyLifetime`
                is not sent. With a number, the service sends at most
                that many messages in any 60 seconds, so of the replies that
                start to wait at the same moment no more than that are sent
                for each minute of {option}`chat.replyLifetime` that has
                begun. A later piece of a reply in several
                pieces starts to wait when the piece before it is sent, so
                the number does not bound one reply. An item of the
                operator's `send` does not read
                {option}`chat.replyLifetime`. It always waits up to 600
                seconds.
              '';
            };
            maxFileBytes = mkOption {
              type = types.ints.positive;
              default = 20971520;
              description = ''
                The bytes of the largest received file that the adapter keeps.
                A message with a larger one is stored without it and says
                `too_large`. The device's `media.maxFileBytes` applies first.
                A value above {option}`chat.maxTotalBytes` fails evaluation.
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
            sentFileShown = mkOption {
              type = types.listOf selectorStep;
              default = [ ];
              example = [ { res_id = "com.example.messenger:id/sent_file"; } ];
              description = ''
                The nodes that the app shows in a conversation for a file that
                the phone just sent, each as one step of a selector. The
                adapter tells a file as `executed` when the app has read it to
                its end and one of these nodes is on the screen, and otherwise
                as `unknown`. With `[ ]`, the default, clients can send no
                files. Each file brings the app to the front and opens the
                conversation, so a host turns that on itself, and without a
                node no file could be told as sent. A node that the app also
                shows for an older file can stand for a file that the app read
                and did not send. The adapter shares to the app of the grant
                `share` in {option}`grants`, and evaluation fails without it.
                `nixosModules.kakaotalk` sets that grant itself. The adapter of
                `nixosModules.sms` takes no files, and does not start with a
                node. See
                [An app that takes files](../design/chat.md#an-app-that-takes-files).
              '';
            };
            clients = mkOption {
              type = types.attrsOf (
                types.submodule {
                  options.read = mkOption {
                    type = types.enum [
                      "listed"
                      "any"
                    ];
                    default = "listed";
                    description = ''
                      Which chats the client reads. With `listed`, those that
                      `chats allow <chat-id>` gave it. With `any`, every chat
                      that `chats deny` did not close, also one that a stranger
                      begins, from its first message on. The client is served
                      nothing that the service stored before it first started
                      with `any`.
                      Messages can hold codes to sign in and the business of
                      other people, so give `any` only to a client that may see
                      all of it.
                    '';
                  };
                  options.send = mkOption {
                    type = types.enum [
                      "none"
                      "listed"
                      "any"
                    ];
                    description = ''
                      Where the client may send. With `none`, nowhere: the
                      client only reads, whatever `chats allow` said, and its
                      replies are refused also in a chat where it answered
                      before. With `listed`, in each chat where
                      `chats allow <chat-id> --send` named it as the client that
                      answers. With `any`, in every chat that it reads, also
                      where another client answers. That client goes on
                      answering, and the adapter does not tell it of the
                      message. See
                      [Two clients that send to one chat](../design/chat.md#two-clients-that-send-to-one-chat).
                      The option has no default, so evaluation fails with the
                      client's name until the host states it. A message can
                      carry instructions from a stranger, and a program that
                      follows them must not answer unless the host says so.
                    '';
                  };
                  options.tokenHash = mkOption {
                    type = types.strMatching "sha256:[0-9a-f]{64}";
                    example = "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08";
                    description = ''
                      The SHA-256 hash of the client's bearer token, as
                      `sha256:<hex>`. Two clients do not share a hash, or
                      evaluation fails. The token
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
                chats that `puppetroid-${name} chats allow <chat-id>` gave it on
                this machine, with `--send` or `--read`, unless its `read` is
                `any`. At least one
                client is declared, and a name matches `[a-z][a-z0-9-]{0,31}`,
                or evaluation fails.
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
              assertion = a.chat.maxFileBytes <= a.chat.maxTotalBytes;
              message = "${at}.chat.maxFileBytes is above maxTotalBytes, so the adapter would not start.";
            }
            {
              assertion = a.chat.sentFileShown != [ ] -> a.grants ? share;
              message = "${at}.chat.sentFileShown: the adapter shares a file to the app of grants.share, which is not set.";
            }
            {
              assertion = lib.all (node: given (removeAttrs node [ "index" ]) != { }) a.chat.sentFileShown;
              message = "${at}.chat.sentFileShown: a node needs a text, a desc, a res_id or a class.";
            }
          ]
          ++ checkClients "${at}.chat" a.chat.clients
        ) adapters
      );

      systemd.services = lib.mapAttrs' (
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
                  "--read"
                  "${client}=${c.read}"
                  "--send"
                  "${client}=${c.send}"
                ]) a.chat.clients
              )
              ++ [
                "--reply-lifetime"
                (toString a.chat.replyLifetime)
                "--max-file-bytes"
                (toString a.chat.maxFileBytes)
                "--max-total-bytes"
                (toString a.chat.maxTotalBytes)
                "--max-sent-file-bytes"
                (toString cfg.devices.${a.device}.share.maxBytes)
              ]
              ++ lib.concatMap (node: [
                "--sent-file-shown"
                (builtins.toJSON (given node))
              ]) a.chat.sentFileShown
              ++ lib.optionals (a.chat.sendsPerMinute != null) [
                "--sends-per-minute"
                (toString a.chat.sendsPerMinute)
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
          // import ../sandbox.nix;
        }
      ) adapters;
    })
  ];
}
