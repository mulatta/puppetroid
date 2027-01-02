{
  config,
  options,
  lib,
  pkgs,
  utils,
  ...
}:
let
  inherit (lib) mkOption types;
  cfg = config.puppetroid;

  secretFile = types.pathWith {
    inStore = false;
    absolute = true;
  };

  inherit (import ./device.nix { inherit lib; }) deviceModule deviceType deviceJson;

  requires =
    a:
    (lib.evalModules {
      modules = [
        deviceModule
        a.requires
      ];
    }).config;

  packageName = import ./package-name.nix { inherit lib; };

  sorted = apps: if lib.isList apps then lib.sort lib.lessThan (lib.unique apps) else apps;

  listed = a: lib.optionals (a.screenMcp.enable && lib.isList a.screenMcp.apps) a.screenMcp.apps;

  resourceNames =
    what:
    mkOption {
      type = types.listOf (types.strMatching "[A-Za-z_][A-Za-z0-9_.]*");
      default = [ ];
      example = [ "submit_button" ];
      description = "The resource IDs of the nodes that the macro may ${what}, without `<app>:id/`.";
    };

  macroOptions = {
    tap = resourceNames "tap";
    text = resourceNames "fill";
  };

  rights =
    name: file:
    (lib.evalModules {
      prefix = [
        "puppetroid"
        "adapters"
        name
        "rights"
      ];
      modules = [
        {
          options = {
            app = mkOption {
              type = types.nullOr packageName;
              default = null;
            };
            claims = mkOption {
              type = types.listOf (
                types.enum [
                  "notifications"
                  "sms"
                  "calls"
                ]
              );
              default = [ ];
            };
            macro = mkOption {
              type = types.attrsOf (types.submodule { options = macroOptions; });
              default = { };
            };
          };
        }
      ]
      ++ lib.optional (file != null) {
        _file = toString file;
        config = lib.importTOML file;
      };
    }).config;

  declared = lib.unique (
    lib.concatMap (d: lib.attrNames d.value) (
      lib.filter (
        d:
        !lib.elem d.file [
          (toString ./default.nix)
          (toString ./access-point.nix)
        ]
      ) options.puppetroid.devices.definitionsWithLocations
    )
  );

  commands = lib.importJSON ./commands.json;

  adaptersGroup = "puppetroid-adapters";
  operatorsGroup = "puppetroid-operators";

  keptBytes = types.addCheck types.ints.positive (bytes: bytes >= 10000000) // {
    description = "integer of at least 10000000";
  };

  signsCompanion = cfg.companion.keystoreFile != null;
  signedCompanion = "/var/lib/puppetroid/companion.apk";

  signCompanion = pkgs.writeShellScript "puppetroid-sign-companion" ''
    exec ${lib.getExe' pkgs.apksigner "apksigner"} sign \
      --ks "$CREDENTIALS_DIRECTORY/companion-keystore" \
      --ks-pass "file:$CREDENTIALS_DIRECTORY/companion-keystore-password" \
      --out ${signedCompanion} ${cfg.companion.apk}
  '';

  credentials =
    lib.optional (cfg.adbKeyFile != null) "adb-key:${cfg.adbKeyFile}"
    ++ lib.optional (cfg.audit.hashKeyFile != null) "audit-hash-key:${cfg.audit.hashKeyFile}"
    ++ lib.optionals signsCompanion [
      "companion-keystore:${cfg.companion.keystoreFile}"
      "companion-keystore-password:${cfg.companion.keystorePasswordFile}"
    ]
    ++ lib.concatLists (
      lib.mapAttrsToList (
        name: d:
        lib.optional (d.serialFile != null) "serial-${name}:${d.serialFile}"
        ++ lib.concatLists (
          lib.mapAttrsToList (
            label: w:
            [ "wifi-${name}-${label}-ssid:${w.ssidFile}" ]
            ++ lib.optional (w.passphraseFile != null) "wifi-${name}-${label}-psk:${w.passphraseFile}"
          ) d.wifi
        )
      ) cfg.devices
    );

  configFile = (pkgs.formats.json { }).generate "puppetroid-config.json" {
    version = 1;
    companion = if signsCompanion then signedCompanion else null;
    devices = lib.mapAttrs (
      _: d:
      deviceJson d
      // {
        inherit (d)
          leaseTimeout
          cliLeaseTimeout
          serverIdle
          holdIdle
          holdTimeout
          media
          share
          keepApps
          ;
        popups = lib.filterAttrs (_: p: p != { }) (
          lib.mapAttrs (
            _: app: lib.mapAttrs (_: lib.mapAttrs (_: step: lib.filterAttrs (_: v: v != null) step)) app.popups
          ) d.apps
        );
      }
      // lib.optionalAttrs d.audioLink.enable {
        audioLink = config.systemd.services.puppetroid-audio.serviceConfig.User;
        radioName = d.audioLink.name;
      }
      // lib.optionalAttrs d.dial.enable {
        dial = { inherit (d.dial) ring longest; };
      }
    ) cfg.devices;
    adapters = lib.mapAttrs (
      _: a:
      {
        inherit (a) device user;
        claims = lib.sort lib.lessThan (lib.unique a.claims);
        requires = deviceJson (requires a);
      }
      // lib.optionalAttrs (listed a != [ ]) {
        apps = lib.sort lib.lessThan (lib.unique (listed a));
      }
      // lib.optionalAttrs (a.screenMcp.enable && a.screenMcp.capture != [ ]) {
        capture = sorted a.screenMcp.capture;
      }
      // lib.optionalAttrs (a.grants != { }) {
        grants = lib.mapAttrs (_: grant: {
          inherit (grant) app;
          tap = lib.sort lib.lessThan (lib.unique grant.tap);
          text = lib.sort lib.lessThan (lib.unique grant.text);
        }) a.grants;
      }
    ) cfg.adapters;
    inherit (cfg) operators;
    gateway = "puppetroid-gateway";
    clients = lib.mapAttrs (
      _: c:
      c
      // {
        apps = sorted c.apps;
        capture = sorted c.capture;
      }
    ) cfg.clients;
    audit = { inherit (cfg.audit) contentDays pictureBytes outputBytes; };
  };
