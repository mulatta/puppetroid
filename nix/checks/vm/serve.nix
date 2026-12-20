{
  testers,
  runCommand,
  android-tools,
  androidenv,
  module,
}:
let
  sdk =
    (androidenv.composeAndroidPackages {
      platformVersions = [ "34" ];
      includeEmulator = true;
      includeSystemImages = true;
      systemImageTypes = [ "default" ];
      abiVersions = [ "x86_64" ];
    }).androidsdk;

  adbkey = runCommand "test-adbkey" { nativeBuildInputs = [ android-tools ]; } ''
    mkdir $out
    HOME=$TMPDIR adb keygen $out/adbkey
  '';
in
testers.runNixOSTest {
  name = "puppetroid-serve";

  nodes.machine =
    { lib, pkgs, ... }:
    {
      imports = [ module ];

      virtualisation = {
        memorySize = 6144;
        cores = 4;
        diskSize = 8192;
      };
      boot.kernelModules = [
        "kvm-amd"
        "kvm-intel"
      ];

      puppetroid = {
        enable = true;
        interval = 20;
        adbKeyFile = "/etc/puppetroid-test/adbkey";
        devices.phone = {
          serialFile = "/etc/puppetroid-test/serial-phone";
          settings.global = {
            puppetroid_test = "declared";
            puppetroid_fight = "declared";
          };
          panel = "off";
          wifi.emulator = {
            security = "open";
            ssidFile = "/etc/puppetroid-test/wifi-emulator-ssid";
          };
        };
      };

      # adb scans emulator ports only when its server starts.
      systemd.services.puppetroid.wantedBy = lib.mkForce [ ];

      environment.etc = {
        "puppetroid-test/adbkey".source = "${adbkey}/adbkey";
        "puppetroid-test/serial-phone".text = "emulator-5554";
        "puppetroid-test/wifi-emulator-ssid".text = "AndroidWifi";
      };

      environment.systemPackages = [
        pkgs.android-tools
        pkgs.jq
      ];

      systemd.services.emulator = {
        environment = {
          ANDROID_SDK_ROOT = "${sdk}/libexec/android-sdk";
          ANDROID_USER_HOME = "/var/lib/emulator";
          ANDROID_AVD_HOME = "/var/lib/emulator/avd";
        };
        serviceConfig.StateDirectory = "emulator";
        script = ''
          mkdir -p $ANDROID_AVD_HOME/phone.avd
          cp ${adbkey}/adbkey.pub $ANDROID_USER_HOME/adbkey.pub
          cat > $ANDROID_AVD_HOME/phone.ini <<EOF
          avd.ini.encoding=UTF-8
          path=$ANDROID_AVD_HOME/phone.avd
          target=android-34
          EOF
          cat > $ANDROID_AVD_HOME/phone.avd/config.ini <<EOF
          abi.type=x86_64
          hw.cpu.arch=x86_64
          hw.ramSize=2048
          disk.dataPartition.size=2G
          image.sysdir.1=system-images/android-34/default/x86_64/
          target=android-34
          EOF
          exec $ANDROID_SDK_ROOT/emulator/emulator -avd phone -no-window -no-audio \
            -no-snapshot -no-boot-anim -gpu swiftshader_indirect
        '';
      };
    };

  testScript = ''
    adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
    get = f"{adb} shell settings get global puppetroid_test | grep -x declared"
    panel = f"{adb} shell dumpsys SurfaceFlinger --displays | grep -ix '    powerMode=off'"

    machine.wait_for_unit("multi-user.target")
    machine.succeed("udevadm verify /etc/udev/rules.d/99-local.rules")
    machine.succeed("systemctl start emulator.service")
    machine.wait_for_console_text("Boot completed", timeout=900)
    machine.succeed("systemctl start puppetroid.service")
    machine.succeed("stat -c %a /run/puppetroid/adb | grep -x 700")

    with subtest("a phone present at start is reconciled"):
        machine.wait_until_succeeds(get, timeout=300)
        machine.wait_until_succeeds("jq -e '.findings == []' /var/lib/puppetroid/phone/status.json", timeout=60)
        machine.fail("grep -q emulator-5554 /var/lib/puppetroid/phone/status.json")

    with subtest("a setting changed on the phone returns at the next scheduled run"):
        since = machine.succeed("date +%s").strip()
        machine.succeed(f"{adb} shell settings put global puppetroid_test drifted")
        machine.wait_until_succeeds(get, timeout=120)
        machine.succeed(f"journalctl -u puppetroid --since @{since} | grep -q 'phone: reconcile requested (interval)'")

    with subtest("a declared network is suggested and a stray one goes"):
        suggested = f"{adb} shell cmd wifi list-suggestions"
        machine.wait_until_succeeds(f"{suggested} | grep -q '^AndroidWifi '", timeout=60)
        machine.succeed(f"echo 'cmd wifi add-suggestion stray wpa2 strayphrase' | {adb} shell")
        machine.wait_until_succeeds(f"! {suggested} | grep -q '^stray '", timeout=60)

    with subtest("a panel declared off is off"):
        machine.wait_until_succeeds(panel, timeout=60)

    with subtest("a panel that the phone turns on goes off again within seconds"):
        since = machine.succeed("date +%s").strip()
        machine.succeed(f"{adb} shell input keyevent KEYCODE_POWER")
        machine.sleep(3)
        machine.succeed(f"{adb} shell input keyevent KEYCODE_POWER")
        machine.wait_until_fails(panel, timeout=30)
        machine.wait_until_succeeds(panel, timeout=60)
        machine.succeed(f"journalctl -u puppetroid --since @{since} | grep -q 'phone: reconcile requested (panel)'")

    with subtest("a reconnected phone is reconciled at once"):
        machine.succeed(f"{adb} shell settings put global puppetroid_test drifted")
        since = machine.succeed("date +%s").strip()
        machine.succeed(f"{adb} reconnect")
        machine.wait_until_succeeds(get, timeout=60)
        machine.succeed(f"journalctl -u puppetroid --since @{since} | grep -q 'phone: reconcile requested (connected)'")

    with subtest("an item that the phone changes after each run reaches REVERTED"):
        ended = "journalctl -u puppetroid -o cat | grep -c 'phone: run ended'"
        for _ in range(5):
            runs = int(machine.succeed(ended))
            machine.wait_until_succeeds(f"[ $({ended}) -gt {runs} ]", timeout=60)
            machine.succeed(f"{adb} shell settings put global puppetroid_fight drifted")
        machine.wait_until_succeeds(
            "jq -e '.findings[] | select(.reason == \"REVERTED\" and .path == \"settings.global.puppetroid_fight\")' "
            "/var/lib/puppetroid/phone/status.json",
            timeout=60,
        )
        machine.succeed(f"{adb} shell settings get global puppetroid_fight | grep -x drifted")
  '';
}
