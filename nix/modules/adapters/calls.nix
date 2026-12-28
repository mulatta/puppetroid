{
  config,
  lib,
  utils,
  ...
}:
let
  inherit (lib) mkOption types;
  cfg = config.puppetroid;
  adapters = lib.filterAttrs (_: a: a.calls.enable) cfg.adapters;

  checkClients = import ./clients.nix { inherit lib; };
in
{
  options.puppetroid.adapters = mkOption {
    type = types.attrsOf (
      types.submodule (
        { name, ... }:
        {
          options.calls = {
            enable = lib.mkEnableOption ''
              the adapter as
              [the call service](../guide/call-service.md#declaring-it): the
              module runs `bin/puppetroid-${name} serve` from {option}`package`
              as the service `puppetroid-${name}`, makes its user, and puts a
              command of the same name on the PATH that runs the program as
              that user. The service has a state directory of its own and the
              sandbox of a chat adapter. Clients get the calls of each number
              that `puppetroid-${name} allow <number>` allowed on this
              machine, and {option}`calls.others` says what happens to the
              rest. It needs the claim `calls` in {option}`claims`, and an
              adapter sets one of {option}`chat`, {option}`screenMcp` and
              {option}`calls`, or evaluation fails
            '';
            listen = mkOption {
              type = types.strMatching ".+:[0-9]+";
              default = "127.0.0.1:7443";
              example = "10.0.0.1:7443";
              description = ''
                The address and port of the API, as `HOST:PORT`. The API has no
                TLS, and it carries tokens and the voices of a call, so the
                network has to encrypt. Use an address that only the clients
                reach. The module opens no firewall port.
              '';
            };
            longestCall = mkOption {
              type = types.ints.positive;
              default = 200;
              description = ''
                The seconds after its answer at which the service ends a call.
                It cuts off whatever is said then. The voice program says its
                goodbye at least 15 seconds before, so for a longer talk raise
                this along with `end.seconds` of the brief.
                For a call that a client took, {option}`calls.longestTaken` is
                the limit when it is longer.
              '';
            };
            longestTaken = mkOption {
              type = types.ints.positive;
              default = 3600;
              description = ''
                The seconds after its answer at which the service ends a call
                that a client took from another one. It counts from the answer
                and not from the take, so a later take adds nothing. A value
                below {option}`calls.longestCall` has no effect, because a take
                shortens no call. It matters only when a client has
                {option}`calls.clients.<name>.take`.
              '';
            };
            country = mkOption {
              type = types.nullOr (types.strMatching "\\+[1-9][0-9]{0,3}");
              default = null;
              example = "+82";
              description = ''
                The calling code of the country whose numbers the phone shows
                in the national form. The service puts it in place of
                {option}`calls.nationalPrefix` before it looks the number up.
                With `null`, a call that shows such a number reaches no client.
                It is also the one country whose numbers a client with
                {option}`calls.clients.<name>.dial` may call.
                See [Numbers](../guide/call-service.md#numbers).
              '';
            };
            nationalPrefix = mkOption {
              type = types.nullOr (types.strMatching "[0-9]{0,3}");
              default = null;
              example = "1";
              description = ''
                The digits that a number of {option}`calls.country` starts
                with in the national form, in place of the country code. The
                service takes them off a number that has no `+`, and puts
                {option}`calls.country` there. With `""`, the country has no
                such digits, and the service gives the country code to no
                number. With `null`, the service uses `0` for the 102 calling
                codes of which it knows that their numbers have it, and `""`
                for each other one. A value that is not 0 to 3 digits fails
                evaluation, and so does a value without
                {option}`calls.country`.
                See [Numbers](../guide/call-service.md#numbers).
              '';
            };
            dialsPerDay = mkOption {
              type = types.ints.unsigned;
              default = 20;
              description = ''
                The most calls that the clients together place in 24 hours. A
                dial that failed does not count. It matters only when a client
                has {option}`calls.clients.<name>.dial`.
              '';
            };
            neverDial = mkOption {
              type = types.listOf (types.strMatching "\\+[1-9][0-9]{0,14}");
              default = [ ];
              example = [ "+8260" ];
              description = ''
                How the numbers start that no client dials: a `+`, the country
                code and the digits after it, without
                {option}`calls.nationalPrefix`. With `+8260`, no client dials
                060 in South Korea. A number that starts with an entry is
                refused for each
                client with {option}`calls.clients.<name>.dial`, also when
                `allow` allowed it. The list is empty by default, so the service
                keeps no number of {option}`calls.country` from a client by
                itself. An entry that is not a `+` and 1 to 15 digits fails
                evaluation, and the service does not start with an entry that
                keeps a `0` that no number has after its calling code, such as
                `+82060`. See
                [Placing a call](../guide/call-service.md#placing-a-call).
              '';
            };
            keepRecordings = mkOption {
              type = types.ints.positive;
              default = 30;
              description = ''
                The days after its end at which the service deletes a recording
                of a call, its file and its row. The hashes of the recording
                stay in the owner's audit for as long as the audit keeps its
                records. See [Recordings](../guide/call-service.md#recordings).
              '';
            };
            others = mkOption {
              type = types.enum [
                "ring"
                "decline"
                "serve"
              ];
              default = "ring";
              description = ''
                What happens to a call whose number is neither allowed nor
                blocked, is hidden, or cannot be read as a number. With `ring`,
                it rings on and no client sees it. With `decline`, the service
                declines it as soon as it hears of it, so nobody can reach a
                person at the phone without being on the list, emergency
                services that call back included. With `serve`, each client sees
                it with `stranger` as its `caller` and may answer it. The call
                of a blocked number is declined with each of the three.
                `decline` and `serve` need {option}`calls.country`, or
                evaluation fails. See
                [Calls of others](../guide/call-service.md#calls-of-others).
              '';
            };
            clients = mkOption {
              type = types.attrsOf (
                types.submodule {
                  options = {
                    tokenHash = mkOption {
                      type = types.strMatching "sha256:[0-9a-f]{64}";
                      example = "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08";
                      description = ''
                        The SHA-256 hash of the client's bearer token, made as for
                        {option}`chat.clients`, as
                        [the chat API](../design/chat.md#api) has it. Two clients
                        do not share a hash, or evaluation fails.
                      '';
                    };
                    take = mkOption {
                      type = types.bool;
                      default = false;
                      description = ''
                        Whether this client may take a call from the client that
                        holds it, while the other party stays connected. It may
                        take each call that a client answered, also from a client
                        that has the same right. See
                        [Taking a call over](../guide/call-service.md#taking-a-call-over).
                      '';
                    };
                    record = mkOption {
                      type = types.enum [
                        "sent"
                        "both"
                        "off"
                      ];
                      default = "sent";
                      description = ''
                        What the service records of a call while this client
                        holds it. With `sent`, the audio that the client sent,
                        as the other party got it. With `both`, also the audio
                        of the other party, as the second channel of the same
                        file. With `off`, nothing. The files are FLAC, stay in
                        the state directory of the service for
                        {option}`calls.keepRecordings` days, and leave it only
                        through `puppetroid-<name> recordings export`. No route
                        of the API serves one. Recording both sides of a call
                        can need the consent of the other party, depending on
                        where the call takes place.
                        See [Recordings](../guide/call-service.md#recordings).
                      '';
                    };
                    dial = mkOption {
                      type = types.enum [
                        "none"
                        "listed"
                        "any"
                      ];
                      default = "none";
                      description = ''
                        Whether this client may place calls. With `listed`, it
                        calls each number that `allow` allowed, when it is one of
                        {option}`calls.country` or has no country code. With
                        `any`, it calls each number of {option}`calls.country`
                        that is not blocked. Neither calls a number that
                        {option}`calls.neverDial` names. A value other than
                        `none` needs {option}`calls.country`, or evaluation
                        fails, and the device needs
                        {option}`puppetroid.devices.<name>.dial.enable`.
                        See [Placing a call](../guide/call-service.md#placing-a-call).
                      '';
                    };
                  };
                }
              );
              default = { };
              description = ''
                The clients of the API, by name. Each one sees the calls of the
                allowed numbers, and with {option}`calls.others` set to `serve`
                those of strangers, and may answer them. The one that answers a call
                has it alone, until a client with
                {option}`calls.clients.<name>.take` takes it. At least one client is declared, and a name
                matches `[a-z][a-z0-9-]{0,31}`, or evaluation fails.
              '';
            };
          };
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
            assertion = lib.elem "calls" a.claims;
            message = "${at}.calls: the service answers and ends calls, so the adapter needs claims = [ \"calls\" ].";
          }
          {
            assertion = !a.chat.enable && !a.screenMcp.enable;
            message = "${at}: calls runs the service puppetroid-${name}, as chat and screenMcp do, so enable one of them.";
          }
          {
            assertion = a.calls.others == "decline" -> a.calls.country != null;
            message = "${at}.calls: others = \"decline\" would decline an allowed number that the phone shows in the national form, so set country, such as \"+82\".";
          }
          {
            assertion =
              lib.any (c: c.dial != "none") (lib.attrValues a.calls.clients) -> a.calls.country != null;
            message = "${at}.calls: a client with dial calls only numbers of one country, so set country, such as \"+82\".";
          }
          {
            assertion = a.calls.nationalPrefix != null -> a.calls.country != null;
            message = "${at}.calls: nationalPrefix is the prefix of the numbers of one country, so set country, such as \"+82\".";
          }
          {
            assertion = a.calls.others == "serve" -> a.calls.country != null;
            message = "${at}.calls: others = \"serve\" would show clients the call of a blocked number that the phone shows in the national form, so set country, such as \"+82\".";
          }
        ]
        ++ checkClients "${at}.calls" a.calls.clients
      ) adapters
    );

    systemd.services = lib.mapAttrs' (
      name: a:
      lib.nameValuePair "puppetroid-${name}" {
        description = "puppetroid ${name} call service";
        wantedBy = [ "multi-user.target" ];
        requires = [ "puppetroid.service" ];
        after = [
          "puppetroid.service"
          "network.target"
        ];
        serviceConfig = {
          ExecStart = utils.escapeSystemdExecArgs (
            [
              (lib.getExe' a.package "puppetroid-${name}")
              "serve"
              "--listen"
              a.calls.listen
              "--longest-call"
              (toString a.calls.longestCall)
              "--longest-taken"
              (toString a.calls.longestTaken)
              "--dials-per-day"
              (toString a.calls.dialsPerDay)
              "--keep-recordings"
              (toString a.calls.keepRecordings)
            ]
            ++ lib.optionals (a.calls.country != null) [
              "--country"
              a.calls.country
            ]
            ++ lib.optionals (a.calls.nationalPrefix != null) [
              "--national-prefix"
              a.calls.nationalPrefix
            ]
            ++ lib.optionals (a.calls.others != "ring") [
              "--others"
              a.calls.others
            ]
            ++ lib.concatMap (start: [
              "--never-dial"
              start
            ]) a.calls.neverDial
            ++ lib.concatLists (
              lib.mapAttrsToList (
                client: c:
                [
                  "--client"
                  "${client}=${c.tokenHash}"
                ]
                ++ lib.optionals c.take [
                  "--take"
                  client
                ]
                ++ lib.optionals (c.dial != "none") [
                  "--dial"
                  "${client}=${c.dial}"
                ]
                ++ lib.optionals (c.record != "sent") [
                  "--record"
                  "${client}=${c.record}"
                ]
              ) a.calls.clients
            )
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
  };
}
