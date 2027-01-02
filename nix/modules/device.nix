{ lib }:
let
  inherit (lib) mkOption types;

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
          [all the time](../design/audio-link.md#why-the-link-stays-up), except
          during the call of an app. Other users of this host can open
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

  dialModule = {
    options.dial = {
      enable = mkOption {
        type = types.bool;
        default = false;
        description = ''
          `true` lets the adapter that claims `calls` place a call with
          [`call.dial`](../design/calls.md#dialing). The companion places it,
          so no screen shows, and a call costs what the carrier charges. The
          owner checks the shape of the number and that the phone has no
          other call. It knows no list of numbers and counts no calls, so
          the adapter decides whom it calls and how often. It needs
          {option}`audioLink.enable`, because the other party of a call
          without audio hears nothing. Evaluation fails otherwise. An
          adapter's `requires` cannot set it. With `false` the owner
          refuses each `call.dial` with `not_declared`.
        '';
      };
      ring = mkOption {
        type = types.ints.between 1 86400;
        default = 60;
        description = ''
          The longest time in seconds that a call that an adapter placed may
          stay `dialing`. The owner then ends it with the reason `limit`.
        '';
      };
      longest = mkOption {
        type = types.ints.between 1 86400;
        default = 3600;
        description = ''
          The longest time in seconds that a call that an adapter placed may
          last from the moment Android reports it `active`. The owner then
          ends it with the reason `limit`.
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
        so that the next such op of any party skips the start. The server
        also stays until
        [the hold of an agent](../design/screen.md#the-hold-of-an-agent)
        ends, and with 0 it stops then. After the hold, a lease, a reconcile
        run, and `device.shell` stop it before these seconds are over. A
        lease does so at its first op, or at its end when it runs none.
        Android unbinds the accessibility services of the phone while the
        server runs. To have them bound again after each op, set this option
        and {option}`holdIdle` to 0. Ops of one adapter that overlap still
        share one server. It
        belongs to the device, because one server serves every party, so an
        adapter that sets it in `requires` fails evaluation and parsing.
      '';
    };
    options.holdIdle = mkOption {
      type = types.ints.between 0 86400;
      default = 30;
      description = ''
        The seconds that an adapter with the screen or with a list of apps,
        such as {option}`puppetroid.adapters.<name>.screenMcp`, keeps the
        screen after its last
        [phone op outside a lease](../design/screen.md#a-phone-op-outside-a-lease),
        so that no other party writes to the phone between two of its ops.
        [The hold of an agent](../design/screen.md#the-hold-of-an-agent)
        says who waits meanwhile. A file that a chat adapter would share then
        fails with `screen_in_use`. With 0 the hold ends with an
        op when no other op of the adapter waits, so ops that overlap still
        keep it, up to {option}`holdTimeout`. It belongs to the device, because it holds off reconcile and every other adapter,
        so an adapter that sets it in `requires` fails evaluation and
        parsing.
      '';
    };
    options.holdTimeout = mkOption {
      type = types.ints.between 1 86400;
      default = 300;
      description = ''
        The longest time in seconds that such a hold lasts from the start of its
        first op, however many ops follow. Whoever waits then goes first, and
        the next op waits behind them. It belongs to the device, as
        {option}`holdIdle` does, and an adapter that sets it in `requires`
        fails evaluation and parsing.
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

  shareModule.options.share.maxBytes = mkOption {
    type = types.ints.unsigned;
    default = 100 * 1024 * 1024;
    description = ''
      The bytes of the files that one adapter has on the phone at once, to
      share them to an app. A piece beyond it is refused with `too_large`.
      The phone keeps a file until the connection that put it closes, and the
      owner keeps no copy, so it bounds the phone's storage and not the owner's memory. The
      app that gets a file may take less. A chat adapter refuses a larger file at
      the request of its client. It belongs to the device, so an
      adapter that sets it in `requires` fails evaluation and parsing. See
      [Files and shares](../design/share.md).
    '';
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

  deviceType = types.submoduleWith {
    modules = map (lib.setDefaultModuleLocation ./device.nix) [
      deviceModule
      serialModule
      audioModule
      dialModule
      leaseModule
      mediaModule
      shareModule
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
in
{
  inherit deviceModule deviceType deviceJson;
}
