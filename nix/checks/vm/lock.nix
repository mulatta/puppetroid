{
  testers,
  runCommand,
  android-tools,
  androidenv,
  writers,
  writeText,
  module,
  companion-test,
  puppetroid-adapter,
}:
let
  testPackage = "puppetroid.testapp";
  pin = "1234";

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

  trial = writeText "unplug-trial.sh" ''
    start=$(cut -d" " -f1 /proc/uptime)
    cmd battery unplug
    polls=1
    until dumpsys window | grep -q isKeyguardShowing=true; do
      polls=$((polls + 1))
      [ "$polls" -le 500 ] || exit 1
    done
    end=$(cut -d" " -f1 /proc/uptime)
    echo "$start $end $polls"
  '';

  testAdapter = writers.writePython3Bin "test-adapter" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./helpers/test-adapter.py
  );
in
testers.runNixOSTest {
  name = "puppetroid-lock";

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
        interval = 30;
        adbKeyFile = "/etc/puppetroid-test/adbkey";
        companion = {
          keystoreFile = "/run/companion.keystore";
          keystorePasswordFile = "/run/companion.password";
        };
        devices.phone = {
          serialFile = "/etc/puppetroid-test/serial-phone";
          unlistedApps = "remove";
          lockOnUnplug = true;
        };
        adapters.test = {
          device = "phone";
          user = "test-adapter";
          claims = [ "notifications/${testPackage}" ];
          requires.apps = {
            "com.android.shell".notifications = true;
            ${testPackage} = {
              state = "installed";
              apk = companion-test;
              permissions."android.permission.POST_NOTIFICATIONS" = "grant";
            };
          };
        };
      };

      specialisation.off.configuration = {
        puppetroid.devices.phone.lockOnUnplug = lib.mkForce false;
        puppetroid.adapters = lib.mkForce { };
      };

      users.users.test-adapter = {
        isSystemUser = true;
        group = "test-adapter";
      };
      users.groups.test-adapter = { };

      # adb scans emulator ports only when its server starts.
      systemd.services.puppetroid.wantedBy = lib.mkForce [ ];

      systemd.services.test-adapter = {
        after = [ "puppetroid.service" ];
        requires = [ "puppetroid.service" ];
        serviceConfig = {
          User = "test-adapter";
          Group = "test-adapter";
          StateDirectory = "test-adapter";
          ExecStart = "${testAdapter}/bin/test-adapter /var/lib/test-adapter/events.jsonl ${testPackage}";
        };
      };

      environment.etc = {
        "puppetroid-test/adbkey".source = "${adbkey}/adbkey";
        "puppetroid-test/serial-phone".text = "emulator-5554";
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
    import math

    adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
    events = "/var/lib/test-adapter/events.jsonl"
    admin = "puppetroid.companion/.Admin"
    active = f"{adb} shell dumpsys device_policy | grep -q '^ *{admin}:$'"
    showing = f"{adb} shell dumpsys window | grep -q isKeyguardShowing=true"
    hidden = f"{adb} shell dumpsys window | grep -q isKeyguardShowing=false"
    status = "/var/lib/puppetroid/phone/status.json"

    def received(text):
        return f"jq 'select(.text == \"{text}\")' {events} | jq -s length"

    def unlock():
        machine.succeed(f"{adb} shell cmd battery reset")
        machine.succeed(f"{adb} shell input keyevent KEYCODE_WAKEUP")
        if machine.execute(showing)[0] == 0:
            machine.succeed(f"{adb} shell wm dismiss-keyguard")
            machine.sleep(1)
            machine.succeed(f"{adb} shell input text ${pin}")
            machine.succeed(f"{adb} shell input keyevent KEYCODE_ENTER")
        machine.wait_until_succeeds(hidden, timeout=20)

    machine.wait_for_unit("multi-user.target")
    machine.succeed("systemctl start emulator.service")
    machine.wait_for_console_text("Boot completed", timeout=900)
    machine.succeed("install -m 0400 ${../../../android/companion/test.keystore} /run/companion.keystore")
    machine.succeed("printf android | install -m 0400 /dev/stdin /run/companion.password")
    machine.succeed("systemctl start puppetroid.service")

    with subtest("the run makes the companion a device admin"):
        machine.wait_until_succeeds(active, timeout=300)
        machine.wait_until_succeeds(f"jq -e '.findings == []' {status}", timeout=120)
        machine.succeed(f"{adb} shell locksettings set-pin ${pin}")
        machine.succeed("systemctl start test-adapter.service")
        machine.wait_until_succeeds(f"jq -e 'select(.subscribed)' {events}", timeout=300)

    with subtest("cmd battery unplug reaches the companion, which locks the phone"):
        unlock()
        machine.succeed(f"{adb} shell dumpsys battery | grep -q 'AC powered: true'")
        machine.succeed(f"{adb} logcat -c")
        machine.succeed(f"{adb} shell cmd battery unplug")
        machine.wait_until_succeeds(showing, timeout=10)
        machine.succeed(f"{adb} logcat -d -s puppetroid:I | grep -q 'power disconnected, locked'")

    with subtest("with the keyguard showing, a notification and a reply still pass"):
        machine.succeed(showing)
        machine.succeed(f"{adb} shell \"cmd notification post -t title locked '잠금 중'\"")
        machine.wait_until_succeeds(f"[ $({received('잠금 중')}) -ge 1 ]", timeout=30)
        machine.succeed(f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Post")
        machine.wait_until_succeeds(f"jq -e 'select(.reply.outcome == \"executed\")' {events}", timeout=60)
        machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp | grep -q '답장 확인'", timeout=30)
        machine.succeed(showing)

    with subtest("ten unplugs show the keyguard, 95% within 2 seconds"):
        machine.succeed(f"{adb} push ${trial} /data/local/tmp/unplug-trial.sh")
        latencies = []
        for i in range(10):
            unlock()
            start, end, polls = machine.succeed(f"{adb} shell sh /data/local/tmp/unplug-trial.sh").split()
            latency = float(end) - float(start)
            latencies.append(latency)
            print(f"trial {i + 1}: {latency:.2f} s, {polls} polls of dumpsys window")
        p95 = sorted(latencies)[math.ceil(0.95 * len(latencies)) - 1]
        print(f"unplug to keyguard: {', '.join(f'{t:.2f}' for t in latencies)} s, p95 {p95:.2f} s")
        assert p95 <= 2.0, f"p95 {p95:.2f} s is above 2 seconds"

    with subtest("turning the option off removes the admin, then the companion"):
        unlock()
        machine.succeed("systemctl stop test-adapter.service")
        machine.succeed("/run/current-system/specialisation/off/bin/switch-to-configuration test")
        machine.wait_until_fails(active, timeout=120)
        machine.wait_until_succeeds(f"! {adb} shell pm list packages puppetroid.companion | grep -q .", timeout=120)
        machine.wait_until_succeeds(f"jq -e '.findings == []' {status}", timeout=120)

    with subtest("without the admin, an unplug leaves the phone unlocked"):
        machine.succeed(f"{adb} shell cmd battery reset")
        machine.succeed(f"{adb} shell input keyevent KEYCODE_WAKEUP")
        machine.succeed(f"{adb} shell cmd battery unplug")
        machine.sleep(3)
        machine.succeed(hidden)
  '';
}
