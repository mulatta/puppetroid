{
  testers,
  runCommand,
  android-tools,
  androidenv,
  python3,
  writers,
  writeText,
  module,
  companion-test,
  puppetroid-adapter,
  puppetroid,
}:
let
  testPackage = "puppetroid.testapp";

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

  testOp = writeText "test-op.py" ''


    async def test_call(connection, args):
        return {
            "value": await connection.owner.op(
                connection.held(),
                lambda server: server.call(
                    args["method"], args["params"], args.get("timeout", 60)
                ),
            )
        }


    OPS["test.call"] = test_call
  '';

  leaseAdapter = writers.writePython3Bin "lease-adapter" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./lease-adapter.py
  );
in
testers.runNixOSTest {
  name = "puppetroid-lease";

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
        package = puppetroid.overridePythonAttrs {
          postInstall = ''
            cat ${testOp} >> $out/${python3.sitePackages}/puppetroid/socket.py
          '';
        };
        interval = 3600;
        environmentFile = "/etc/puppetroid.env";
        devices.phone.settings.global.puppetroid_test = "declared";
        adapters.test = {
          device = "phone";
          user = "test-adapter";
          requires = {
            idleScreen = "home";
            apps.${testPackage} = {
              state = "installed";
              apk = companion-test;
            };
          };
        };
      };

      users.users.test-adapter = {
        isSystemUser = true;
        group = "test-adapter";
      };
      users.groups.test-adapter = { };

      # adb scans emulator ports only when its server starts.
      systemd.services.puppetroid.wantedBy = lib.mkForce [ ];

      environment.etc."puppetroid.env".text = ''
        PUPPETROID_SERIAL_PHONE=emulator-5554
        ADB_VENDOR_KEYS=${adbkey}/adbkey
      '';

      environment.systemPackages = [
        pkgs.android-tools
        leaseAdapter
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
    import datetime as dt
    import json
    import shlex

    adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
    setting = f"{adb} shell settings get global puppetroid_test"
    installed = f"{adb} shell pm list packages ${testPackage}"
    info = ["test.call", {"method": "deviceInfo", "params": []}]
    ended = "run ended with 0 finding(s)"

    def swipe(steps, timeout=60):
        return ["test.call", {"method": "swipe", "params": [40, 300, 280, 300, steps], "timeout": timeout}]

    def processes():
        listing = machine.succeed(f"{adb} shell ps -A -o PID,ARGS")
        assert "app_process" in listing or "zygote" in listing, listing
        return [line for line in listing.splitlines() if "puppetroid.uiautomator.Main" in line]

    def touched():
        dump = machine.succeed(f"{adb} shell dumpsys input")
        assert "TouchStates" in dump, dump
        return "no displays touched" not in dump

    def front():
        return machine.succeed(f"{adb} shell dumpsys activity activities | grep -m1 ResumedActivity")

    def show_test_app():
        machine.succeed(f"{adb} shell am start -W -n ${testPackage}/.Type")
        assert "${testPackage}" in front(), front()

    def adapter(*steps):
        output = machine.succeed(f"runuser -u test-adapter -- lease-adapter {shlex.quote(json.dumps(steps))}")
        return [json.loads(line) for line in output.splitlines()]

    def start_adapter(name, *steps):
        machine.succeed(f"systemd-run --unit={name} -p User=test-adapter -p StandardOutput=file:/run/{name}.jsonl lease-adapter {shlex.quote(json.dumps(steps))}")

    def answers(name, count):
        machine.wait_until_succeeds(f"[ $(wc -l < /run/{name}.jsonl) -ge {count} ]", timeout=90)
        return [json.loads(line) for line in machine.succeed(f"cat /run/{name}.jsonl").splitlines()]

    def cursor():
        return json.loads(machine.succeed("journalctl -n 1 -o json"))["__CURSOR"]

    def owner_log(since):
        lines = machine.succeed(f"journalctl -u puppetroid --after-cursor={shlex.quote(since)} -o json").splitlines()
        return [(int(e["__REALTIME_TIMESTAMP"]) / 1e6, str(e["MESSAGE"])) for e in map(json.loads, lines)]

    def said(since, text):
        return [time for time, message in owner_log(since) if text in message]

    def wait_said(since, text):
        command = f"journalctl -u puppetroid --after-cursor={shlex.quote(since)} -o cat | grep -qF {shlex.quote(text)}"
        machine.wait_until_succeeds(command, timeout=300)

    def wait_restored():
        with machine.nested("waiting until the lease is over"):
            retry(lambda _: not processes() and not touched() and "auncher" in front(), timeout=dt.timedelta(seconds=90))

    machine.wait_for_unit("multi-user.target")
    machine.succeed("systemctl start emulator.service")
    machine.wait_for_console_text("Boot completed", timeout=900)
    start = cursor()
    machine.succeed("systemctl start puppetroid.service")

    with subtest("device.wait_ready returns only after the run that installs the app"):
        hello, ready = adapter(["device.wait_ready", {}])
        assert ended in machine.succeed("journalctl -u puppetroid -o cat"), owner_log(start)
        [run_ended] = said(start, ended)
        assert ready["ok"] and hello["time"] < run_ended <= ready["time"], (hello, run_ended, ready)
        assert "${testPackage}" in machine.succeed(installed)
        machine.succeed(f"{adb} shell settings put secure icon_blacklist clock")

    with subtest("an op works in a lease, and the end of the lease stops the server and goes home"):
        show_test_app()
        field = {"mask": 0x10, "childOrSibling": [], "childOrSiblingSelector": [], "className": "android.widget.EditText"}
        _, opened, device, typed, read, closed, late = adapter(
            ["lease.open", {}],
            info,
            ["test.call", {"method": "setText", "params": [field, "안녕하세요"]}],
            ["test.call", {"method": "getText", "params": [field]}],
            ["lease.close", {}],
            info,
        )
        assert opened["result"] == {"timeout": 60}, opened
        assert device["result"]["value"]["sdkInt"] == 34, device
        assert typed["result"]["value"] is True, typed
        assert read["result"]["value"] == "안녕하세요", read
        assert closed["result"] == {} and not late["ok"], (closed, late)
        wait_restored()
        assert machine.succeed(f"{adb} forward --list").strip() == ""

    with subtest("reconcile writes nothing during a lease and runs after it"):
        since = cursor()
        start_adapter("holder", ["lease.open", {}], info, ["sleep", 15], ["lease.close", {}])
        assert answers("holder", 3)[2]["ok"]
        machine.succeed(f"{setting.replace('get', 'put')} drifted")
        machine.succeed("systemctl reload puppetroid")
        wait_said(since, "reconcile requested (reload)")
        machine.sleep(5)
        assert machine.succeed(setting).strip() == "drifted"
        assert not said(since, "run ended") and processes()
        wait_said(since, ended)
        assert machine.succeed(setting).strip() == "declared"
        [lease_ended], [run_ended] = said(since, "lease of test ended"), said(since, "run ended")
        assert lease_ended < run_ended, owner_log(since)

    with subtest("a lease waits while reconcile runs"):
        since = cursor()
        machine.succeed(f"{adb} uninstall ${testPackage}")
        machine.succeed("systemctl reload puppetroid")
        wait_said(since, "reconcile requested (reload)")
        _, refused, opened = adapter(["lease.open", {"wait": 0}], ["lease.open", {}])
        assert not refused["ok"] and opened["ok"], (refused, opened)
        [run_ended], [lease_opened] = said(since, ended), said(since, "lease opened")
        assert refused["time"] < run_ended <= lease_opened, owner_log(since)
        assert "${testPackage}" in machine.succeed(installed)
        wait_restored()

    with subtest("an owner killed during a swipe leaves no server and no touch after the next owner's first run"):
        start_adapter("killed", ["lease.open", {}], swipe(4000))
        retry(lambda _: touched(), timeout=dt.timedelta(seconds=90))
        assert processes()
        since = cursor()
        machine.succeed("systemctl kill --kill-whom=main --signal=KILL puppetroid")
        wait_said(since, ended)
        assert not processes() and not touched(), (processes(), touched())

    with subtest("an op that times out is stopped on the phone before the next op"):
        show_test_app()
        start_adapter("abandoned", ["lease.open", {}], swipe(4000, timeout=8), info, ["sleep", 10])
        retry(lambda _: touched(), timeout=dt.timedelta(seconds=90))
        [first] = processes()
        _, _, swiped, device = answers("abandoned", 4)
        assert not swiped["ok"] and device["ok"], (swiped, device)
        [second] = processes()
        assert not touched() and second != first, (first, second)
        wait_restored()

    with subtest("a lease that times out during a swipe ends with no server, no touch, and the launcher in front"):
        show_test_app()
        since = cursor()
        start_adapter("slow", ["lease.open", {"timeout": 8}], swipe(2000), info)
        retry(lambda _: touched(), timeout=dt.timedelta(seconds=90))
        wait_said(since, "the lease timed out")
        assert touched() and processes()
        _, opened, swiped, late = answers("slow", 4)
        assert swiped["ok"] and swiped["time"] - opened["time"] > 8, (opened, swiped)
        assert not late["ok"] and "timed out" in late["error"], late
        wait_restored()

    with subtest("a CANCEL with no touch down changes nothing below the status bar"):
        def screen():
            machine.succeed(f"{adb} exec-out screencap > /tmp/screen")
            assert int(machine.succeed("stat -c %s /tmp/screen")) == 16 + 320 * 480 * 4
            return machine.succeed(f"tail -c +{16 + 320 * 24 * 4 + 1} /tmp/screen | sha256sum")

        machine.sleep(3)
        before = screen()
        machine.sleep(3)
        assert screen() == before, "the screen changes on its own"
        machine.succeed(f"{adb} shell input motionevent CANCEL 0 0")
        machine.sleep(3)
        assert screen() == before
        assert "auncher" in front()
  '';
}