in
{
  imports = [
    ./access-point.nix
    ./adapters/cli.nix
    ./audio-link.nix
    ./adapters/calls.nix
    ./adapters/chat.nix
    ./adapters/screen-mcp.nix
    ./adapters/sms.nix
    ./clients.nix
    ./voice.nix
  ];

  options.puppetroid = {
    enable = lib.mkEnableOption "the puppetroid owner, its socket, its adb server, and the udev rule for Android phones";
    package = mkOption {
      type = types.package;
      description = "The package of the owner and the CLI. The flake's module sets it.";
    };
    companion = {
      apk = mkOption {
        type = types.path;
        defaultText = lib.literalExpression "puppetroid.packages.x86_64-linux.companion";
        description = ''
          The unsigned APK of the
          [companion](../design/companion.md#the-companion) app, which an app
          with `notifications` or a device with `lockOnUnplug`, `sms`, or
          `calls` needs. The owner's unit signs it each time it starts. The
          flake's module sets it to the `companion` package of
          `x86_64-linux`.
        '';
      };
      keystoreFile = mkOption {
        type = types.nullOr (
          types.pathWith {
            inStore = false;
            absolute = true;
          }
        );
        default = null;
        example = "/run/secrets/puppetroid-companion.keystore";
        description = ''
          A keystore outside the store that holds the one key that signs the
          companion. Android refuses an update that another key signed, so a
          new key means uninstalling the companion from each phone. With
          `null`, the owner has no companion to install, so a device that
          needs it, for an app's `notifications`, {option}`lockOnUnplug`,
          {option}`sms` or {option}`calls`, must already have it, or it gets
          the finding `NOT_INSTALLABLE`. It and
          {option}`puppetroid.companion.keystorePasswordFile` are both set or
          both `null`, or evaluation fails. See
          [The companion's signing key](../guide/host-and-phone.md#the-companions-signing-key).
        '';
      };
      keystorePasswordFile = mkOption {
        type = types.nullOr (
          types.pathWith {
            inStore = false;
            absolute = true;
          }
        );
        default = null;
        example = "/run/secrets/puppetroid-companion.password";
        description = ''
          A file outside the store whose first line is the password of
          {option}`puppetroid.companion.keystoreFile` and of its key. Both
          are set or both are `null`, or evaluation fails.
        '';
      };
    };
    uiautomator.apk = mkOption {
      type = types.path;
      defaultText = lib.literalExpression "puppetroid.packages.x86_64-linux.uiautomator";
      description = ''
        The APK of
        [the uiautomator server](../design/screen.md#the-uiautomator-server),
        which the owner runs on a phone to read and change its screen. The
        flake's module sets it to the `uiautomator` package of
        `x86_64-linux`. The owner's unit gets its path in
        `PUPPETROID_UIAUTOMATOR_APK`, also on a machine without adapters,
        because [the CLI](../design/owner.md#a-lease-of-the-cli) opens
        leases too.
      '';
    };
    adbKeyFile = mkOption {
      type = types.nullOr secretFile;
      default = null;
      example = "/run/secrets/puppetroid-adbkey";
      description = ''
        A file outside the store that holds the private key that the phones
        authorized for USB debugging, as `adb keygen` writes it. The owner's
        unit loads it as the credential `adb-key`, and the owner names it to
        the adb server alone. With `null`, adb makes a key of its own in the
        owner's home. See
        [The adb key](../guide/host-and-phone.md#the-adb-key).
      '';
    };
    audit.hashKeyFile = mkOption {
      type = types.nullOr secretFile;
      default = null;
      example = "/run/secrets/puppetroid-audit-hash-key";
      description = ''
        A file outside the store that holds the key with which the owner
        hashes a number or a text in an
        [audit record](../design/audit.md#the-audit). The owner's unit loads it
        as the credential `audit-hash-key`. With `null`, the owner picks a
        random key each time it starts, so a hash matches only records since
        that start.
      '';
    };
    audit.contentDays = mkOption {
      type = types.ints.between 1 3650;
      default = 30;
      description = ''
        For how many days the owner keeps
        [what a caller got to see of a screen, touched, typed and ran](../design/audit.md#the-content-of-an-op).
        The records themselves stay for as long as the audit keeps its months.
      '';
    };
    audit.pictureBytes = mkOption {
      type = keptBytes;
      default = 2000000000;
      description = ''
        How many bytes the pictures of
        [the content](../design/audit.md#the-content-of-an-op) may take
        together. Over it, the owner deletes the oldest pictures, also before
        `contentDays` have passed, and leaves a record of how many. One picture
        takes at most 300 kB.
      '';
    };
    audit.outputBytes = mkOption {
      type = keptBytes;
      default = 500000000;
      description = ''
        How many bytes the outputs of `puppetroid shell` in
        [the content](../design/audit.md#the-content-of-an-op) may take
        together. Over it, the owner deletes the oldest outputs, also before
        `contentDays` have passed, and leaves a record of how many. One output
        takes about 512 KiB at most, and no less than 4 KiB counts for it.
      '';
    };
    operators = mkOption {
      type = types.listOf types.str;
      default = [ ];
      example = [ "alice" ];
      description = ''
        Users who work on the phones without root. The module adds them to
        the group `puppetroid-operators`, writes them to `config.json`, and
        puts `puppetroid` on the PATH. The group may open the owner's socket
        and [the CLI socket](../design/adapters.md#adapter-options) of each
        chat adapter and of the call service, and
        may start, stop and restart the services of these. The owner counts
        them as [the CLI](../design/owner.md#the-socket), and its audit
        records each of their requests:
        `puppetroid observe`, `plan`, and `apply` read the phone's state,
        show what a run would change, and run reconcile now;
        `puppetroid shell [<device>] -- <argv>` runs a command on the phone;
        `puppetroid run` reads and drives the screen with a script;
        `puppetroid access` prints the rights of the adapters;
        `puppetroid audit verify` and `audit find` check and search the
        audit, and `audit show` prints what an adapter with the screen read,
        touched and typed. `puppetroid <name>`, or `puppetroid-<name>`, runs the CLI
        of such an adapter as the adapter's user, and the adapter's relay logs
        each command. An adapter's user is no operator, or evaluation fails.
      '';
    };
    interval = mkOption {
      type = types.ints.positive;
      default = 300;
      description = "Seconds between scheduled reconcile runs.";
    };
    devices = mkOption {
      type = types.attrsOf deviceType;
      default = { };
      description = "The phones plugged into this machine, by device name.";
    };
    adapters = mkOption {
      type = types.attrsOf (
        types.submodule (
          { name, config, ... }:
          {
            options = {
              device = mkOption {
                type = types.str;
                description = ''
                  The device that the adapter may use. It names a device that
                  this machine declares, or evaluation fails.
                '';
              };
              user = mkOption {
                type = types.str;
                default = "puppetroid-${name}";
                defaultText = lib.literalExpression ''"puppetroid-''${name}"'';
                description = ''
                  The unix user that the adapter's service runs as. It is a
                  fixed user, because the owner looks it up by name. With
                  {option}`chat.enable`, {option}`screenMcp.enable` or
                  {option}`calls.enable` the module declares it, and otherwise
                  the host does. The module adds it to the group
                  `puppetroid-adapters`, whose members may open the owner's
                  socket. It is not `root`, `puppetroid` or `puppetroid-gateway`, and two adapters do
                  not share one, or evaluation fails.
                '';
              };
              package = mkOption {
                type = types.nullOr types.package;
                default = null;
                description = ''
                  The adapter's program, which has `bin/puppetroid-<name>`.
                  {option}`chat` and {option}`calls` run it. Without one of
                  them, the module does nothing with it yet.
                '';
              };
              rights = mkOption {
                type = types.nullOr types.path;
                default = null;
                example = lib.literalExpression "./puppetroid.toml";
                description = ''
                  The adapter's `puppetroid.toml`, a file beside its code that
                  states what the adapter may do: `app`, the package that it
                  knows, `claims`, a list of `notifications` for those of
                  `app`, `sms` and `calls`, and `macro.<name>` with `tap` and
                  `text`, the resource IDs without `<app>:id/`. It adds to
                  {option}`claims` and {option}`grants`, and to
                  {option}`requires` that `app` is installed. What the host
                  sets there merges with it. An unknown key fails evaluation.
                  See
                  [The adapter's file](../design/adapters.md#the-adapters-file).
                '';
              };
              grants = mkOption {
                type = types.attrsOf (
                  types.submodule {
                    options = macroOptions // {
                      app = mkOption {
                        type = packageName;
                        example = "com.example.messenger";
                        description = "The package of the app that the macro works in.";
                      };
                    };
                  }
                );
                default = { };
                example = {
                  send = {
                    app = "com.example.messenger";
                    tap = [ "submit_button" ];
                    text = [ "message" ];
                  };
                };
                description = ''
                  What each macro of the adapter may do on the screen, by the
                  macro's name. {option}`rights` sets them from the adapter's
                  file, and an adapter without a file sets them here. An
                  adapter has grants, a list of apps or the whole screen, so
                  grants beside {option}`screenMcp.apps` or beside
                  `screen = true` in {option}`requires` fail evaluation and
                  parsing. The owner holds each lease of such an adapter to
                  one grant, and refuses a tap or a text on any other ID, see
                  [The screen of a macro](../design/screen.md#the-screen-of-a-macro).
                '';
              };
              requires = mkOption {
                type = types.deferredModule;
                default = { };
                example = {
                  apps."com.example.messenger" = {
                    state = "installed";
                    notifications = true;
                  };
                };
                description = ''
                  Device state that the adapter needs, in the shape of the
                  device options, such as
                  `apps.<package>.notifications = true`. The module system
                  merges it into the declaration of {option}`device`. When the
                  device and an adapter, or two adapters, give one item
                  different values, evaluation fails. An adapter gets the
                  whole screen only when it sets `screen = true` here, as
                  {option}`screenMcp.apps` does with `"all"`, see
                  [The socket](../design/owner.md#the-socket).
                '';
              };
              claims = mkOption {
                type = types.listOf (
                  types.strMatching "sms|calls|notifications/[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z][A-Za-z0-9_]*)*"
                );
                default = [ ];
                example = [ "notifications/com.example.messenger" ];
                description = ''
                  The channels of {option}`device` that the adapter acts on:
                  `sms`, `calls`, or `notifications/<package>` for the
                  notifications of one app. Any number of adapters may read a
                  channel, and one adapter of a device may claim it, or
                  evaluation fails. A claim adds its read requirement to
                  {option}`requires`: `sms = true`, `calls = true`, or
                  `apps.<package>.notifications = true`. The owner reads the
                  claims, and refuses a config with a malformed key, a key
                  that two adapters of one device claim, or a key without its
                  read requirement. The owner's gate refuses an op that acts
                  on a channel to an adapter that does not hold its claim, see
                  [The socket](../design/owner.md#the-socket).
                '';
              };
            };
            config =
              let
                inherit (rights name config.rights) app claims macro;
              in
              {
                claims = lib.concatMap (
                  claim:
                  if claim != "notifications" then [ claim ] else lib.optional (app != null) "notifications/${app}"
                ) claims;
                grants = lib.optionalAttrs (app != null) (lib.mapAttrs (_: ids: { inherit app; } // ids) macro);
                requires = lib.mkMerge (
                  lib.optional (app != null) { apps.${app}.state = "installed"; }
                  ++ map (
                    claim:
                    {
                      sms.sms = true;
                      calls.calls = true;
                    }
                    .${claim} or {
                      apps.${lib.removePrefix "notifications/" claim}.notifications = true;
                    }
                  ) config.claims
                );
              };
          }
        )
      );
      default = { };
      description = ''
        Adapters by name. The module runs an adapter whose
        {option}`chat.enable`, {option}`calls.enable`, or
        {option}`screenMcp.enable` is set. Any other
        adapter's own module defines its service.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    puppetroid.devices = lib.mkMerge (
      lib.mapAttrsToList (_: a: { ${a.device} = a.requires; }) cfg.adapters
      ++ lib.mapAttrsToList (_: c: {
        ${c.device} =
          if lib.isList c.apps then
            {
              apps = lib.genAttrs c.apps (_: {
                state = "installed";
              });
            }
          else
            lib.mkIf (c.apps == "all") { screen = true; };
      }) cfg.clients
    );

    assertions = [
      {
        assertion = lib.versionAtLeast config.systemd.package.version "258";
        message = "puppetroid matches Android phones by the udev property that systemd 258 and later set.";
      }
      {
        assertion = signsCompanion == (cfg.companion.keystorePasswordFile != null);
        message = "puppetroid.companion: keystoreFile and keystorePasswordFile are set together.";
      }
    ]
    ++ map (name: {
      assertion = builtins.match "[a-z][a-z0-9_]*" name != null;
      message = "puppetroid.devices.${name}: a device name matches [a-z][a-z0-9_]*.";
    }) (lib.attrNames cfg.devices)
    ++ lib.mapAttrsToList (name: d: {
      assertion = d.dial.enable -> d.audioLink.enable;
      message = "puppetroid.devices.${name}.dial: a call that the owner dials needs its audio, so it needs audioLink.enable = true.";
    }) cfg.devices
    ++ lib.mapAttrsToList (name: d: {
      assertion = d.media.maxFileBytes <= d.media.maxTotalBytes;
      message = "puppetroid.devices.${name}.media: maxFileBytes is at most maxTotalBytes.";
    }) cfg.devices
    ++ lib.mapAttrsToList (name: d: {
      assertion = d.keepApps == [ ] || d.unlistedApps == "remove";
      message = "puppetroid.devices.${name}.keepApps: unlistedApps is \"keep\", so no unlisted app is removed and the patterns would do nothing. Set unlistedApps = \"remove\" or remove keepApps.";
    }) cfg.devices
    ++ lib.optional cfg.accessPoint.enable {
      assertion = lib.elem cfg.accessPoint.device declared;
      message = "puppetroid.accessPoint.device: no device ${cfg.accessPoint.device} is declared on this machine.";
    }
    ++ map (name: {
      assertion = !lib.elem name commands;
      message = "puppetroid.adapters.${name}: ${name} is a command of the puppetroid CLI, so `puppetroid ${name}` would not reach the adapter's CLI. Give the adapter another name.";
    }) (lib.attrNames cfg.adapters)
    ++ lib.mapAttrsToList (name: a: {
      assertion = lib.elem a.device declared;
      message = "puppetroid.adapters.${name}.device: no device ${a.device} is declared on this machine.";
    }) cfg.adapters
    ++ lib.mapAttrsToList (name: c: {
      assertion = lib.elem c.device declared;
      message = "puppetroid.clients.${name}.device: no device ${c.device} is declared on this machine.";
    }) cfg.clients
    ++ [
      {
        assertion = !lib.elem "puppetroid-gateway" cfg.operators;
        message = "puppetroid.operators: puppetroid-gateway is the user of the gateway, and the gateway is no operator.";
      }
    ]
    ++ lib.mapAttrsToList (name: a: {
      assertion =
        !lib.elem a.user [
          "root"
          "puppetroid"
          "puppetroid-gateway"
        ];
      message = "puppetroid.adapters.${name}.user: an adapter runs as a user of its own, not as ${a.user}.";
    }) cfg.adapters
    ++ lib.mapAttrsToList (name: a: {
      assertion = !lib.elem a.user cfg.operators;
      message = "puppetroid.operators: ${a.user} is the user of adapter ${name}, and an adapter's user is no operator.";
    }) cfg.adapters
    ++ lib.mapAttrsToList (
      name: a:
      let
        inherit (rights name a.rights) app claims macro;
        needs =
          lib.optional (lib.elem "notifications" claims) "claims.notifications"
          ++ map (key: "macro.${key}") (lib.attrNames macro);
      in
      {
        assertion = app != null || needs == [ ];
        message = "puppetroid.adapters.${name}.rights: the file has to set app for ${lib.concatStringsSep ", " needs}.";
      }
    ) cfg.adapters
    ++ lib.mapAttrsToList (name: a: {
      assertion = a.grants == { } || !(requires a).screen;
      message = "puppetroid.adapters.${name}.grants: requires.screen gives the whole screen, so the grants ${lib.concatStringsSep ", " (lib.attrNames a.grants)} would limit nothing. Remove one of the two.";
    }) cfg.adapters
    ++ lib.mapAttrsToList (name: a: {
      assertion = listed a == [ ] || a.grants == { };
      message = "puppetroid.adapters.${name}.grants: an adapter has a list of apps or grants, not both. Remove screenMcp.apps or the grants ${lib.concatStringsSep ", " (lib.attrNames a.grants)}.";
    }) cfg.adapters
    ++ lib.mapAttrsToList (name: a: {
      assertion = listed a == [ ] || !(requires a).screen;
      message = "puppetroid.adapters.${name}.screenMcp.apps: requires.screen gives the whole screen, so the list would limit nothing. Remove one of the two.";
    }) cfg.adapters
    ++ lib.concatLists (
      lib.mapAttrsToList (
        device: names:
        lib.mapAttrsToList (claim: claimants: {
          assertion = lib.length claimants == 1;
          message = "puppetroid.adapters: ${lib.concatStringsSep " and " claimants} claim ${claim} on device ${device}, and only one adapter of a device may claim a channel.";
        }) (lib.zipAttrs (map (name: lib.genAttrs cfg.adapters.${name}.claims (_: name)) names))
      ) (lib.groupBy (name: cfg.adapters.${name}.device) (lib.attrNames cfg.adapters))
    )
    ++ lib.mapAttrsToList (user: names: {
      assertion = lib.length names == 1;
      message = "puppetroid.adapters: ${lib.concatStringsSep " and " names} share the user ${user}, and each adapter runs as a user of its own.";
    }) (lib.groupBy (name: cfg.adapters.${name}.user) (lib.attrNames cfg.adapters))
    ++
      lib.mapAttrsToList
        (option: d: {
          assertion = !d.settings.global ? zen_mode;
          message = "puppetroid.${option}.settings.global.zen_mode: declare puppetroid.${option}.dnd instead, because Android writes its own zen_mode back over a settings put.";
        })
        (
          lib.mapAttrs' (name: lib.nameValuePair "devices.${name}") cfg.devices
          // lib.mapAttrs' (name: a: lib.nameValuePair "adapters.${name}.requires" (requires a)) cfg.adapters
        )
    ++
      lib.concatMap
        (
          { option, device }:
          lib.mapAttrsToList (pkg: app: {
            assertion = app.apk == null || app.state != null;
            message = "puppetroid.${option}.apps.${pkg}.apk: an APK needs a state.";
          }) device.apps
        )
        (
          lib.mapAttrsToList (name: d: {
            option = "devices.${name}";
            device = d;
          }) cfg.devices
          ++ lib.mapAttrsToList (name: a: {
            option = "adapters.${name}.requires";
            device = requires a;
          }) cfg.adapters
        )
    ++ lib.concatLists (
      lib.mapAttrsToList (
        name: d:
        lib.concatLists (
          lib.mapAttrsToList (label: w: [
            {
              assertion = builtins.match "[a-z][a-z0-9_]*" label != null;
              message = "puppetroid.devices.${name}.wifi.${label}: a label matches [a-z][a-z0-9_]*.";
            }
            {
              assertion =
                lib.elem w.security [
                  "open"
                  "owe"
                ]
                || w.passphraseFile != null;
              message = "puppetroid.devices.${name}.wifi.${label}: ${w.security} needs passphraseFile.";
            }
          ]) d.wifi
        )
      ) cfg.devices
    );

    users.users.puppetroid = {
      isSystemUser = true;
      group = "puppetroid";
      home = "/var/lib/puppetroid";
    };
    users.groups.puppetroid = { };
    users.groups.${adaptersGroup}.members = lib.mapAttrsToList (_: a: a.user) cfg.adapters;
    users.groups.${operatorsGroup}.members = cfg.operators;

    environment.systemPackages = [ cfg.package ];

    services.udev.extraRules = ''
      SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", ENV{ID_DEBUG_APPLIANCE}=="android", GROUP="puppetroid", MODE="0660"
    '';

    environment.etc."puppetroid/config.json".source = configFile;

    systemd.services.puppetroid = {
      description = "puppetroid owner";
      wantedBy = [ "multi-user.target" ];
      reloadTriggers = [ configFile ];
      environment.PUPPETROID_UIAUTOMATOR_APK = "${cfg.uiautomator.apk}";
      serviceConfig = {
        Type = "notify";
        ExecStartPre = [
          "+${config.systemd.package}/bin/udevadm trigger --settle --action=change --subsystem-match=usb --property-match=ID_DEBUG_APPLIANCE=android"
        ]
        ++ lib.optional signsCompanion signCompanion;
        ExecStartPost = lib.mkIf (cfg.operators != [ ]) [
          "${lib.getExe' pkgs.acl "setfacl"} -m g:${operatorsGroup}:rw /run/puppetroid/owner.sock"
        ];
        LoadCredential = credentials;
        ExecStart = utils.escapeSystemdExecArgs [
          (lib.getExe cfg.package)
          "serve"
          "--interval"
          (toString cfg.interval)
          "--adapters-group"
          adaptersGroup
        ];
        ExecReload = "${pkgs.coreutils}/bin/kill -HUP $MAINPID";
        User = "puppetroid";
        Group = "puppetroid";
        SupplementaryGroups = [
          adaptersGroup
          "puppetroid-gateway"
        ];
        RuntimeDirectory = "puppetroid";
        RuntimeDirectoryMode = "0751";
        StateDirectory = "puppetroid";
        StateDirectoryMode = "0700";
        Restart = "on-failure";
      };
    };
  };
}
