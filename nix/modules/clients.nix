{
  config,
  lib,
  ...
}:
let
  inherit (lib) mkOption types;
  cfg = config.puppetroid;
  checkClients = import ./adapters/clients.nix { inherit lib; };
  packageName = import ./package-name.nix { inherit lib; };

  power =
    what: note:
    mkOption {
      type = types.bool;
      default = false;
      description = ''
        Whether the client may ${what}. ${note}
      '';
    };
in
{
  options.puppetroid.clients = mkOption {
    type = types.attrsOf (
      types.submodule {
        options = {
          tokenHash = mkOption {
            type = types.strMatching "sha256:[0-9a-f]{64}";
            example = "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08";
            description = ''
              The SHA-256 hash of the client's token, made as for
              {option}`puppetroid.adapters.<name>.chat.clients`. A token does
              not end by itself. Another hash, or a config without the client,
              ends it at the next reload, closes its connections, and refuses its
              ops that wait. Two clients do not share a hash, or evaluation
              fails.
            '';
          };
          device = mkOption {
            type = types.str;
            description = ''
              The phone of the client. Each request runs on it, and a request
              that names another phone is refused. Two phones need two clients.
              It names a device that this machine declares, or evaluation
              fails.
            '';
          };
          apps = mkOption {
            type = types.nullOr (types.either (types.enum [ "all" ]) (types.listOf packageName));
            default = null;
            defaultText = lib.literalMD "none, and evaluation fails until it is set";
            example = [ "com.example.shop" ];
            description = ''
              The packages of the apps that the client may open, read and act
              on, `"all"` for the whole screen, or `[ ]` for a client that only
              has other rights. The host has to choose, because a client with
              the whole screen can read and write in every messenger. The
              owner holds the client to the list as it holds an adapter, see
              [The apps of an adapter](../design/screen.md#the-apps-of-an-adapter).
              Each app of the list adds `apps.<package>.state = "installed"`
              to {option}`device`, and `"all"` adds `screen = true`.
            '';
          };
          capture = mkOption {
            type = types.either (types.enum [ "all" ]) (types.listOf packageName);
            default = [ ];
            example = [ "com.example.map" ];
            description = ''
              The packages of the apps that the client may take a picture of
              and tap by a point of that picture. `"all"` is every app that
              {option}`apps` lets it use. A picture shows more than the nodes.
              An app that {option}`apps` lacks fails evaluation. See
              [A picture of the screen](../design/screen.md#a-picture-of-the-screen).
            '';
          };
          readOnly = mkOption {
            type = types.bool;
            default = false;
            description = ''
              Whether the client may only look. It then starts no app, and it
              taps, types, swipes, scrolls and presses nothing.
            '';
          };
          take = power "take the phone from another party" ''
            It then cuts off what runs, and nobody else gets the phone until
            the client gives it back or does nothing on it for 5 minutes. See
            [A person takes the phone](../design/write-turn.md#a-person-takes-the-phone).
          '';
          shell = power "run a command in the phone's shell with `device.shell`" ''
            No list of {option}`apps` binds a command, so this right reaches
            everything that the shell user of the phone does.
          '';
          configure = power "compare the phone with its declaration and run reconcile" "It opens `device.observe`, `device.plan` and `device.reconcile`.";
          audit = power "read the audit of its phone" ''
            The audit holds what every other party saw on that phone, typed
            and ran, with its pictures and outputs. This right also opens
            `access.list`, the rights of each party of that phone.
          '';
          services = power "run the commands of a service, such as `chats allow`" ''
            It reaches each service that the module runs for its phone, and
            no setting of {option}`puppetroid.operators` is needed. See
            [The commands of a service](../design/owner.md#the-commands-of-a-service).
          '';
        };
      }
    );
    default = { };
    example = lib.literalExpression ''
      {
        agent = {
          device = "phone";
          tokenHash = "sha256:9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08";
          apps = [ "com.example.shop" ];
        };
      }
    '';
    description = ''
      The persons and agents that work on a phone with a token, by name. The
      owner holds each to its rights, see
      [The client socket](../design/owner.md#the-client-socket). They come in
      through {option}`puppetroid.gateway`. A name matches `[a-z][a-z0-9-]{0,31}`, or evaluation
      fails.
    '';
  };

  config = lib.mkIf cfg.enable {
    assertions =
      lib.optionals (cfg.clients != { }) (checkClients "puppetroid" cfg.clients)
      ++ lib.concatLists (
        lib.mapAttrsToList (
          name: c:
          let
            beyond = lib.optionals (lib.isList c.apps && lib.isList c.capture) (
              lib.subtractLists c.apps c.capture
            );
          in
          [
            {
              assertion = c.apps != null;
              message = "puppetroid.clients.${name}.apps is not set. List the packages that the client may use, such as [ \"com.example.shop\" ], or write \"all\" to give it every app of the phone, the settings and each messenger included.";
            }
            {
              assertion = beyond == [ ];
              message = "puppetroid.clients.${name}.capture: ${lib.concatStringsSep ", " beyond} is not in apps, so the client may not use it. Add it there, or remove it here.";
            }
            {
              assertion = c.apps != [ ] || c.take || c.shell || c.configure || c.audit || c.services;
              message = "puppetroid.clients.${name}: apps is empty and no other right is set, so the client could do nothing.";
            }
          ]
        ) cfg.clients
      );

    users.users.puppetroid-gateway = {
      isSystemUser = true;
      group = "puppetroid-gateway";
    };
    users.groups.puppetroid-gateway = { };
  };
}
