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

  deviceModule = {
    options = {
      unlistedApps = mkOption {
        type = types.enum [
          "keep"
          "remove"
        ];
        default = "keep";
        description = ''
          What to do with apps that the declaration does not list. `keep`
          leaves them. `remove` uninstalls the third-party apps among them,
          the ones that `pm list packages -3` lists. It never touches a
          system app, and it keeps every package under {option}`apps`,
          whatever its `state`, the package of the input method, and every
          package that {option}`keepApps` matches.
        '';
      };
      apps = mkOption {
        type = types.attrsOf (
          types.submodule {
            options = {
              state = mkOption {
                type = types.nullOr (
                  types.enum [
                    "installed"
                    "disabled"
                    "absent"
                  ]
                );
                default = null;
                description = ''
                  The state of the app for user 0. A `disabled` app without
                  {option}`apk` that is not on the phone needs nothing. An
                  `absent` app is uninstalled for user 0. `null` leaves the
                  install alone, so an app listed only for its permissions,
                  app ops, or notifications is neither installed nor removed.
                  The app still counts as listed for {option}`unlistedApps`.
                '';
              };
              apk = mkOption {
                type = types.nullOr types.path;
                default = null;
                description = ''
                  The APK to install. Its versionCode is a floor: an installed
                  version that is equal or newer satisfies it. For an
                  `installed` app without an APK, puppetroid checks that the
                  app is present and never installs it. An APK without a
                  {option}`state` fails evaluation and parsing.
                '';
              };
              permissions = mkOption {
                type = types.attrsOf (
                  types.enum [
                    "grant"
                    "deny"
                  ]
                );
                default = { };
                example = {
                  "android.permission.POST_NOTIFICATIONS" = "grant";
                };
                description = ''
                  Runtime permissions of the app by permission name, each
                  `grant` or `deny`. puppetroid leaves undeclared permissions
                  alone. A granted install-time permission satisfies `grant`.
                  A declaration that would change an install-time permission,
                  or that names a permission the package does not request,
                  gets the finding `NOT_RUNTIME`. When the package is not on
                  the phone and this run does not install it, `deny` needs
                  nothing and `grant` gets the finding `NO_PACKAGE`.
                '';
              };
              appops =
                let
                  modes = mkOption {
                    type = types.attrsOf (
                      types.enum [
                        "allow"
                        "ignore"
                        "deny"
                        "default"
                        "foreground"
                      ]
                    );
                    default = { };
                    example = {
                      RUN_IN_BACKGROUND = "allow";
                    };
                    description = ''
                      App op modes by op name. The UID scope and the package
                      scope are declared apart. A name is the one that
                      `cmd appops get` prints, such as `RUN_IN_BACKGROUND`,
                      not the `android:` form. When the package is not on the
                      phone and this run does not install it, `ignore`,
                      `deny`, and `default` need nothing, and `allow` and
                      `foreground` get the finding `NO_PACKAGE`. An op that
                      `cmd appops get` cannot read gets `COMMAND_FAILED`, and
                      the rest of the run goes on.
                    '';
                  };
                in
                {
                  uid = modes;
                  package = modes;
                };
              notifications = mkOption {
                type = types.bool;
                default = false;
                description = ''
                  `true` lets adapters receive the app's notifications. One
                  app with `true` makes the owner install the
                  [companion](../design/companion.md#the-companion) that
                  {option}`puppetroid.companion.keystoreFile` signs and allow
                  it as a notification listener.
                '';
              };
            };
          }
        );
        default = { };
        example = {
          "com.example.messenger" = {
            state = "installed";
            permissions."android.permission.POST_NOTIFICATIONS" = "grant";
            appops.package.RUN_IN_BACKGROUND = "allow";
            notifications = true;
          };
        };
        description = "Apps by package name.";
      };
      settings = lib.genAttrs [ "global" "secure" "system" ] (
        namespace:
        mkOption {
          type = types.attrsOf types.str;
          default = { };
          description = ''
            Settings in the `${namespace}` namespace by key, each a string
            value. ${
              lib.optionalString (namespace == "global") ''
                `global.zen_mode` fails evaluation and parsing, because it
                never converges. Android writes its own `zen_mode` back over
                a settings put. Declare {option}`dnd` instead.
              ''
            }See [Types](../design/reconcile.md#types).
          '';
        }
      );
      inputMethod = mkOption {
        type = types.nullOr types.str;
        default = null;
        example = "com.android.adbkeyboard/.AdbIME";
        description = "The component name of the default input method.";
      };
      wifi = mkOption {
        type = types.attrsOf (
          types.submodule {
            options = {
              security = mkOption {
                type = types.enum [
                  "open"
                  "owe"
                  "wpa2"
                  "wpa3"
                ];
                description = ''
                  The security type of the network, which the phone keeps as
                  a network suggestion.
                '';
              };
              ssidFile = mkOption {
                type = secretFile;
                example = "/run/secrets/wifi-home/ssid";
                description = ''
                  A file outside the store that holds the SSID. An SSID names a
                  place, so it stays out of the repository. The owner's unit
                  loads it as the credential `wifi-<name>-<label>-ssid`.
                '';
              };
              passphraseFile = mkOption {
                type = types.nullOr secretFile;
                default = null;
                example = "/run/secrets/wifi-home/passphrase";
                description = ''
                  A file outside the store that holds the passphrase. The
                  owner's unit loads it as the credential
                  `wifi-<name>-<label>-psk`. `wpa2` and `wpa3` without it
                  fail evaluation.
                '';
              };
            };
          }
        );
        default = { };
        example = {
          home = {
            security = "wpa2";
            ssidFile = "/run/secrets/wifi-home/ssid";
            passphraseFile = "/run/secrets/wifi-home/passphrase";
          };
        };
        description = ''
          Wi-Fi networks by label, which the owner keeps suggested to the phone.
          A label matches `[a-z][a-z0-9_]*`, or evaluation and parsing fail.
          The owner's unit loads both files of a label as credentials, so
          neither the SSID nor the passphrase enters the repository or the
          store. A label whose credential is missing or empty gets the finding
          `NO_SECRET`, and then the run removes no network. Once any network
          is declared, every other network that adb suggested is removed,
          unless adding a declared one fails in the same run. Networks that a
          person saved in Settings are left alone.
        '';
      };
      lockOnUnplug = mkOption {
        type = types.bool;
        default = false;
        description = ''
          `true` locks the phone when it loses USB power. The owner installs
          the companion, allows it as a notification listener, and makes it
          a device admin that may only lock the screen. See
          [Locking on unplug](../design/companion.md#locking-on-unplug).
          `false` removes that admin. A lock stops nobody unless the phone
          has a PIN, a pattern, or a password, and puppetroid does not set
          one.
        '';
      };
      sms = mkOption {
        type = types.bool;
        default = false;
        description = ''
          `true` lets the adapters that require it read the phone's SMS store
          and send SMS through the
          [SMS ops](../design/messages.md#sms-ops). The owner installs the
          [companion](../design/companion.md#the-companion) and grants it
          `READ_SMS`, `RECEIVE_SMS`, and `SEND_SMS`. `false` revokes the
          three whenever the companion is on the phone and the device does
          not declare {option}`calls`, so a companion keeps none that the
          declaration does not ask for. With {option}`calls`, Android grants
          the three with the dialer role, and the owner leaves them. A
          companion that does not request them gets the finding
          `NOT_RUNTIME` for each, and a missing one gets `NO_PACKAGE`.
          Android grants the three only to an app whose installer exempted
          it from their restriction, and an install through `adb install`
          does that, so a companion that another installer put on the phone
          gets `COMMAND_FAILED`. Android ends the companion's process when
          it revokes one, and the owner opens the link again.
        '';
      };
      calls = mkOption {
        type = types.bool;
        default = false;
        description = ''
          `true` lets the adapters that require it see, answer, and end the
          phone's calls through the
          [call ops](../design/calls.md#call-ops). The owner installs the
          [companion](../design/companion.md#the-companion) and gives it
          Android's default dialer role, so the phone shows no call screen
          and no dial pad of its own. Android grants the role's holder the
          SMS permissions that it requests, see
          [The dialer role](../design/calls.md#the-dialer-role). `false`
          takes the role away from the companion whenever the companion
          holds it, and Android gives the role back to the phone's own
          dialer. A dialer role that another app holds is left alone. A
          companion that Android does not let hold the role gets
          `COMMAND_FAILED`, and a missing one gets `NO_PACKAGE`.
        '';
      };
      screen = mkOption {
        type = types.bool;
        default = false;
        description = ''
          `true` lets the adapters that require it lease the phone and read
          and write its screen through `lease.open` and the
          [phone ops](../design/screen.md#phone-ops). Any number of adapters
          may require it, and
          [the write turn](../design/write-turn.md#the-write-turn) lets one
          of them write at a time. It changes nothing on the phone and needs
          no companion, and reconcile does not read it. The CLI leases
          without it.
        '';
      };
      panel = mkOption {
        type = types.nullOr (
          types.enum [
            "on"
            "off"
          ]
        );
        default = null;
        description = ''
          The display panel. `off` turns the display panel off while Android
          keeps running and drawing, so a phone that serves as a host's
          device does not burn in its screen. It turns the panel off again
          within seconds when the phone wakes. `null` leaves the panel alone.
        '';
      };
      dnd = mkOption {
        type = types.nullOr (
          types.enum [
            "off"
            "priority"
            "alarms"
            "none"
          ]
        );
        default = null;
        example = "none";
        description = ''
          Do Not Disturb, as `cmd notification set_dnd` names its states.
          `none` silences every notification, alarm, and call, so a phone
          that only feeds adapters makes no sound. Notification listeners,
          the companion among them, still receive every notification, and a
          reply still runs. `null` leaves Do Not Disturb alone, and a
          reconcile run does not read it.
        '';
      };
      idleScreen = mkOption {
        type = types.nullOr (types.enum [ "home" ]);
        default = null;
        example = "home";
        description = ''
          The screen that the owner restores after each lease. `home` presses
          the home key. `null` restores nothing. An adapter may set it in
          `requires`.
        '';
      };
    };
  };

  serialModule = {
    options.serialFile = mkOption {
      type = types.nullOr secretFile;
      default = null;
      example = "/run/secrets/puppetroid-phone1-serial";
      description = ''
        A file outside the store that holds the serial of the phone, as
        `adb devices` prints it. The owner's unit loads it as the credential
        `serial-<name>`. Without it the device gets the finding `NO_SERIAL`.
        An adapter that sets it in `requires` fails evaluation. See
        [Serial numbers](../guide/host-and-phone.md#serial-numbers).
      '';
    };
  };

  audioModule = {
    options.audioLink = {
      enable = mkOption {
        type = types.bool;
        default = false;
        description = ''
          `true` carries the audio of the phone's calls between the phone and
          this host over Bluetooth. An adapter that answered a call then gets its
          audio, and the owner ends the call when the audio link drops. The
          phone stays connected to this host
          [all the time](../design/audio-link.md#why-the-link-stays-up), so
          declare this
          for a phone on which nobody takes or places calls by hand. The start
          of such a call reaches the host. Other users of this host can open
          a Bluetooth socket of their own and try to reach the phone at any
          time. The module does not stop that. `docs/design/boundary.md` names
          settings of the host that narrow it and says what they leave open.
          If the bond is missing, the owner opens Bluetooth settings on the
          unlocked phone and pairs it with this host. Pairing replaces any old
          bond on the host. The module runs BlueZ as root, and BlueALSA and the
          [helper](../design/calls.md#the-audio-of-a-call)
          each as a user of its own, and takes over the host's bus policy for
          BlueZ and BlueALSA. Nobody but root and these two users can
          call BlueZ. It needs {option}`calls`, and
          one device of a host may set it, because one controller serves one
          phone. Evaluation fails otherwise. An adapter's `requires` cannot
          set it. With `false` the calls carry no audio.
        '';
      };
      name = mkOption {
        type = types.strMatching "[A-Za-z0-9][A-Za-z0-9 ._-]{0,30}";
        default = "puppetroid";
        description = ''
          The radio name of this host that the phone shows. It is
          `puppetroid` by default, so that the host's own name is not sent
          over the radio.
        '';
      };
      wideband = mkOption {
        type = types.bool;
        default = true;
        description = ''
          `true` offers the phone the codec mSBC, which carries 16000 samples
          a second, and a call has them when the phone can. `false` leaves
          CVSD alone, which carries 8000.
        '';
      };
    };
  };

  leaseModule = {
    options.leaseTimeout = mkOption {
      type = types.ints.between 1 86400;
      default = 60;
      description = ''
        The longest time in seconds that an adapter may hold the phone with
        one lease, and the time of a lease that asks for none. Reconcile
        waits for the lease to end. It belongs to the device, because it
        bounds how long reconcile is held off. An adapter that sets it in
        `requires` fails evaluation and parsing.
      '';
    };
    options.cliLeaseTimeout = mkOption {
      type = types.ints.between 1 86400;
      default = 600;
      description = ''
        The longest time in seconds that the CLI may ask for with one lease,
        as [`puppetroid run --lease`](../design/cli.md#run) does. A value
        below {option}`leaseTimeout` counts as {option}`leaseTimeout`. A
        lease of the CLI that asks for no time still gets
        {option}`leaseTimeout`. An operator is trusted with the turn, as
        with `device.shell`, so the CLI may hold it longer than an adapter.
        An adapter that sets it in `requires` fails evaluation and parsing.
      '';
    };
    options.serverIdle = mkOption {
      type = types.ints.between 0 86400;
      default = 0;
      example = 10;
      description = ''
        The seconds that the
        [uiautomator server](../design/screen.md#the-uiautomator-server)
        keeps running after a
        [phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease),
        so that the next such op of any party skips the start. A lease, a
        reconcile run, and `device.shell` stop it first. 0 stops it after
        each op, as for a phone whose accessibility services must stay
        bound, because Android unbinds them while the server runs. It
        belongs to the device, because one server serves every party, so an
        adapter that sets it in `requires` fails evaluation and parsing.
      '';
    };
  };

  mediaModule = {
    options.media = {
      maxFileBytes = mkOption {
        type = types.ints.unsigned;
        default = 16 * 1024 * 1024;
        description = ''
          The largest file in bytes that the companion reads from a
          notification's message or from an MMS. It also bounds a part that
          [`sms.media`](../design/messages.md#sms-ops) reads. A larger one is
          not read, and its message says `too_large`. A value above
          {option}`maxTotalBytes` fails evaluation and parsing. This option,
          {option}`maxTotalBytes` and {option}`maxAge` belong to the device,
          because they bound the owner's memory and the phone's storage, so
          an adapter that sets one in `requires` fails evaluation and
          parsing. See
          [Media of a message](../design/messages.md#media-of-a-message).
        '';
      };
      maxTotalBytes = mkOption {
        type = types.ints.unsigned;
        default = 64 * 1024 * 1024;
        description = ''
          The bytes of such files that the companion keeps on the phone, and
          that the owner keeps in memory, until adapters acknowledge their
          notifications. Past it the oldest file goes first. An adapter that
          sets it in `requires` fails evaluation and parsing, as with
          {option}`maxFileBytes`.
        '';
      };
      maxAge = mkOption {
        type = types.ints.between 1 86400;
        default = 86400;
        description = ''
          The most seconds that the owner keeps a file while an adapter that
          reads it has not acknowledged its notification. An adapter that
          sets it in `requires` fails evaluation and parsing, as with
          {option}`maxFileBytes`.
        '';
      };
    };
  };

  keepModule = {
    options.keepApps = mkOption {
      type = types.listOf (types.strMatching "[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z][A-Za-z0-9_]*)*(\\.\\*)?");
      default = [ ];
      example = [
        "com.example.maps"
        "com.example.shop.*"
      ];
      description = ''
        Patterns of third-party apps that `unlistedApps = "remove"` leaves
        on the phone, such as apps that a person installs from the store. A
        pattern is a package name, or a package name and `.*` for every
        package under it: `com.example.shop.*` keeps
        `com.example.shop.app` and not `com.example.shop` or
        `com.example.shopping`. Any other pattern fails evaluation and
        parsing. Wildcards elsewhere in a name would match apps whose names
        only look alike, while a prefix of whole name segments stays inside
        one reverse-domain name. A pattern never installs or removes an app,
        and an app under {option}`apps` follows its {option}`state`.
        Patterns beside `unlistedApps = "keep"` fail evaluation and parsing,
        because they would do nothing. An adapter that sets it in `requires`
        fails evaluation and parsing, because it narrows a removal that the
        device declares. An adapter that needs an app lists it under
        {option}`apps`.
      '';
    };
  };

  popupStep = types.submodule {
    options =
      lib.genAttrs [ "text" "desc" "res_id" "class" ] (
        field:
        mkOption {
          type = types.nullOr types.nonEmptyStr;
          default = null;
          description = "The node's `${field}`, as `screen.read` names it.";
        }
      )
      // {
        index = mkOption {
          type = types.nullOr types.ints.unsigned;
          default = null;
          description = "Which match in document order, from 0.";
        };
      };
  };

  popupsModule = {
    options.apps = mkOption {
      type = types.attrsOf (
        types.submodule {
          options.popups = mkOption {
            type = types.attrsOf (
              types.submodule {
                options = {
                  when = mkOption {
                    type = popupStep;
                    description = "A node that the popup shows, searched in the app.";
                  };
                  tap = mkOption {
                    type = popupStep;
                    description = "The node to tap that closes the popup, searched in the app.";
                  };
                };
              }
            );
            default = { };
            example = {
              notice = {
                when.text = "Do not show for 7 days";
                tap.text = "Do not show for 7 days";
              };
            };
            description = ''
              Popups the app is known to show, by name. A popup has `when`, a
              node that the popup shows, and `tap`, the node that closes it.
              Each is one step of a selector: `text`, `desc`, `res_id`,
              `class`, and `index`. The owner searches both in the app's
              package. Before each write of
              a lease or of a `screen` adapter, the owner closes the popups
              whose `when` is on the screen, one after another and each at
              most once: it taps the popup's `tap`, records the tap with the
              name, and moves the version. A write with `seen` is then
              refused with `stale` and the name of the last one. See
              [Known popups](../design/screen.md#known-popups). An adapter
              that sets it in `requires` fails evaluation and parsing,
              because a rule taps on the device for every writer.
            '';
          };
        }
      );
    };
  };

  device = types.submoduleWith {
    modules = [
      deviceModule
      serialModule
      audioModule
      leaseModule
      mediaModule
      keepModule
      popupsModule
    ];
  };

  deviceJson =
    d:
    {
      inherit (d)
        unlistedApps
        settings
        lockOnUnplug
        sms
        calls
        screen
        ;
      wifi = lib.mapAttrs (_: w: { inherit (w) security; }) d.wifi;
      apps = lib.mapAttrs (
        _: app:
        lib.optionalAttrs (app.state != null) { inherit (app) state; }
        // lib.optionalAttrs (app.apk != null) { apk = "${app.apk}"; }
      ) d.apps;
      permissions = lib.filterAttrs (_: p: p != { }) (lib.mapAttrs (_: app: app.permissions) d.apps);
      appops = lib.filterAttrs (_: o: o.uid != { } || o.package != { }) (
        lib.mapAttrs (_: app: { inherit (app.appops) uid package; }) d.apps
      );
      notifications = lib.attrNames (lib.filterAttrs (_: app: app.notifications) d.apps);
    }
    // lib.optionalAttrs (d.inputMethod != null) { inherit (d) inputMethod; }
    // lib.optionalAttrs (d.panel != null) { inherit (d) panel; }
    // lib.optionalAttrs (d.dnd != null) { inherit (d) dnd; }
    // lib.optionalAttrs (d.idleScreen != null) { inherit (d) idleScreen; };

  requires =
    a:
    (lib.evalModules {
      modules = [
        deviceModule
        a.requires
      ];
    }).config;

  packageName = types.strMatching "[A-Za-z][A-Za-z0-9_]*(\\.[A-Za-z][A-Za-z0-9_]*)*";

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
          media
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
    ) cfg.devices;
    adapters = lib.mapAttrs (
      _: a:
      {
        inherit (a) device user;
        claims = lib.sort lib.lessThan (lib.unique a.claims);
        requires = deviceJson (requires a);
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
        audit. `puppetroid <name>`, or `puppetroid-<name>`, runs the CLI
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
      type = types.attrsOf device;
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
                  socket. It is not `root` or `puppetroid`, and two adapters do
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
                  adapter has grants or the whole screen, so grants beside
                  `screen = true` in {option}`requires`, which
                  {option}`screenMcp.enable` sets too, fail evaluation and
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
                  whole screen only when it sets `screen = true` here, see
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
    ++ lib.mapAttrsToList (name: a: {
      assertion =
        !lib.elem a.user [
          "root"
          "puppetroid"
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
        SupplementaryGroups = [ adaptersGroup ];
        RuntimeDirectory = "puppetroid";
        RuntimeDirectoryMode = "0751";
        StateDirectory = "puppetroid";
        StateDirectoryMode = "0700";
        Restart = "on-failure";
      };
    };
  };
}
