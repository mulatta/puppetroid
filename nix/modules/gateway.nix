{
  config,
  lib,
  utils,
  ...
}:
let
  inherit (lib) mkOption types;
  cfg = config.puppetroid;
  gone = lib.filterAttrs (_: a: a.screenMcp.enable or false) cfg.adapters;

  pretty = lib.generators.toPretty { multiline = false; };
  once = list: x: lib.count (y: y == x) list == 1;

  agents = lib.concatLists (
    lib.mapAttrsToList (
      adapter: a:
      lib.mapAttrsToList (client: c: {
        inherit adapter client;
        settings = {
          inherit (a) device;
          inherit (c) tokenHash;
        }
        // lib.filterAttrs (
          right: _:
          lib.elem right [
            "apps"
            "capture"
          ]
        ) a.screenMcp;
      }) a.screenMcp.clients
    ) gone
  );
  clients = map (
    a:
    a
    // {
      name =
        if once (lib.attrNames cfg.clients ++ map (b: b.client) agents) a.client then
          a.client
        else
          "${a.adapter}-${a.client}";
    }
  ) agents;
  names = lib.attrNames cfg.clients ++ map (c: c.name) clients;
  tokens = map (c: c.tokenHash) (lib.attrValues cfg.clients ++ map (a: a.settings) agents);

  sorted = lib.partition (
    c: c.name == c.client || once names c.name && builtins.match "[a-z][a-z0-9-]{0,31}" c.name != null
  ) clients;
  unnamed = sorted.wrong;
  shared = lib.filter (c: !once tokens c.settings.tokenHash) clients;
  ready = lib.filter (c: once tokens c.settings.tokenHash) sorted.right;

  written =
    c:
    lib.concatLines (
      lib.mapAttrsToList (
        setting: value:
        "  puppetroid.clients.${lib.strings.escapeNixIdentifier c.name}.${setting} = ${pretty value};"
      ) c.settings
    );
  listed = lib.concatMapStringsSep ", " (c: "${c.client} of ${c.adapter}");

  addresses = lib.unique (lib.mapAttrsToList (_: a: a.screenMcp.listen or cfg.gateway.listen) gone);
in
{
  options.puppetroid.gateway = {
    enable = lib.mkEnableOption ''
      the gateway, which opens the one network port of
      {option}`puppetroid.clients` and passes each request with its token to
      the owner. It serves [the screen tools over MCP](mcp.md) at `/mcp` and
      [the ops of the owner](gateway-api.md) at `/v1/ops`. The module runs
      `puppetroid-owner gateway` as the service `puppetroid-gateway`, as a user of its own
      that no other service shares. See [The gateway](../design/gateway.md)
    '';
    listen = mkOption {
      type = types.strMatching ".+:[0-9]+";
      default = "127.0.0.1:7442";
      example = "10.0.0.1:7442";
      description = ''
        The address and port of the gateway, as `HOST:PORT`. It has no TLS, so
        use an address that only the clients reach, such as one of a VPN. The
        module opens no firewall port.
      '';
    };
  };

  options.puppetroid.adapters = mkOption {
    type = types.attrsOf (
      types.submodule {
        options.screenMcp = mkOption {
          type = types.nullOr (types.attrsOf types.anything);
          default = null;
          visible = false;
        };
      }
    );
  };

  config = lib.mkIf cfg.enable {
    assertions = lib.optional (gone != { }) {
      assertion = false;
      message = ''
        puppetroid.adapters.<name>.screenMcp is gone. An agent is a client with a token now, and the gateway serves MCP to it. Remove the adapters ${lib.concatStringsSep ", " (lib.attrNames gone)}, move what they set in requires to puppetroid.devices.<name>, and write this:

          puppetroid.gateway.enable = true;
          puppetroid.gateway.listen = ${pretty (lib.head addresses)};
        ${lib.concatMapStrings written ready}
      ''
      + lib.concatStringsSep " " (
        lib.optional (ready != [ ]) "The tokens of these clients stay as they are."
        ++
          lib.optional (unnamed != [ ])
            "No lines are here for ${listed unnamed}, because another client has the same name, and the name with the adapter's before it is taken too or is not one of up to 32 lower-case letters, digits and hyphens. Choose a name for each, and write its device, apps, capture and tokenHash under it."
        ++
          lib.optional (shared != [ ])
            "No lines are here for ${listed shared}, because another client has the same token, and the owner knows a client by its token alone. Choose which one keeps the token, make a new one for each of the others, and write the device, apps, capture and tokenHash of each."
        ++
          lib.optional (lib.length addresses > 1)
            "The gateway has one address, so the clients of ${lib.concatStringsSep ", " (lib.tail addresses)} have to change theirs."
      );
    };

    systemd.services.puppetroid-gateway = lib.mkIf cfg.gateway.enable {
      description = "puppetroid gateway";
      wantedBy = [ "multi-user.target" ];
      wants = [ "puppetroid.service" ];
      after = [
        "puppetroid.service"
        "network.target"
      ];
      serviceConfig = {
        ExecStart = utils.escapeSystemdExecArgs [
          (lib.getExe cfg.package)
          "gateway"
          "--listen"
          cfg.gateway.listen
        ];
        User = "puppetroid-gateway";
        Group = "puppetroid-gateway";
        UMask = "0077";
        Restart = "on-failure";
        RestartSec = 5;
      }
      // import ./sandbox.nix;
    };
  };
}
