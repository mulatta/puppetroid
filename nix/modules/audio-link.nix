{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.puppetroid;
  helper = "puppetroid-audio";
  stack = "puppetroid-bluealsa";

  linked = lib.filterAttrs (_: d: d.audioLink.enable) cfg.devices;
  inherit (lib.head (lib.attrValues linked)) audioLink;

  bluealsa = pkgs.callPackage ../packages/bluealsa.nix { };
  sandbox = import ./sandbox.nix // {
    IPAddressDeny = "any";
    LimitCORE = 0;
    RestrictAddressFamilies = [ "AF_UNIX" ];
    TimeoutStopSec = 5;
    UMask = "0077";
  };

  bluez = lib.getExe' config.hardware.bluetooth.package;

  allow =
    service: interfaces:
    lib.concatMapStrings (interface: ''
      <allow send_destination="${service}" send_interface="${interface}"/>
    '') interfaces;

  hear = service: ''
    <allow receive_sender="${service}" receive_type="signal"/>
  '';

  policy = pkgs.writeTextDir "share/dbus-1/system.d/puppetroid-audio-link.conf" ''
    <!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
     "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
    <busconfig>
      <policy context="default">
        <deny send_destination="org.bluez"/>
        <deny send_destination="org.bluealsa"/>
        <deny receive_sender="org.bluez" receive_type="signal"/>
        <deny receive_sender="org.bluealsa" receive_type="signal"/>
      </policy>
      <policy user="root">
        <allow send_destination="org.bluez"/>
        ${hear "org.bluez"}
        <deny send_destination="org.bluealsa"/>
        ${allow "org.bluealsa" [ "org.bluez.Profile1" ]}
      </policy>
      <policy user="${stack}">
        <allow own="org.bluealsa"/>
        <allow send_destination="org.bluez"/>
        ${hear "org.bluez"}
      </policy>
      <policy user="${helper}">
        ${hear "org.bluez"}
        ${hear "org.bluealsa"}
        ${allow "org.bluez" [
          "org.bluez.Adapter1"
          "org.bluez.AgentManager1"
          "org.bluez.Device1"
          "org.freedesktop.DBus.ObjectManager"
          "org.freedesktop.DBus.Properties"
        ]}
        ${allow "org.bluealsa" [
          "org.bluealsa.PCM1"
          "org.freedesktop.DBus.ObjectManager"
          "org.freedesktop.DBus.Properties"
        ]}
      </policy>
    </busconfig>
  '';

  turnOff = pkgs.writeShellScript "turn-the-controllers-off" ''
    for controller in $(${bluez "hciconfig"} | ${lib.getExe pkgs.gnused} -n 's/^\(hci[0-9]*\):.*/\1/p'); do
      ${bluez "hciconfig"} "$controller" down
    done
  '';

  # BlueZ 5.87 can keep a search of the phone's services for good and then only says that it is busy. The helper ends with 75 for that.
  restartStuck = pkgs.writeShellScript "restart-a-stuck-bluez" ''
    if [ "$EXIT_STATUS" = 75 ]; then
      ${lib.getExe' config.systemd.package "systemctl"} restart --no-block bluetooth.service
    fi
  '';

  others = [
    "root"
    "puppetroid"
  ]
  ++ cfg.operators
  ++ lib.mapAttrsToList (_: a: a.user) cfg.adapters;
in
{
  options.puppetroid.audioHelper.package = lib.mkOption {
    type = lib.types.package;
    defaultText = lib.literalExpression "puppetroid.packages.x86_64-linux.puppetroid-audio";
    description = ''
      The helper that carries the audio of a phone's calls between Bluetooth
      and the owner. A device with `audioLink.enable` runs it. The flake's
      module sets it.
    '';
  };

  config = lib.mkIf (cfg.enable && linked != { }) {
    assertions = [
      {
        assertion = lib.length (lib.attrNames linked) == 1;
        message = "puppetroid.devices: ${lib.concatStringsSep " and " (lib.attrNames linked)} set audioLink.enable, and the one Bluetooth controller of a host serves one phone.";
      }
    ]
    ++ lib.mapAttrsToList (name: d: {
      assertion = d.calls;
      message = "puppetroid.devices.${name}.audioLink: the audio link carries the audio of calls, so it needs calls = true.";
    }) linked
    ++
      map
        (user: {
          assertion = !lib.elem user others;
          message = "puppetroid.devices.${lib.head (lib.attrNames linked)}.audioLink: ${user} runs a part of the audio link, so no operator and no adapter may be this user.";
        })
        [
          helper
          stack
        ];

    users.users = lib.genAttrs [ helper stack ] (name: {
      isSystemUser = true;
      group = name;
    });
    users.groups = lib.genAttrs [ helper stack ] (_: { });

    hardware.bluetooth = {
      enable = true;
      powerOnBoot = false;
      # bluetoothd takes each entry as a glob, so this one excludes every built-in plugin.
      disabledPlugins = [ "*" ];
      settings.General = {
        Name = audioLink.name;
        ControllerMode = "bredr";
        AlwaysPairable = false;
        Experimental = false;
        ReverseServiceDiscovery = false;
        RefreshDiscovery = false;
      };
    };

    # The last matching rule wins on the bus, so this file is read after the one that BlueZ ships.
    services.dbus.packages = lib.mkAfter [ policy ];

    systemd.services = {
      bluetooth = {
        # bluetoothd reads its config only when it starts, and nixpkgs does not restart it for a change.
        restartIfChanged = lib.mkForce true;
        restartTriggers = [ config.environment.etc."bluetooth/main.conf".source ];
        serviceConfig = {
          # A bluetoothd that is killed leaves the controller on, and the next one takes it over as it is.
          ExecStopPost = turnOff;
          LimitCORE = 0;
          # bluetoothd writes this line for each try to reach a phone that is away, and the helper writes the reason once.
          LogFilterPatterns = "~Unable to get .* SDP record";
          Restart = "on-failure";
          TimeoutStopSec = 5;
          WatchdogSec = 10;
        };
      };

      puppetroid.serviceConfig.ExecStartPost = [
        "${lib.getExe' pkgs.acl "setfacl"} -m u:${helper}:rw /run/puppetroid/audio.sock"
      ];

      puppetroid-audio = {
        description = "puppetroid audio helper";
        wantedBy = [ "multi-user.target" ];
        wants = [
          "bluetooth.service"
          "puppetroid-bluealsa.service"
        ];
        after = [
          "bluetooth.service"
          "puppetroid.service"
        ];
        startLimitIntervalSec = 0;
        # A helper that is left running through a deployment starts both again before systemd has read their new units.
        restartTriggers = [
          config.hardware.bluetooth.package
          config.systemd.units."bluetooth.service".unit
          config.systemd.units."puppetroid-bluealsa.service".unit
        ];
        serviceConfig = sandbox // {
          Type = "notify";
          ExecStart = "${lib.getExe cfg.audioHelper.package} /run/puppetroid/audio.sock";
          ExecStopPost = [
            (lib.getExe' cfg.audioHelper.package "puppetroid-audio-off")
            "+${restartStuck}"
          ];
          User = helper;
          Restart = "always";
          RestartSec = 1;
          WatchdogSec = 10;
        };
      };

      # systemd starts nothing again that BindsTo= stopped, so the helper pulls BlueALSA in and is bound to nothing.
      puppetroid-bluealsa = {
        description = "BlueALSA in the hands-free role for puppetroid";
        bindsTo = [ "puppetroid-audio.service" ];
        after = [
          "bluetooth.service"
          "puppetroid-audio.service"
        ];
        serviceConfig = sandbox // {
          Type = "dbus";
          BusName = "org.bluealsa";
          ExecStart = lib.concatStringsSep " " (
            [
              (lib.getExe bluealsa)
              "--loglevel=warning"
              "--profile=hfp-hf"
              "--initial-volume=100"
            ]
            ++ lib.optional (!audioLink.wideband) "--codec=-mSBC"
          );
          User = stack;
          Restart = "on-failure";
          StateDirectory = "bluealsa";
          RestrictAddressFamilies = [
            "AF_BLUETOOTH"
            "AF_UNIX"
          ];
        };
      };
    };

    system.checks = [
      (pkgs.runCommand "puppetroid-audio-link-policy"
        {
          nativeBuildInputs = [ pkgs.libxml2.bin ];
        }
        ''
          xmllint --noout ${policy}/share/dbus-1/system.d/*.conf
          for directory in $(xmllint --xpath '/busconfig/includedir/text()' ${
            config.environment.etc."dbus-1".source
          }/system.conf); do
            grep -lrsE '"org\.(bluez|bluealsa)"' "$directory" || true
          done | sed 's|.*/||' | uniq > found
          printf '%s\n' bluetooth.conf puppetroid-audio-link.conf > expected
          diff expected found || {
            echo "Only BlueZ's bus policy and then puppetroid's may name org.bluez or org.bluealsa."
            exit 1
          }
          touch "$out"
        ''
      )
    ];
  };
}
