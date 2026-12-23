{
  pkgs ? import (builtins.getFlake (toString ../..)).inputs.nixpkgs {
    system = "x86_64-linux";
    config = {
      allowUnfree = true;
      android_sdk.accept_license = true;
    };
  },
  emulator ? false,
}:
let
  inherit (pkgs) lib;
  btvirt = import ./btvirt.nix { inherit pkgs; };
  bluealsa = (pkgs.bluez-alsa.override { aacSupport = false; }).overrideAttrs (old: {
    buildInputs = old.buildInputs ++ [ pkgs.spandsp ];
    configureFlags = old.configureFlags ++ [
      (lib.enableFeature true "msbc")
      (lib.enableFeature true "debug")
      (lib.enableFeature true "cli")
    ];
  });
  py = pkgs.python3.withPackages (p: [ p.bumble ]);
  helperPy = pkgs.python3.withPackages (p: [ p.dbus-fast ]);
  code =
    pkgs.runCommand "code" { }
      "mkdir -p $out/puppetroid; cp -r ${../../src/puppetroid/adapter} $out/puppetroid/adapter; touch $out/puppetroid/__init__.py";
  sandbox = import ../../nix/modules/sandbox.nix;
  sshKeys = import "${pkgs.path}/nixos/tests/ssh-keys.nix" pkgs;
  policy = pkgs.writeTextDir "share/dbus-1/system.d/audio-link.conf" ''
    <!DOCTYPE busconfig PUBLIC "-//freedesktop//DTD D-BUS Bus Configuration 1.0//EN"
     "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">
    <busconfig>
      <policy context="default">
        <deny send_destination="org.bluez"/>
        <deny send_destination="org.bluealsa"/>
      </policy>
      <policy user="root">
        <allow send_destination="org.bluez"/>
      </policy>
      <policy user="bluealsa">
        <allow own="org.bluealsa"/>
        <allow send_destination="org.bluez"/>
      </policy>
      <policy user="helper">
        <allow send_destination="org.bluez" send_interface="org.bluez.Adapter1"/>
        <allow send_destination="org.bluez" send_interface="org.bluez.Device1"/>
        <allow send_destination="org.bluez" send_interface="org.bluez.AgentManager1"/>
        <allow send_destination="org.bluez" send_interface="org.freedesktop.DBus.Properties"/>
        <allow send_destination="org.bluez" send_interface="org.freedesktop.DBus.ObjectManager"/>
        <allow send_destination="org.bluealsa" send_interface="org.bluealsa.PCM1"/>
        <allow send_destination="org.bluealsa" send_interface="org.freedesktop.DBus.Properties"/>
        <allow send_destination="org.bluealsa" send_interface="org.freedesktop.DBus.ObjectManager"/>
      </policy>
    </busconfig>
  '';
  sdk =
    (pkgs.androidenv.composeAndroidPackages {
      platformVersions = [ "34" ];
      includeEmulator = true;
      includeSystemImages = true;
      systemImageTypes = [ "default" ];
      abiVersions = [ "x86_64" ];
    }).androidsdk;
  app =
    name:
    pkgs.callPackage ../../nix/packages/companion.nix {
      pname = name;
      app = ./. + "/${name}";
      testKeystore = ../../android/companion/test.keystore;
    };
  adbkey = pkgs.runCommand "test-adbkey" {
    nativeBuildInputs = [ pkgs.android-tools ];
  } "mkdir $out; HOME=$TMPDIR adb keygen $out/adbkey";
  android = {
    boot.kernelModules = [
      "kvm-amd"
      "kvm-intel"
    ];
    environment.systemPackages = [ pkgs.android-tools ];
    systemd.services.emulator = {
      wantedBy = [ "multi-user.target" ];
      environment = {
        ANDROID_SDK_ROOT = "${sdk}/libexec/android-sdk";
        ANDROID_USER_HOME = "/var/lib/emulator";
        ANDROID_AVD_HOME = "/var/lib/emulator/avd";
        HOME = "/var/lib/emulator";
        XDG_RUNTIME_DIR = "/run/emulator";
      };
      serviceConfig = {
        StateDirectory = "emulator";
        RuntimeDirectory = "emulator";
      };
      script = ''
        : > $HOME/.emulator_console_auth_token
        mkdir -p $ANDROID_AVD_HOME/phone.avd
        cp ${adbkey}/adbkey.pub $ANDROID_USER_HOME/adbkey.pub
        printf 'avd.ini.encoding=UTF-8\npath=%s/phone.avd\ntarget=android-34\n' $ANDROID_AVD_HOME > $ANDROID_AVD_HOME/phone.ini
        printf 'abi.type=x86_64\nhw.cpu.arch=x86_64\nhw.ramSize=2048\ndisk.dataPartition.size=2G\nimage.sysdir.1=system-images/android-34/default/x86_64/\ntarget=android-34\n' > $ANDROID_AVD_HOME/phone.avd/config.ini
        exec $ANDROID_SDK_ROOT/emulator/emulator -avd phone -no-window -no-audio -no-snapshot -no-boot-anim -gpu swiftshader_indirect -verbose
      '';
    };
    systemd.services.bridge = {
      wantedBy = [ "multi-user.target" ];
      after = [ "emulator.service" ];
      environment.XDG_RUNTIME_DIR = "/run/emulator";
      startLimitIntervalSec = 0;
      serviceConfig = {
        ExecStart = "${py}/bin/python ${./bridge.py}";
        Restart = "always";
        RestartSec = 2;
      };
    };
  };
  voice =
    pkgs.runCommand "voice"
      {
        nativeBuildInputs = [
          pkgs.sox
          pkgs.sbc
        ];
      }
      ''
        mkdir $out
        sox -n -r 16000 -c 1 -b 16 -e signed voice.au synth 7.5 sine 1000 vol 0.4
        sbcenc --msbc voice.au > $out/voice.msbc
        sox -n -r 8000 -c 1 -b 16 -e signed -t raw $out/voice.raw synth 7.5 sine 1000 vol 0.4
        ls -l $out; head -c 4 $out/voice.msbc | od -An -tx1
      '';
