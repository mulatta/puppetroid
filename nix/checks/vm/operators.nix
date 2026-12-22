{
  lib,
  testers,
  runCommand,
  android-tools,
  androidenv,
  python3,
  writeShellApplication,
  module,
  companion-test,
  puppetroid-adapter,
}:
let
  testPackage = "puppetroid.testapp";
  token = "an-api-token-made-for-this-test";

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

  sources = lib.fileset.toSource {
    root = ../../../tests/adapter/chat;
    fileset = lib.fileset.unions [
      ../../../tests/adapter/chat/adapter.py
      ../../../tests/adapter/chat/invented.py
      ../../../tests/adapter/chat/invented.toml
    ];
  };

  invented = writeShellApplication {
    name = "puppetroid-invented";
    text = ''
      exec ${python3.withPackages (_: [ puppetroid-adapter ])}/bin/python3 ${sources}/adapter.py "$@"
    '';
  };
in
testers.runNixOSTest {
  name = "puppetroid-operators";

  nodes.machine =
    { lib, pkgs, ... }:
    {
      imports = [ module ];
      environment.systemPackages = [
        pkgs.android-tools
        pkgs.curl
      ];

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
        adbKeyFile = "/etc/puppetroid-test/adbkey";
        companion = {
          keystoreFile = "/run/companion.keystore";
          keystorePasswordFile = "/run/companion.password";
        };
        devices.phone.serialFile = "/etc/puppetroid-test/serial-phone";
        operators = [ "alice" ];
        adapters.invented = {
          device = "phone";
          package = invented;
          claims = [ "notifications/${testPackage}" ];
          requires.apps.${testPackage} = {
            state = "installed";
            apk = companion-test;
            permissions."android.permission.POST_NOTIFICATIONS" = "grant";
          };
          chat = {
            enable = true;
            clients.first = {
              tokenHash = "sha256:${builtins.hashString "sha256" token}";
              send = true;
            };
          };
        };
      };

      users.users = {
        alice.isNormalUser = true;
        mallory.isNormalUser = true;
        carol.isNormalUser = true;
      };
      services.openssh.enable = true;

      # adb scans emulator ports only when its server starts.
      systemd.services.puppetroid.wantedBy = lib.mkForce [ ];
      systemd.services.puppetroid-invented.wantedBy = lib.mkForce [ ];

      environment.etc = {
        "puppetroid-test/adbkey".source = "${adbkey}/adbkey";
        "puppetroid-test/serial-phone".text = "emulator-5554";
      };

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
    ${builtins.readFile ./helpers/audit-check.py}

    import re
    import shlex

    sdk = ["getprop", "ro.build.version.sdk"]
    script = 'getprop ro.build.version.sdk\necho "args: $#"\n'

    def as_user(user, command):
        return f"runuser -u {user} -- {command}"

    def kept():
        return [json.loads(line) for line in ledger(machine)]

    def with_script(user, command, typed=script):
        return as_user(user, f"sh -c {shlex.quote(command + chr(10) + typed + 'EOF')}")

    machine.wait_for_unit("multi-user.target")
    machine.succeed("systemctl start emulator.service")
    machine.wait_for_console_text("Boot completed", timeout=900)
    machine.succeed("install -m 0400 ${../../../android/companion/test.keystore} /run/companion.keystore")
    machine.succeed("printf android | install -m 0400 /dev/stdin /run/companion.password")
    machine.succeed("systemctl start puppetroid.service puppetroid-invented.service")
    machine.wait_for_unit("puppetroid-invented.service")
    alice = machine.succeed("id -u alice").strip()

    with subtest("an operator runs a command on the phone without root"):
        output = machine.succeed(as_user("alice", "puppetroid shell -- getprop ro.build.version.sdk"))
        assert output.strip() == "34", output
        status, _ = machine.execute(as_user("alice", "puppetroid shell phone -- sh -c 'exit 3'"))
        assert status == 3, status

    with subtest("an operator runs a script from a here-document"):
        output = machine.succeed(with_script("alice", "puppetroid shell <<'EOF'"))
        assert output == "34\nargs: 0\n", output
        output = machine.succeed(with_script("alice", "puppetroid shell -i -- sh -s one two <<'EOF'"))
        assert output == "34\nargs: 2\n", output

    with subtest("the command leaves a maintenance record without its output"):
        check_audit(machine, f"cli:{alice}", lambda: Counter(), {"maintenance"}, [])
        records = [json.loads(line) for line in machine.succeed("journalctl -t puppetroid-audit -o cat").splitlines()]
        shells = [r for r in records if r["kind"] == "maintenance"]
        assert [(r["peer"], r["device"], r["op"], r["args"], r["result"]) for r in shells] == [
            (f"cli:{alice}", "phone", "device.shell", {"argv": sdk}, "exit 0"),
            (f"cli:{alice}", "phone", "device.shell", {"argv": ["sh", "-c", "exit 3"]}, "exit 3"),
            (f"cli:{alice}", "phone", "device.shell", {"argv": ["sh"], "stdin": script}, "exit 0"),
            (f"cli:{alice}", "phone", "device.shell", {"argv": ["sh", "-s", "one", "two"], "stdin": script}, "exit 0"),
        ], shells
        assert all(set(r) == {"id", "time", "prev", "kind", "peer", "device", "op", "args", "result", "ms", "adb"} for r in shells), shells
        commands = {r["id"]: r for r in records if r["kind"] == "adb"}
        for shell in shells:
            ran = [commands[i] for i in shell["adb"]]
            assert [r["argv"] for r in ran] == [["get-state"], ["shell", *shell["args"]["argv"]]], ran
            assert all("parent" not in r and r["id"] < shell["id"] for r in ran), ran

    with subtest("a user who is no operator and an adapter's user get no shell"):
        refused = machine.fail(as_user("mallory", "puppetroid shell -- id 2>&1"))
        assert "Permission denied" in refused, refused
        machine.fail(as_user("puppetroid-invented", "puppetroid shell -- id"))

    with subtest("a user whose hosts.json names an operator's ssh runs the shell as that operator"):
        machine.wait_for_unit("sshd.service")
        machine.succeed(
            as_user("carol", "mkdir -p /home/carol/.ssh /home/carol/.config/puppetroid"),
            as_user("carol", 'ssh-keygen -q -t ed25519 -N "" -f /home/carol/.ssh/id_ed25519'),
            "install -d -m 0700 -o alice -g users /home/alice/.ssh",
            "install -m 0600 -o alice -g users /home/carol/.ssh/id_ed25519.pub /home/alice/.ssh/authorized_keys",
            "ssh-keyscan -t ed25519 localhost > /home/carol/.ssh/known_hosts",
            "chown carol /home/carol/.ssh/known_hosts",
        )
        hosts = {"default": "phone-host", "hosts": {"phone-host": {"ssh": "alice@localhost"}}}
        machine.succeed(f"echo {shlex.quote(json.dumps(hosts))} | runuser -u carol -- tee /home/carol/.config/puppetroid/hosts.json")
        output = machine.succeed(as_user("carol", "puppetroid shell -- getprop ro.build.version.sdk"))
        assert output.strip() == "34", output
        output = machine.succeed(with_script("carol", "puppetroid shell <<'EOF'"))
        assert output == "34\nargs: 0\n", output
        status, _ = machine.execute(as_user("carol", "puppetroid shell -- sh -c 'exit 3'"))
        assert status == 3, status
        refused = machine.fail(as_user("carol", "puppetroid --local shell -- id 2>&1"))
        assert "Permission denied" in refused, refused
        records = [json.loads(line) for line in machine.succeed("journalctl -t puppetroid-audit -o cat").splitlines()]
        shells = [r for r in records if r["kind"] == "maintenance"][-3:]
        assert [(r["peer"], r["args"], r["result"]) for r in shells] == [
            (f"cli:{alice}", {"argv": sdk}, "exit 0"),
            (f"cli:{alice}", {"argv": ["sh"], "stdin": script}, "exit 0"),
            (f"cli:{alice}", {"argv": ["sh", "-c", "exit 3"]}, "exit 3"),
        ], shells

    with subtest("an operator's run opens the app, waits, taps and reads inside one lease"):
        ids = "${testPackage}:id"
        one_line = f'd.app_start("${testPackage}"); send = d(resourceId="{ids}/send"); print(send.wait(timeout=20)); send.click(); print(send.get_text())'
        typed = "\n".join([
            'd.app_start("${testPackage}")',
            f'send = d(resourceId="{ids}/send")',
            "assert send.wait(timeout=20)",
            f'd(resourceId="{ids}/field").set_text("달걀")',
            "send.click()",
            f'shown = d(resourceId="{ids}/shown", text="달걀")',
            "print(shown.wait(timeout=20), shown.get_text())",
            "print(len(d.nodes()))",
            "",
        ])
        output = machine.succeed(as_user("alice", f"puppetroid run -c {shlex.quote(one_line)}"))
        assert output == "True\n보내기\n", output
        said, count = machine.succeed(with_script("alice", "puppetroid run --lease 300 phone <<'EOF'", typed)).splitlines()
        assert said == "True 달걀" and int(count) > 0, (said, count)

        records = kept()
        runs = [r for r in records if r["kind"] == "maintenance" and r["op"] == "lease.open"]
        assert [(r["peer"], r["device"], r["args"], r["result"]) for r in runs] == [
            (f"cli:{alice}", "phone", {"script": one_line}, "ok"),
            (f"cli:{alice}", "phone", {"script": typed, "timeout": 300}, "ok"),
        ], runs
        opened = [r["timeout"] for r in records if r["kind"] == "lease" and r["event"] == "opened" and r["peer"] == f"cli:{alice}"]
        assert opened[-2:] == [60, 300], opened
        tap, wait, close = "input.tap", "screen.wait", "lease.close"
        sent = [[r["op"] for r in records if r.get("ref") == f"run:{run['id']}"] for run in runs]
        assert sent == [
            ["app.start", wait, tap, wait, close],
            ["app.start", wait, "input.text", tap, wait, wait, "screen.read", close],
        ], sent
        screen = [r for r in records if r["kind"] == "op" and r["peer"] == f"cli:{alice}" and r["op"].split(".")[0] in ("lease", "app", "screen", "input")]
        assert all(r["device"] == "phone" and r["ref"] in [f"run:{run['id']}" for run in runs] for r in screen), screen
        assert "달걀" not in json.dumps(screen, ensure_ascii=False), screen

    with subtest("a run that fails midway closes its lease, and the next run gets the turn"):
        failing = 'd(text="없는 글").click(); d.press("home")'
        status, output = machine.execute(as_user("alice", f"puppetroid run -c {shlex.quote(failing)} 2>&1"))
        assert status == 1 and "input.tap failed: no_match" in output, (status, output)
        machine.succeed(as_user("alice", "puppetroid run -c 'd.press(\"home\")'"))
        records = kept()
        failed, home = [r for r in records if r["kind"] == "maintenance" and r["op"] == "lease.open"][-2:]
        assert failed["args"] == {"script": failing}, failed
        sent = [[(r["op"], r["result"]) for r in records if r.get("ref") == f"run:{run['id']}"] for run in (failed, home)]
        assert sent == [
            [("input.tap", "failed: no_match"), ("lease.close", "ok")],
            [("input.key", "done"), ("lease.close", "ok")],
        ], sent
        leases = [(r["event"], r.get("why")) for r in records if r["kind"] == "lease" and r["peer"] == f"cli:{alice}"]
        assert leases == [("opened", None), ("ended", "the lease was closed")] * 4, leases

    with subtest("a run through hosts.json travels to the host and runs as the operator there"):
        output = machine.succeed(as_user("carol", "puppetroid run -c 'print(len(d.nodes()) > 0)'"))
        assert output == "True\n", output
        refused = machine.fail(as_user("carol", "puppetroid --local run -c 'd.press(\"home\")' 2>&1"))
        assert "Permission denied" in refused, refused
        records = kept()
        last = [r for r in records if r["kind"] == "maintenance"][-1]
        assert (last["peer"], last["op"], last["result"]) == (f"cli:{alice}", "lease.open", "ok"), last

    with subtest("an operator's run scrolls the test app to a line below the fold"):
        start = ['d.app_start("${testPackage}")', f'assert d(resourceId="{ids}/send").wait(timeout=20)']
        typed = "\n".join([
            *start,
            'page = d(className="android.widget.ScrollView")',
            'line = d(text="줄 60")',
            "hidden = line.exists()",
            'found = page.scroll.to(text="줄 60")',
            "shown = line.exists()",
            *start,
            'print(hidden, found, shown, page.scroll.to(text="줄 999"))',
            "",
        ])
        output = machine.succeed(with_script("alice", "puppetroid run <<'EOF'", typed))
        assert output == "False True True False\n", output
        records = kept()
        run = [r for r in records if r["kind"] == "maintenance" and r["op"] == "lease.open"][-1]
        scrolls = [r for r in records if r.get("ref") == f"run:{run['id']}" and r["op"] == "screen.scroll"]
        assert [(r["args"]["container"], r["result"]) for r in scrolls] == [({"class": "android.widget.ScrollView"}, result) for result in ("found", "not found")], scrolls
        assert "줄 60" not in json.dumps(scrolls, ensure_ascii=False), scrolls

    with subtest("an operator's run scrolls a sideways list and a pager only across"):
        typed = "\n".join([
            'd.app_start("${testPackage}", url="puppetroid-side://cards")',
            'assert d(text="칸 1").wait(timeout=20)',
            f'strip, pager = d(resourceId="{ids}/strip"), d(resourceId="{ids}/pager")',
            'print(d(text="칸 30").exists(), strip.scroll.to(text="칸 30"), strip.scroll.horiz.to(text="칸 30"), d(text="칸 30").exists())',
            'print(d(text="쪽 3").exists(), pager.scroll.horiz.to(text="쪽 3"), d(text="쪽 3").exists(), d(text="쪽 1").exists())',
            "",
        ])
        output = machine.succeed(with_script("alice", "puppetroid run <<'EOF'", typed))
        assert output == "False False True True\nFalse True True False\n", output
        records = kept()
        run = [r for r in records if r["kind"] == "maintenance" and r["op"] == "lease.open"][-1]
        scrolls = [r for r in records if r.get("ref") == f"run:{run['id']}" and r["op"] == "screen.scroll"]
        assert [(r["args"]["direction"], r["result"]) for r in scrolls] == [("vertical", "not found"), ("horizontal", "found"), ("horizontal", "found")], scrolls

    with subtest("an operator's run waits until a screen that draws comes to rest"):
        adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
        machine.succeed(f"{adb} logcat -c")
        draw = "puppetroid-draw://lines?every=300&count="
        typed = "\n".join([
            "import time",
            f'd.app_start("${testPackage}", url="{draw}7")',
            "began = time.monotonic()",
            "rested = d.wait_idle(timeout=10)",
            "waited = time.monotonic() - began",
            "d.click(160, 400)",
            'drawn = sum(1 for node in d.nodes() if node["text"].startswith("칸"))',
            f'd.app_start("${testPackage}", url="{draw}20")',
            "began = time.monotonic()",
            "busy = d.wait_idle(timeout=2)",
            "cut = time.monotonic() - began",
            "print(rested, drawn, busy, round(waited, 3), round(cut, 3))",
            "",
        ])
        rested, drawn, busy, waited, cut = machine.succeed(with_script("alice", "puppetroid run <<'EOF'", typed)).split()
        assert (rested, drawn, busy) == ("True", "7", "False"), (rested, drawn, busy)
        assert float(waited) < 10 and float(cut) < 2.5, (waited, cut)
        logged = machine.succeed(f"{adb} logcat -d -s PuppetroidTestApp:I -v raw")
        events = [(kind, int(at)) for kind, at in re.findall(r"draw: (start|line \d+|touch) at (\d+)", logged)]
        second = [kind for kind, _ in events].index("start", 1)
        first = dict(events[:second])
        last, touched = first["line 7"], first["touch"]
        assert touched - last >= 1000, events
        print(f"rest: the 7 lines took {last - first['start']} ms, the wait {waited} s after app.start answered, the tap came {touched - last} ms after the last line; a screen still drawing gave up after {cut} s of 2")

    with subtest("an operator's run reads the window, the app in front and a toast"):
        typed = "\n".join([
            "import time",
            *start,
            "print(d.last_toast)",
            f'd(resourceId="{ids}/toast").click()',
            "time.sleep(2)",
            "print(d.last_toast)",
            "print(d.app_current()['package'], d.info['displayRotation'], *d.window_size())",
            "",
        ])
        output = machine.succeed(with_script("alice", "puppetroid run <<'EOF'", typed))
        before, toast, window = output.splitlines()
        package, rotation, width, height = window.split()
        assert (before, toast, package, rotation) == ("None", "자리가 찼습니다", "${testPackage}", "0"), output
        size = machine.succeed("ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554 shell wm size")
        print(f"screen.info gave {width}x{height}; wm size gave {size.strip()}")
        records = kept()
        run = [r for r in records if r["kind"] == "maintenance" and r["op"] == "lease.open"][-1]
        reads = [(r["op"], r["args"], r["result"]) for r in records if r.get("ref") == f"run:{run['id']}" and r["op"] in ("screen.info", "screen.toast")]
        assert reads == [("screen.toast", {}, "ok"), ("screen.toast", {}, "ok"), *[("screen.info", {}, "ok")] * 3], reads
        assert "찼습니다" not in json.dumps(records, ensure_ascii=False), reads

    with subtest("--direct is refused while the owner runs"):
        for command in ["puppetroid observe --direct 2>&1", as_user("alice", "puppetroid plan --direct 2>&1")]:
            refused = machine.fail(command)
            assert "the owner runs" in refused, refused
        refused = machine.fail(as_user("mallory", "puppetroid observe --direct 2>&1"))
        assert "Permission denied" in refused, refused

    with subtest("an operator observes, plans and applies through the running owner"):
        adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
        notifications = "android.permission.POST_NOTIFICATIONS"
        observed = json.loads(machine.succeed(as_user("alice", "puppetroid observe --package ${testPackage}")))
        assert observed["permissions"]["${testPackage}"][notifications] == "grant", observed
        machine.succeed(f"{adb} shell pm revoke ${testPackage} {notifications}")
        status, planned = machine.execute(as_user("alice", "puppetroid plan"))
        assert status == 2 and f"phone: grant permissions.${testPackage}.{notifications}" in planned, (status, planned)
        status, applied = machine.execute(as_user("alice", "puppetroid apply"))
        assert (status, applied) == (0, "phone: converged\n"), (status, applied)
        status, planned = machine.execute(as_user("alice", "puppetroid plan phone"))
        assert (status, planned) == (0, "phone: no changes\n"), (status, planned)

        records = [json.loads(line) for line in machine.succeed("journalctl -t puppetroid-audit -o cat").splitlines()]
        mine = [r for r in records if r["kind"] == "op" and r["peer"] == f"cli:{alice}" and r["op"].startswith("device.")]
        assert [(r["op"], r["device"], r["result"], r.get("count")) for r in mine] == [
            ("device.observe", "phone", "ok", None),
            ("device.plan", "phone", "ok", 0),
            ("device.reconcile", "phone", "ok", 0),
            ("device.plan", "phone", "ok", 0),
        ], mine
        observe, plan, reconcile, _ = mine
        assert observe["args"] == {"packages": ["${testPackage}"]}, observe
        by_id = {r["id"]: r for r in records}
        for read in (observe, plan):
            assert read["adb"] and all(by_id[i]["kind"] == "adb" and "parent" not in by_id[i] for i in read["adb"]), read
        start = by_id[reconcile["run"]]
        assert (start["kind"], start["device"], start["event"]) == ("run", "phone", "start"), start
        ends = [r for r in records if r["kind"] == "run" and r["event"] == "end" and start["id"] < r["id"] < reconcile["id"]]
        assert ends and ends[0]["findings"] == 0, ends
        grants = [r["argv"] for r in records if r["kind"] == "adb" and r.get("parent") == start["id"]]
        assert ["shell", "pm", "grant", "--user", "0", "${testPackage}", notifications] in grants, grants

        refused = machine.fail(as_user("mallory", "puppetroid plan 2>&1"))
        assert "Permission denied" in refused, refused
        refused = machine.fail(as_user("puppetroid-invented", "puppetroid apply 2>&1"))
        assert "converged" not in refused, refused

    with subtest("an operator runs the adapter's CLI, and the store stays the adapter's"):
        machine.succeed(as_user("alice", "puppetroid-invented chats list"))
        machine.succeed(as_user("alice", "puppetroid-invented chats allow 5550100"))
        listed = machine.succeed(as_user("alice", "puppetroid-invented chats list"))
        assert listed.split("\t")[:2] == ["5550100", "allowed"], listed
        owner = machine.succeed("stat -c '%U %a' /var/lib/puppetroid-invented/state.db").strip()
        assert owner == "puppetroid-invented 600", owner
        machine.fail(as_user("alice", "cat /var/lib/puppetroid-invented/state.db"))
        refused = machine.fail(as_user("mallory", "puppetroid-invented chats list 2>&1"))
        assert "puppetroid.operators" in refused, refused

    with subtest("an operator restarts the adapter and resets its account"):
        refused = machine.fail(as_user("alice", "puppetroid-invented account reset 2>&1"))
        assert "Stop it" in refused, refused
        machine.succeed(as_user("alice", "systemctl restart puppetroid-invented.service"))
        machine.wait_for_unit("puppetroid-invented.service")
        machine.succeed(as_user("alice", "systemctl stop puppetroid-invented.service"))
        reset = machine.succeed(as_user("alice", "puppetroid-invented account reset"))
        assert reset.split() == ["5550100"], reset
        listed = machine.succeed(as_user("alice", "puppetroid-invented chats list"))
        assert listed == "", listed
        machine.succeed(as_user("alice", "systemctl start puppetroid-invented.service"))
        machine.wait_for_unit("puppetroid-invented.service")

    with subtest("an operator controls no other unit, and a user who is no operator not the adapter"):
        for unit in ["puppetroid.service", "emulator.service", "puppetroid-invented-cli.socket"]:
            refused = machine.fail(as_user("alice", f"systemctl --no-ask-password stop {unit} 2>&1"))
            assert "Access denied" in refused or "authentication required" in refused, refused
        machine.fail(as_user("alice", "systemctl --no-ask-password kill puppetroid-invented.service"))
        machine.fail(as_user("mallory", "systemctl --no-ask-password stop puppetroid-invented.service"))
        machine.succeed("systemctl is-active puppetroid.service emulator.service puppetroid-invented.service puppetroid-invented-cli.socket")

    with subtest("the relay logs each command of an operator without its arguments"):
        logged = "journalctl -t puppetroid-invented-cli -o cat"
        machine.wait_until_succeeds(f"test $({logged} | wc -l) -ge 6")
        records = [json.loads(line) for line in machine.succeed(logged).splitlines()]
        uid = int(alice)
        assert records == [
            {"uid": uid, "command": "chats list", "status": 0},
            {"uid": uid, "command": "chats allow", "status": 0},
            {"uid": uid, "command": "chats list", "status": 0},
            {"uid": uid, "command": "account reset", "status": 1},
            {"uid": uid, "command": "account reset", "status": 0},
            {"uid": uid, "command": "chats list", "status": 0},
        ], records
        units = machine.succeed("journalctl -u 'puppetroid-invented-cli*' -o cat")
        assert "5550100" not in units, units

    with subtest("an operator finds the record of a reply and reads its item"):
        adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
        api = "curl -sf -H 'Authorization: Bearer ${token}' http://127.0.0.1:7441"
        chat, text = "2002", "an answer made for this test"
        machine.wait_until_succeeds("journalctl -u puppetroid | grep -q 'phone: companion link up'", timeout=300)
        machine.wait_until_succeeds(f"{api}/v1/health | grep -q .", timeout=120)
        machine.wait_until_succeeds(
            f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Invented --es chat {chat} --el message 1 >&2"
            f" && puppetroid-invented chats list | grep -q '^{chat}'",
            timeout=120,
        )
        machine.succeed(as_user("alice", f"puppetroid-invented chats allow {chat} --client first"))
        body = json.dumps({"chat_id": chat, "text": text, "client_key": "audit-1"})
        queued = json.loads(machine.succeed(f"{api}/v1/outbox -H 'Content-Type: application/json' -d '{body}'"))
        machine.wait_until_succeeds(f"{api}/v1/outbox/{queued['id']} | grep -q '\"state\": *\"executed\"'", timeout=60)
        machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp | grep -q 'reply: {text}'", timeout=30)

        found = machine.succeed(as_user("alice", f"sh -c 'printf %s \"{text}\" | puppetroid audit find'"))
        replies = [r for r in map(json.loads, found.splitlines()) if r.get("op") == "notifications.reply"]
        assert [(r["peer"], r["ref"], r["result"]) for r in replies] == [("adapter:invented", f"outbox:{queued['id']}", "executed")], found
        by_chat = machine.succeed(as_user("alice", f"sh -c 'printf {chat} | puppetroid audit find'"))
        print(f"find by the chat ID: {len(by_chat.splitlines())} record(s)")

        verified = machine.succeed(as_user("alice", "puppetroid audit verify"))
        assert "intact" in verified, verified
        refused = machine.fail(as_user("mallory", "puppetroid audit verify 2>&1"))
        assert "Permission denied" in refused, refused

        item = replies[0]["ref"].removeprefix("outbox:")
        shown = machine.succeed(as_user("alice", f"puppetroid-invented outbox show {item}"))
        assert shown.rstrip("\n").split("\t") == [item, chat, "first", "executed", "-", text], shown

        records = machine.succeed("journalctl -t puppetroid-audit -o cat")
        assert text not in records, records
        finds = [r for r in map(json.loads, records.splitlines()) if r.get("op") == "audit.find"]
        assert [r["peer"] for r in finds] == [f"cli:{alice}"] * 2, finds

    with subtest("--direct reaches the only device once the owner is stopped"):
        machine.succeed("systemctl stop puppetroid-invented.service puppetroid.service")
        machine.succeed("install -D -m 0400 /etc/puppetroid-test/serial-phone /run/direct/serial-phone")
        direct = "CREDENTIALS_DIRECTORY=/run/direct ADB_VENDOR_KEYS=/etc/puppetroid-test/adbkey puppetroid observe --direct"
        machine.wait_until_succeeds(f"{direct} | grep -q '${testPackage}'", timeout=60)
  '';
}
