{
  testers,
  callPackage,
  module,
}:
let
  emulator = callPackage ./emulator.nix { };
in
testers.runNixOSTest {
  name = "puppetroid-serve";

  nodes.machine =
    { pkgs, ... }:
    {
      imports = [
        emulator.phone
        emulator.owner
        module
      ];

      puppetroid = {
        interval = 20;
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

      environment.etc."puppetroid-test/wifi-emulator-ssid".text = "AndroidWifi";

      environment.systemPackages = [
        pkgs.android-tools
        pkgs.jq
      ];
    };

  testScript = ''
    adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
    get = f"{adb} shell settings get global puppetroid_test | grep -x declared"
    panel = f"{adb} shell dumpsys SurfaceFlinger --displays | grep -ix '    powerMode=off'"

    machine.wait_for_unit("multi-user.target")
    machine.succeed("udevadm verify /etc/udev/rules.d/99-local.rules")
    ${emulator.boot}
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