in
pkgs.testers.runNixOSTest {
  name = "audio-link";
  node.pkgsReadOnly = false;
  skipTypeCheck = true;
  skipLint = true;
  nodes.host.imports = lib.optional emulator android ++ [
    {
      virtualisation.memorySize = if emulator then 6144 else 2048;
      virtualisation.diskSize = 8192;
      virtualisation.cores = 4;
      boot.kernelModules = [ "hci_vhci" ];
      hardware.bluetooth = {
        enable = true;
        powerOnBoot = false;
        disabledPlugins = [ "*" ];
        settings.General = {
          Name = "puppetroid";
          AlwaysPairable = false;
          Experimental = false;
        };
      };
      services.dbus.packages = lib.mkAfter [ policy ];
      users.users =
        lib.genAttrs [ "bluealsa" "helper" "other" ] (n: {
          isSystemUser = true;
          group = n;
        })
        // lib.optionalAttrs (!emulator) {
          person = {
            isNormalUser = true;
            openssh.authorizedKeys.keys = [ sshKeys.snakeOilPublicKey ];
          };
        };
      services.openssh.enable = !emulator;
      users.groups = {
        bluealsa = { };
        helper = { };
        other = { };
      };
      environment.systemPackages = [
        pkgs.bluez
        pkgs.sbc
        pkgs.sox
        pkgs.strace
      ];
      systemd.services =
        lib.optionalAttrs (!emulator) {
          btvirt = {
            wantedBy = [ "multi-user.target" ];
            before = [ "bluetooth.service" ];
            serviceConfig = {
              ExecStart = "${btvirt}/bin/btvirt -l1 -s/run/btvirt";
              RuntimeDirectory = "btvirt";
            };
          };
          phone = {
            wantedBy = [ "multi-user.target" ];
            after = [ "btvirt.service" ];
            environment = {
              VOICE_MSBC = "${voice}/voice.msbc";
              VOICE_CVSD = "${voice}/voice.raw";
            };
            serviceConfig = {
              ExecStart = "${py}/bin/python ${./fake_phone.py} unix-client:/run/btvirt/bt-server-bredrle";
              RuntimeDirectory = "phone";
              Restart = "on-failure";
              RestartSec = 1;
            };
          };
          stranger = {
            after = [ "btvirt.service" ];
            environment = {
              VOICE_MSBC = "${voice}/voice.msbc";
              VOICE_CVSD = "${voice}/voice.raw";
              ME = "stranger";
            };
            serviceConfig = {
              ExecStart = "${py}/bin/python ${./fake_phone.py} unix-client:/run/btvirt/bt-server-bredrle";
              RuntimeDirectory = "stranger";
            };
          };
          "adapter@".serviceConfig = sandbox // {
            Type = "oneshot";
            User = "other";
            ExecStart = "${pkgs.python3}/bin/python ${./dial.py} %i 5";
          };
          "closed@".serviceConfig = sandbox // {
            Type = "oneshot";
            User = "other";
            ExecStart = "${pkgs.python3}/bin/python ${./dial.py} %i 5";
            SystemCallFilter = sandbox.SystemCallFilter ++ [ "~io_uring_setup:EPERM" ];
          };
        }
        // {
          bluetooth.serviceConfig = {
            WatchdogSec = 10;
            Restart = "on-failure";
          };
          bluealsa = {
            after = [
              "bluetooth.service"
              "helper.service"
            ];
            bindsTo = [ "helper.service" ];
            serviceConfig = sandbox // {
              Type = "dbus";
              BusName = "org.bluealsa";
              User = "bluealsa";
              ExecStart = "${bluealsa}/bin/bluealsa --loglevel=debug -p hfp-hf --initial-volume=100";
              Restart = "on-failure";
              StateDirectory = "bluealsa";
              RestrictAddressFamilies = [
                "AF_UNIX"
                "AF_BLUETOOTH"
              ];
              IPAddressDeny = "any";
            };
          };
          owner = {
            wantedBy = [ "multi-user.target" ];
            environment.PYTHONPATH = code;
            path = lib.optional emulator pkgs.android-tools;
            serviceConfig = {
              ExecStart = "${pkgs.python3}/bin/python ${./owner.py} /run/owner/audio.sock";
              RuntimeDirectory = "owner";
              ExecStartPost = "${pkgs.bash}/bin/sh -c 'until ${pkgs.coreutils}/bin/chown helper /run/owner/audio.sock; do ${pkgs.coreutils}/bin/sleep 0.1; done'";
            };
          };
          helper = {
            wantedBy = [ "multi-user.target" ];
            after = [
              "bluetooth.service"
              "owner.service"
            ];
            wants = [ "bluealsa.service" ];
            environment = {
              PYTHONPATH = code;
              WINDOW = if emulator then "120" else "20";
            };
            startLimitIntervalSec = 0;
            serviceConfig = sandbox // {
              User = "helper";
              ExecStart = "${helperPy}/bin/python ${./helper.py} /run/owner/audio.sock";
              ExecStopPost = "-${pkgs.systemd}/bin/busctl --timeout=5 set-property org.bluez /org/bluez/hci0 org.bluez.Adapter1 Powered b false";
              Type = "notify";
              NotifyAccess = "main";
              WatchdogSec = 10;
              Restart = "always";
              RestartSec = 1;
              RestrictAddressFamilies = [ "AF_UNIX" ];
              IPAddressDeny = "any";
            };
          };
        };
    }
  ];
  testScript = ''
    import os
    RESULTS = open(os.environ["out"] + "/results.txt", "w", buffering=1)
    KEY = "${adbkey}/adbkey"
    PY = "${pkgs.python3}/bin/python"
    LAG = "${pkgs.python3}/bin/python ${./lag.py}"
    ASK = "${pkgs.python3}/bin/python ${./ask.py}"
    HEARS = "${pkgs.python3}/bin/python ${./hears.py}"
  ''
  + (
    if emulator then
      import ./bond.nix {
        inherit py;
        dialer = app "dialer";
        voip = app "voip";
      }
    else
      import ./audio.nix { inherit sshKeys; }
  );
}
