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
        value, _ = await connection.owner.op(
            connection.held(),
            lambda server: server.call(
                args["method"], args["params"], args.get("timeout", 60)
            ),
        )
        return {"value": value}


    async def test_shell(connection, args):
        from .adb import reached

        def run():
            with reached(connection.held().device) as device:
                return device.shell("sh", "-c", args["script"] + "\ntrue")

        return {"lines": (await asyncio.to_thread(run)).splitlines()}


    OPS["test.call"] = test_call
    OPS["test.shell"] = test_shell
    for op in ("test.call", "test.shell"):
        RULES.peers[op] = frozenset({access.Role.ADAPTER})
    from .audit import ARGS, PLAIN

    ARGS["test.call"] = {"method": PLAIN, "params": PLAIN, "timeout": PLAIN}
    ARGS["test.shell"] = {"script": PLAIN}
  '';

  leaseAdapter = writers.writePython3Bin "lease-adapter" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./helpers/lease-adapter.py
  );

  macroAdapter = writers.writePython3Bin "macro-adapter" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./helpers/macro-adapter.py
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
        adbKeyFile = "/etc/puppetroid-test/adbkey";
        devices.phone = {
          serialFile = "/etc/puppetroid-test/serial-phone";
          settings.global.puppetroid_test = "declared";
          apps.${testPackage}.popups.notice = {
            when.text = "새 소식이 있습니다";
            tap.text = "닫기";
          };
        };
        adapters.test = {
          device = "phone";
          user = "test-adapter";
          requires = {
            screen = true;
            idleScreen = "home";
            apps.${testPackage} = {
              state = "installed";
              apk = companion-test;
            };
          };
        };
        adapters.reader = {
          device = "phone";
          user = "reader-adapter";
          requires.apps.${testPackage}.state = "installed";
        };
        adapters.macros = {
          device = "phone";
          user = "macros-adapter";
          requires.apps.${testPackage}.state = "installed";
          grants.echo = {
            app = testPackage;
            tap = [ "send" ];
            text = [ "field" ];
          };
        };
      };

      users.users.test-adapter = {
        isSystemUser = true;
        group = "test-adapter";
      };
      users.groups.test-adapter = { };
      users.users.reader-adapter = {
        isSystemUser = true;
        group = "reader-adapter";
      };
      users.groups.reader-adapter = { };
      users.users.macros-adapter = {
        isSystemUser = true;
        group = "macros-adapter";
      };
      users.groups.macros-adapter = { };

      # adb scans emulator ports only when its server starts.
      systemd.services.puppetroid.wantedBy = lib.mkForce [ ];

      environment.etc = {
        "puppetroid-test/adbkey".source = "${adbkey}/adbkey";
        "puppetroid-test/serial-phone".text = "emulator-5554";
      };

      environment.systemPackages = [
        pkgs.android-tools
        leaseAdapter
        macroAdapter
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
    import shlex
    import statistics

    ${builtins.readFile ./helpers/audit-check.py}

    adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
    setting = f"{adb} shell settings get global puppetroid_test"
    installed = f"{adb} shell pm list packages ${testPackage}"
    info = ["test.call", {"method": "deviceInfo", "params": []}]
    ended = "run ended with 0 finding(s)"
    answered = []
    started = []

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
        output = machine.succeed(f"runuser -u test-adapter -- lease-adapter test {shlex.quote(json.dumps(steps))}")
        batch = [json.loads(line) for line in output.splitlines()]
        unexpected = [answer for answer in batch if answer["op"] == "unexpected"]
        if unexpected:
            host, phone = machine.succeed(f"date +%s; {adb} shell date +%s").split()
            since = batch[0]["time"] + int(phone) - int(host) - 2
            logcat = f"{adb} logcat -d -v threadtime -T {since:.3f}"
            print(machine.succeed(f"{logcat} -b main,system,events,crash"))
            print(machine.succeed(f"{logcat} -s PuppetroidTestApp"))
        for answer in batch:
            print(json.dumps(answer, ensure_ascii=False))
        assert not unexpected, unexpected
        answered.extend(batch)
        return batch

    def start_adapter(name, *steps):
        started.append(name)
        machine.succeed(f"systemd-run --unit={name} -p User=test-adapter -p StandardOutput=file:/run/{name}.jsonl lease-adapter test {shlex.quote(json.dumps(steps))}")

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
        kept = ledger(machine)
        [run_ended] = [r["time"] for r in map(json.loads, kept) if r["kind"] == "run" and r["event"] == "end"]
        assert ready["ok"] and round(hello["time"], 3) < run_ended <= round(ready["time"], 3), (hello, run_ended, ready)
        assert "${testPackage}" in machine.succeed(installed)
        machine.succeed(f"{adb} shell settings put secure icon_blacklist clock")

    with subtest("an op works in a lease, and the end of the lease stops the server and goes home"):
        show_test_app()
        field = {"mask": 0x10, "childOrSibling": [], "childOrSiblingSelector": [], "className": "android.widget.EditText"}
        _, _, device, _, _, _, late = adapter(
            ["lease.open", {}, {"timeout": 60}],
            [*info, {}],
            ["test.call", {"method": "setText", "params": [field, "안녕하세요"]}, {"value": True}],
            ["test.call", {"method": "getText", "params": [field]}, {"value": "안녕하세요"}],
            ["lease.close", {}, {}],
            info,
        )
        assert device["result"]["value"]["sdkInt"] == 34, device
        assert not late["ok"], late
        wait_restored()
        assert machine.succeed(f"{adb} forward --list").strip() == ""

    ids = "${testPackage}:id"
    text_field = {"res_id": f"{ids}/field"}
    send = {"res_id": f"{ids}/send"}
    shown = {"res_id": f"{ids}/shown"}
    picked = {"res_id": f"{ids}/picked"}
    pick = {"text": "고르기"}
    edit = {"class": "android.widget.EditText"}
    done = {"outcome": "done"}
    met = {"met": True}

    def present(selector, timeout=20):
        return ["screen.wait", {"selector": selector, "until": "present", "timeout": timeout}]

    def in_app(*steps):
        _, _, _, *answers = adapter(
            ["lease.open", {}, {}],
            ["app.start", {"package": "${testPackage}"}, done],
            [*present(send), met],
            *steps,
        )
        return answers

    def touches(since):
        return machine.succeed(f"{adb} shell logcat -d -s PuppetroidTestApp -T {since}.000").count("touch: ACTION_DOWN")

    def by_id(read, name):
        [node] = [node for node in read["result"]["nodes"] if node["res_id"] == f"{ids}/{name}"]
        return node

    with subtest("an adapter without the screen gets no lease, and one with it leases next"):
        output = machine.succeed(f"runuser -u reader-adapter -- lease-adapter reader {shlex.quote(json.dumps([['lease.open', {}]]))}")
        _, opened = [json.loads(line) for line in output.splitlines()]
        refusal = "adapter 'reader' requires no screen"
        assert opened == {"op": "lease.open", "time": opened["time"], "ok": False, "error": refusal}, opened
        records = [json.loads(line) for line in ledger(machine)]
        ops = [r for r in records if r["kind"] == "op" and r["peer"] == "adapter:reader" and r["op"] == "lease.open"]
        assert [r["result"] for r in ops] == [f"error: {refusal}"], ops
        leases = [r for r in records if r["kind"] == "lease" and r["peer"] == "adapter:reader"]
        assert leases == [], leases
        assert not processes() and "auncher" in front(), (processes(), front())

    def records_of(peer):
        records = [json.loads(line) for line in ledger(machine)]
        return [(r["op"], r["result"]) for r in records if r["kind"] == "op" and r["peer"] == peer]

    with subtest("a macro types, taps and reads what its grant lists, and its lease names the grant"):
        spoken = "매크로가 쓴 글"
        printed = machine.succeed(f"runuser -u macros-adapter -- macro-adapter ${testPackage} {shlex.quote(spoken)}")
        assert printed.strip() == spoken, printed
        records = [json.loads(line) for line in ledger(machine)]
        [opened] = [r for r in records if r["kind"] == "lease" and r["peer"] == "adapter:macros" and r["event"] == "opened"]
        assert opened["grant"] == "echo", opened
        assert spoken not in json.dumps(records, ensure_ascii=False)
        wait_restored()

    with subtest("what a grant lacks is refused before the phone, and another app in front shows nothing and stays as it is"):
        settings = "com.android.settings"
        toast = {"res_id": f"{ids}/toast"}
        whole = {"class": "android.widget.FrameLayout", "index": 0}
        dump = ["test.call", {"method": "dumpWindowHierarchy", "params": [False, 50, True]}]
        start_settings = ["test.shell", {"script": "am start -W -a android.settings.SETTINGS"}]
        outside = {"outcome": "failed", "reason": "outside_grant"}
        refused = [
            ["input.tap", {"selector": toast}],
            ["input.tap", {"selector": {"text": "보내기", "within": {"res_id": f"{ids}/send"}}}],
            ["input.tap", {"x": 160, "y": 240}],
            ["input.tap", {"selector": send, "long": True}],
            ["app.start", {"package": settings}],
            ["app.start", {"url": "puppetroid-test://notice", "package": "${testPackage}"}],
            ["input.key", {"key": "enter"}],
            ["screen.read", {"within": {"package": settings}}],
        ]
        behind_settings = [
            ["screen.info", {}, outside],
            ["screen.toast", {}, outside],
            ["input.key", {"key": "back"}, outside],
            ["input.swipe", {"selector": whole, "direction": "up"}, outside],
            ["screen.scroll", {"container": whole, "target": {"text": "끝"}}, outside],
        ]
        since = machine.succeed(f"{adb} shell date +%s").strip()
        before = len(records_of("adapter:macros"))
        steps = [
            ["lease.open", {"grant": "echo"}, {"app": "${testPackage}"}],
            ["app.start", {"package": "${testPackage}"}, done],
            [*present(send), met],
            *refused,
            ["screen.info", {}, {"package": "${testPackage}"}],
            ["screen.read", {}],
            start_settings,
            ["sleep", 3],
            dump,
            ["screen.read", {"all": True}, {"nodes": [], "package": ""}],
            ["screen.wait", {"selector": {"class": "android.widget.TextView"}, "until": "present", "timeout": 0}, {"met": False, "nodes": []}],
            ["input.tap", {"selector": send}, {"outcome": "failed", "reason": "no_match"}],
            *behind_settings,
            ["input.key", {"key": "back", "then": "read", "rest": 1}, outside],
            dump,
            ["input.key", {"key": "home"}, done],
        ]
        output = machine.succeed(f"runuser -u macros-adapter -- lease-adapter macros {shlex.quote(json.dumps(steps))}")
        batch = [json.loads(line) for line in output.splitlines()]
        assert not [answer for answer in batch if answer["op"] == "unexpected"], batch
        _, _, _, _, *answers_of = batch
        escapes, (_, own, _, hidden, *_, last_back, after, _) = answers_of[:len(refused)], answers_of[len(refused):]
        for (op, _), answer in zip(refused, escapes):
            print(json.dumps(answer, ensure_ascii=False))
            assert (answer["ok"], answer["error"]) == (False, f"adapter 'macros' has no grant for {op}"), answer
        assert by_id(own, "field")["text"] == by_id(own, "shown")["text"] == by_id(own, "picked")["text"] == "", own
        shown_nodes = [answer["result"]["value"].count(f'package="{settings}"') for answer in (hidden, after)]
        assert shown_nodes[0] > 10 and hidden["result"]["value"] == after["result"]["value"], (shown_nodes, hidden, after)
        assert last_back["result"]["screen"]["nodes"] == [], last_back
        told = [answer for answer in batch if answer["op"] not in ("test.call", "test.shell")]
        assert settings not in json.dumps([answer for answer in told if answer["ok"]]), told
        assert touches(since) == 0, touches(since)
        audited = records_of("adapter:macros")[before:]
        for (op, _), record in zip(refused, audited[4:]):
            assert record == (op, f"error: adapter 'macros' has no grant for {op}"), (op, record)
        assert [result for _, result in audited].count("failed: outside_grant") == len(behind_settings) + 1, audited
        print(f"settings: {shown_nodes[0]} nodes on the screen, none told. audit: {audited}")
        wait_restored()

    with subtest("an adapter reads the screen, types Korean, taps a button by its resource ID, and waits for the text"):
        korean = "안녕하세요, 값 입력"
        appeared, read, typed, read_back, tapped, echoed = in_app(
            ["screen.read", {}],
            ["input.text", {"selector": text_field, "text": korean}, done],
            ["screen.read", {}],
            ["input.tap", {"selector": send}, done],
            [*present({**shown, "text": korean}), met],
        )
        [button] = appeared["result"]["nodes"]
        assert (button["class"], button["text"], button["clickable"]) == ("android.widget.Button", "보내기", True), button
        left, top, right, bottom = button["bounds"]
        assert 0 <= left < right <= 320 and 0 <= top < bottom <= 480, button
        assert by_id(read, "field")["text"] == "" and by_id(read, "shown")["text"] == "", read
        assert "끝" not in [node["text"] for node in read["result"]["nodes"]], read
        assert by_id(read_back, "field")["text"] == korean, read_back
        assert [node["text"] for node in echoed["result"]["nodes"]] == [korean], echoed
        machine.succeed(f"{adb} shell logcat -d -s PuppetroidTestApp | grep -q 'typed: {korean}$'")
        wait_restored()

    with subtest("an ambiguous selector touches nothing, and within or index names one node"):
        _, ambiguous, untouched, in_second, second, long_first, first, typed_within, typed_index, typed_any, missing, absent, read = in_app(
            ["input.tap", {"selector": pick}],
            present(picked, timeout=0),
            ["input.tap", {"selector": {**pick, "within": {"desc": "둘째 줄"}}}, done],
            [*present({**picked, "text": "second"}), met],
            ["input.tap", {"selector": {**pick, "index": 0}, "long": True}, done],
            [*present({**picked, "text": "first long"}), met],
            ["input.text", {"selector": {**edit, "within": {"res_id": f"{ids}/second"}}, "text": "둘째"}, done],
            ["input.text", {"selector": {**edit, "index": 1}, "text": "첫째"}, done],
            ["input.text", {"selector": edit, "text": "아무 데나"}],
            ["input.tap", {"selector": {"text": "없는 글"}}],
            ["app.start", {"package": "puppetroid.absent"}],
            ["screen.read", {}],
        )
        refused = ambiguous["result"]
        assert (refused["outcome"], refused["reason"]) == ("failed", "ambiguous"), ambiguous
        assert [node["text"] for node in refused["nodes"]] == ["고르기", "고르기"], ambiguous
        assert refused["nodes"][0]["bounds"] != refused["nodes"][1]["bounds"], ambiguous
        assert [node["text"] for node in untouched["result"]["nodes"]] == [""], untouched
        assert (typed_any["result"]["reason"], len(typed_any["result"]["nodes"])) == ("ambiguous", 3), typed_any
        assert missing["result"] == {"outcome": "failed", "reason": "no_match"}, missing
        assert absent["result"] == {"outcome": "failed", "reason": "no_launcher"}, absent
        fields = [node["text"] for node in read["result"]["nodes"] if node["class"] == edit["class"]]
        assert fields == ["", "첫째", "둘째"], read
        wait_restored()

    with subtest("a write to a disabled node is refused with the node and touches nothing"):
        closed = {"text": "닫힘"}
        since = machine.succeed(f"{adb} shell date +%s").strip()
        _, tapped, held, typed = in_app(
            ["input.tap", {"selector": closed}],
            ["input.tap", {"selector": closed, "long": True}],
            ["input.text", {"selector": closed, "text": "열림"}],
        )
        for answer in (tapped, held, typed):
            refused = answer["result"]
            assert (refused["outcome"], refused["reason"]) == ("failed", "disabled"), answer
            assert [(node["text"], node["enabled"]) for node in refused["nodes"]] == [("닫힘", False)], answer
        assert touches(since) == 0, touches(since)
        wait_restored()

    with subtest("a wait answers when its node appears after it began"):
        _, tapped, waited = in_app(
            ["input.tap", {"selector": {"text": "나중에"}}, done],
            [*present({**shown, "text": "늦게 옴"}), met],
        )
        assert waited["time"] - tapped["time"] >= 1, (tapped, waited)
        wait_restored()

    with subtest("a known popup closes before a write, which finds its node behind it, also when the app is slow to close it, and the record names the rule"):
        notice = {"text": "새 소식이 있습니다"}
        behind = "공지 뒤"
        for url in ("puppetroid-test://notice", "puppetroid-test://notice/busy"):
            before = json.loads(ledger(machine)[-1])["id"]
            adapter(
                ["lease.open", {}, {}],
                ["app.start", {"url": url, "package": "${testPackage}"}, done],
                [*present(notice), met],
                ["input.text", {"selector": text_field, "text": behind}, done],
                ["input.tap", {"selector": send}, done],
                [*present({**shown, "text": behind}), met],
                ["screen.wait", {"selector": notice, "until": "absent", "timeout": 0}, met],
            )
            records = [r for r in map(json.loads, ledger(machine)) if r["id"] > before]
            [closed] = [r for r in records if r["kind"] == "popup"]
            assert (closed["device"], closed["app"], closed["popup"], closed["result"]) == ("phone", "${testPackage}", "notice", "done"), closed
            written = [r for r in records if r.get("op") in ("input.text", "input.tap")]
            assert [(r["op"], r["result"]) for r in written] == [("input.text", "done"), ("input.tap", "done")], written
            assert all(r["id"] > closed["id"] for r in written), (closed, written)
            wait_restored()

    with subtest("a wait gives up at its timeout, a swipe scrolls, a key leaves the app, and no write runs after the lease"):
        end = {"text": "끝"}
        appeared, hidden, swiped, revealed, back, left, closed, late = in_app(
            present(end, timeout=2),
            ["input.swipe", {"from": {"x": 160, "y": 400}, "to": {"x": 160, "y": 150}, "ms": 300}, done],
            [*present(end), met],
            ["input.key", {"key": "back"}, done],
            ["screen.wait", {"selector": {"package": "${testPackage}"}, "until": "absent", "timeout": 20}, met],
            ["lease.close", {}, {}],
            ["input.key", {"key": "back"}],
        )
        assert (hidden["result"]["met"], hidden["result"]["nodes"]) == (False, []) and hidden["time"] - appeared["time"] >= 2, (appeared, hidden)
        assert not late["ok"], late
        wait_restored()

    with subtest("without a lease or seen every write is refused, a read runs alone, and no server stays"):
        _, *refused = adapter(
            ["app.start", {"package": "${testPackage}"}],
            ["input.tap", {"x": 160, "y": 240}],
            ["input.text", {"selector": text_field, "text": "안 됨"}],
            ["input.key", {"key": "back"}],
            ["input.swipe", {"from": {"x": 160, "y": 400}, "to": {"x": 160, "y": 150}, "ms": 300}],
        )
        assert all(not answer["ok"] and "lease.open" in answer["error"] for answer in refused), refused
        _, read, waited = adapter(["screen.read", {}], present(send, timeout=0))
        assert read["ok"] and isinstance(read["result"]["version"], int), read
        assert waited["result"] == {"met": False, "nodes": [], "version": read["result"]["version"]}, waited
        wait_restored()

    with subtest("screen.read of the test app has a median under 2 seconds"):
        appeared, *reads = in_app(*[["screen.read", {}]] * 20)
        assert all(by_id(read, "send")["text"] == "보내기" for read in reads), reads
        times = [answer["time"] for answer in (appeared, *reads)]
        took = sorted(after - before for before, after in zip(times, times[1:]))
        median = (took[9] + took[10]) / 2
        print(f"screen.read: median {median:.3f} s, slowest {took[-1]:.3f} s")
        assert median < 2, took
        wait_restored()

    with subtest("a tap by selector at rest and a wait for a node that comes late, timed"):
        rounds = 7
        late = [
            step
            for late_by in range(rounds)
            for step in (
                ["sleep", 1],
                ["input.tap", {"selector": {"text": "나중에"}}, done],
                ["sleep", late_by / rounds],
                [*present({**shown, "text": "늦게 옴"}), met],
                ["input.tap", {"selector": send}, done],
            )
        ]
        appeared, *timed = in_app(*[["sleep", 1], ["input.tap", {"selector": send}, done]] * rounds, *late)
        times = [answer["time"] for answer in (appeared, *timed[:rounds])]
        taps = sorted(after - before - 1 for before, after in zip(times, times[1:]))
        rounds_of_late = [timed[rounds + 3 * i : rounds + 3 * i + 3] for i in range(rounds)]
        waits = sorted(waited["time"] - tapped["time"] - 1.5 for tapped, waited, _ in rounds_of_late)
        for name, took in (("tap by selector at rest", taps), ("wait past the node's 1.5 s", waits)):
            print(f"{name}: median {statistics.median(took):.3f} s of {len(took)}, from {took[0]:.3f} to {took[-1]:.3f} s")
        wait_restored()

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

    with subtest("with serverIdle, reads outside a lease share one server, a lease starts its own, and the server stops once idle"):
        def configure(text):
            since = cursor()
            machine.succeed(f"rm /etc/puppetroid/config.json && printf %s {shlex.quote(text)} > /etc/puppetroid/config.json")
            machine.succeed("systemctl reload puppetroid")
            wait_said(since, ended)

        declared = machine.succeed("cat /etc/puppetroid/config.json")
        warm = json.loads(declared)
        warm["devices"]["phone"]["serverIdle"] = 5
        configure(json.dumps(warm))
        adapter(["screen.read", {}], ["screen.read", {}])
        [first] = processes()
        adapter(["screen.read", {}])
        assert processes() == [first], (first, processes())
        start_adapter("warm_lease", ["lease.open", {}], ["screen.read", {}], ["sleep", 5], ["lease.close", {}])
        answers("warm_lease", 3)
        [second] = processes()
        assert second != first, (first, second)
        wait_restored()
        _, read = adapter(["screen.read", {}])
        assert processes(), "the server stopped at once"
        retry(
            lambda _: not processes() and machine.succeed(f"{adb} forward --list").strip() == "",
            timeout=dt.timedelta(seconds=60),
        )
        [stopped] = [r for r in map(json.loads, ledger(machine)) if r["kind"] == "server"]
        assert (stopped["event"], stopped["why"]) == ("stopped", "idle") and stopped["time"] - read["time"] >= 4.5, (read, stopped)
        assert not touched()
        configure(declared)

    with subtest("the audit holds one record per answered request, and its chain verifies"):
        def ran():
            files = " ".join(f"/run/{name}.jsonl" for name in started)
            printed = machine.succeed(f"cat {files}")
            later = [json.loads(line) for line in printed.splitlines() if line.startswith("{")]
            return Counter(answer["op"] for answer in answered + later)

        typed = [korean, "둘째", "첫째", "아무 데나", "안 됨", "없는 글", behind]
        check_audit(machine, "adapter:test", ran, {"op", "lease", "run", "popup", "server", "adb"}, typed)

    with subtest("each adb command of the owner has a record under its run, op or lease"):
        records = [json.loads(line) for line in ledger(machine)]
        numbered = {record["id"]: record for record in records}
        commands = [record for record in records if record["kind"] == "adb"]

        def under(kind, event):
            parents = [numbered.get(record.get("parent"), {}) for record in commands]
            return [record["argv"] for record, parent in zip(commands, parents) if (parent.get("kind"), parent.get("event")) == (kind, event)]

        in_runs = under("run", "start")
        assert any(argv[:4] == ["install", "-r", "--user", "0"] for argv in in_runs), in_runs
        assert ["shell", "settings", "--user", "0", "put", "global", "puppetroid_test", "declared"] in in_runs, in_runs
        starts = [r for r in records if r.get("op") == "app.start" and not r["result"].startswith("error")]
        assert starts and all(r.get("adb") for r in starts), starts
        for op in starts:
            for id in op["adb"]:
                lease = numbered[numbered[id]["parent"]]
                assert (lease["kind"], lease["event"], lease["peer"]) == ("lease", "opened", op["peer"]), (op, numbered[id])
        assert ["shell", "input", "keyevent", "KEYCODE_HOME"] in under("lease", "ended")
        assert ["shell", "input", "motionevent", "CANCEL", "0", "0"] in under("server", "stopped"), under("server", "stopped")
        assert all(isinstance(record["status"], int) or record["status"] == "started" for record in commands), commands
        assert "emulator-5554" not in json.dumps(commands)
        print(f"adb: {len(commands)} records, {len(in_runs)} under a run, {sum(len(op['adb']) for op in starts)} under app.start")
  '';
}
