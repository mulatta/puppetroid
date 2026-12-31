{
  lib,
  testers,
  callPackage,
  android-tools,
  python3,
  apksigner,
  module,
  companion-test,
  name ? "companion",
  parts ? [
    "notifications"
    "texts"
  ],
  callApiLevel ? null,
}:
let
  apiLevel = if callApiLevel == null then "34" else toString callApiLevel;
  emulator = callPackage ./emulator.nix { inherit apiLevel; };
  together = callPackage ./together.nix { };
in
testers.runNixOSTest {
  name = "puppetroid-${name}";

  nodes.machine = {
    imports = [
      emulator.phone
      emulator.signing.node
      module
    ];

    # The phones of one check would share an address on a network between machines.
    virtualisation.vlans = [ ];

    puppetroid.enable = true;
    systemd.services.puppetroid.wantedBy = lib.mkForce [ ];

    environment.systemPackages = [
      android-tools
      apksigner
      python3
    ];

    environment.variables = {
      ADB_VENDOR_KEYS = "${emulator.adbkey}/adbkey";
      ANDROID_SERIAL = "emulator-5554";
    };

    systemd.services.emulator = {
      environment.HOME = "/var/lib/emulator";
      script = lib.mkBefore ''
        # An empty token lets adb emu use the console without authentication.
        : > $HOME/.emulator_console_auth_token'';
    };
  };

  testScript =
    { nodes, ... }:
    together {
      common = ''
        signed = "/var/lib/puppetroid/companion.apk"
        booted = "timeout 10 adb shell getprop sys.boot_completed | grep -x 1"
        sim_account = "timeout 30 adb shell dumpsys telecom | grep 'PhoneAccount: ComponentInfo{com.android.phone/[^ ]*}, [0-9]'"

        def has_the_sim():
            try:
                machine.wait_until_succeeds(sim_account, timeout=300)
            except Exception:
                return False
            return True

        machine.wait_for_unit("multi-user.target")

        with subtest("the owner signs the companion with the keystore that only root reads"):
            machine.succeed("install -m 0400 ${../../../android/companion/test.keystore} /run/companion.keystore")
            machine.succeed("printf android | install -m 0400 /dev/stdin /run/companion.password")
            machine.succeed("systemctl start puppetroid.service")
            machine.succeed("systemctl stop puppetroid.service")
            machine.succeed(f"apksigner verify --print-certs {signed} | grep -q 'SHA-256 digest: 72f03d6cabd8394d3a77727c9df6e00297eed631763cdcfbf42f58ed7dd803ee'")

        ${emulator.boot}
        machine.wait_until_succeeds(booted, timeout=300)
        ${lib.optionalString (callApiLevel == null) ''
          if not has_the_sim():
              print("Android registered no account for the SIM, so the emulator starts again")
              machine.succeed("systemctl stop emulator.service; rm -rf /var/lib/emulator/avd /var/lib/emulator/adbkey.pub; systemctl start emulator.service")
              machine.wait_until_succeeds(booted, timeout=900)
              assert has_the_sim(), "Android registered no account for the SIM after two boots, so no call can go out"
        ''}
        machine.succeed(f"adb install {signed}")
        machine.succeed("adb install ${companion-test}")
        ${lib.optionalString (lib.toInt apiLevel >= 33) ''
          machine.succeed("adb shell pm grant puppetroid.testapp android.permission.POST_NOTIFICATIONS")
        ''}
        machine.succeed("adb shell cmd notification allow_listener puppetroid.companion/puppetroid.companion.Listener")
        machine.wait_until_succeeds("adb logcat -d -s puppetroid:I | grep -q 'listener connected'", timeout=60)
      '';
      parts = lib.genAttrs (if callApiLevel == null then parts else [ "compatibility" ]) (part: ''
        machine.succeed("PYTHONPATH=${nodes.machine.puppetroid.package}/${python3.sitePackages} python3 ${../../../android/companion/host_check.py} ${../../../contract/internal/companion.json} ${
          if callApiLevel == null then part else apiLevel
        } >&2 || { adb logcat -d -s puppetroid Telecom AS.AudioService | tail -n 600 >&2; exit 1; }")
      '');
    };
}
