{
  testers,
  callPackage,
  writers,
  module,
  companion-test,
  puppetroid-adapter,
}:
let
  testPackage = "puppetroid.testapp";

  emulator = callPackage ./emulator.nix { };

  leaseAdapter = writers.writePython3Bin "lease-adapter" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./helpers/lease-adapter.py
  );
in
testers.runNixOSTest {
  name = "puppetroid-share";

  nodes.machine =
    { pkgs, ... }:
    {
      imports = [
        emulator.phone
        emulator.owner
        emulator.signing.node
        module
      ];

      puppetroid = {
        interval = 3600;
        devices.phone.serialFile = "/etc/puppetroid-test/serial-phone";
        adapters.sharer = {
          device = "phone";
          user = "sharer-adapter";
          claims = [ "notifications/${testPackage}" ];
          grants.share.app = testPackage;
          requires = {
            idleScreen = "home";
            apps.${testPackage} = {
              state = "installed";
              apk = companion-test;
              permissions."android.permission.POST_NOTIFICATIONS" = "grant";
            };
          };
        };
        adapters.driver = {
          device = "phone";
          user = "driver-adapter";
          requires.screen = true;
        };
      };

      users.users.sharer-adapter = {
        isSystemUser = true;
        group = "sharer-adapter";
      };
      users.groups.sharer-adapter = { };
      users.users.driver-adapter = {
        isSystemUser = true;
        group = "driver-adapter";
      };
      users.groups.driver-adapter = { };

      environment.systemPackages = [
        pkgs.android-tools
        leaseAdapter
      ];
    };

  testScript = ''
    import datetime as dt
    import shlex

    ${builtins.readFile ./helpers/audit-check.py}

    adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
    opened = ["lease.open", {"grant": "share"}, {}]
    shown = {"res_id": "${testPackage}:id/shown"}
    executed = {"outcome": "executed"}
    size = 1 << 20

    def shell(command):
        return machine.succeed(f"{adb} shell {shlex.quote(command)}")

    def adapter(name, *steps):
        output = machine.succeed(f"runuser -u {name}-adapter -- lease-adapter {name} {shlex.quote(json.dumps(steps))}")
        answers = [json.loads(line) for line in output.splitlines()]
        for answer in answers:
            print(json.dumps(answer, ensure_ascii=False))
        unexpected = [answer for answer in answers if answer["op"] == "unexpected"]
        assert not unexpected, unexpected
        return answers[1:]

    def start_adapter(unit, *steps):
        machine.succeed(f"systemd-run --unit={unit} -p User=sharer-adapter -p StandardOutput=file:/run/{unit}.jsonl lease-adapter sharer {shlex.quote(json.dumps(steps))}")

    def answered(unit, op):
        machine.wait_until_succeeds(f"grep -q '\"op\": \"{op}\"' /run/{unit}.jsonl", timeout=60)

    def share(shortcut, *files, mime="image/png", package="${testPackage}"):
        listed = [{"file": file, "name": file, "mime": mime} for file in files]
        return ["share.send", {"package": package, "shortcut": shortcut, "files": listed}]

    def put(file, size=size):
        return ["put", {"file": file, "size": size}]

    def piece(file, last):
        return ["files.put", {"file": file, "data": "aGkh", "last": last}]

    def fetched(file, timeout, whole=True):
        return ["files.fetched", {"file": file, "timeout": timeout}, {"fetched": whole}]

    def text_of(answer):
        [node] = answer["result"]["nodes"]
        return node["text"]

    def look(seconds):
        return ["screen.wait", {"selector": shown, "until": "present", "timeout": seconds}, {"met": True}]

    def friend(id, *extras):
        shell(f"am broadcast --include-stopped-packages -n ${testPackage}/.Friend --es id {id} {' '.join(extras)}")

    def held():
        return shell("su 0 ls /data/data/puppetroid.companion/cache/files 2>/dev/null; true").split()

    def cursor():
        return json.loads(machine.succeed("journalctl -n 1 -o json"))["__CURSOR"]

    def linked(since):
        machine.wait_until_succeeds(f"journalctl -u puppetroid --after-cursor={shlex.quote(since)} -o cat | grep -q 'phone: companion link up'", timeout=120)

    def gone():
        with machine.nested("waiting until the phone holds no file"):
            retry(lambda _: held() == [], timeout=dt.timedelta(seconds=30))

    def said_by_the_app():
        logged = shell("logcat -d -v raw -s PuppetroidTestApp:I")
        return [line for line in logged.splitlines() if line.startswith("shared: ")]

    machine.wait_for_unit("multi-user.target")
    ${emulator.boot}
    ${emulator.signing.script}
    start = cursor()
    machine.succeed("systemctl start puppetroid.service")
    linked(start)
    adapter("sharer", ["device.wait_ready", {}])
    friend("friend-7")

    with subtest("1 MiB is on the phone within 10 seconds, and the app shows the same bytes"):
        _, sent, *_, answer = adapter(
            "sharer", opened, put("사진 1.png"), fetched("사진 1.png", 0, False),
            [*share("friend-7", "사진 1.png"), executed], fetched("사진 1.png", 20), look(20),
        )
        print(f"1 MiB took {sent['seconds']:.3f} s to the phone")
        assert sent["seconds"] <= 10, sent
        assert text_of(answer) == f"friend-7\n사진 1.png {size} image/png {sent['sha256']}", answer
        gone()

    with subtest("several files reach the app in one share"):
        first, second = adapter("sharer", opened, put("a.png", 10), put("b.png", 200000), [*share("friend-7", "a.png", "b.png"), executed], look(20))[1:3]
        machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp:I | grep -q 'a.png 10 image/png {first['sha256']} b.png 200000 image/png {second['sha256']}'", timeout=30)

    before = said_by_the_app()

    with subtest("what may not be shared is refused before the phone"):
        def refused(name, *steps):
            answer = adapter(name, *steps)[-1]
            assert not answer["ok"], answer
            return answer["error"]

        assert refused("sharer", share("friend-7", "a.png")) == "this op needs lease.open first"
        assert refused("sharer", piece("a.png", True), piece("a.png", True)) == "the file ended with its last piece"
        assert refused("sharer", opened, piece("a.png", False), share("friend-7", "a.png")) == "the file has no last piece yet"
        assert refused("sharer", opened, share("friend-7", "a.png")) == "the adapter put no file of this ID"
        assert refused("sharer", opened, put("a.png", 10), share("friend-7", "a.png", package="com.android.settings")) == "adapter 'sharer' has no grant for share.send"
        assert refused("driver", ["lease.open", {}], put("a.png", 10), share("friend-7", "a.png")) == "adapter 'driver' holds no claim notifications/${testPackage}"

    with subtest("a conversation that is gone and a type that the app does not take start nothing"):
        friend("friend-8")
        friend("friend-8", "--ez", "leaves", "true")
        adapter(
            "sharer", opened, put("a.png", 10),
            [*share("friend-8", "a.png"), {"outcome": "failed", "reason": "unknown_shortcut"}],
            [*share("friend-7", "a.png", mime="text/plain"), {"outcome": "failed", "reason": "no_handler"}],
        )

    with subtest("a phone that sleeps or shows the keyguard starts nothing and stays as it is"):
        shell("input keyevent SLEEP")
        adapter("sharer", opened, put("a.png", 10), [*share("friend-7", "a.png"), {"outcome": "failed", "reason": "asleep"}])
        assert "mWakefulness=Asleep" in shell("dumpsys power")
        shell("input keyevent WAKEUP; locksettings set-pin 1234; input keyevent SLEEP")
        machine.sleep(6)
        shell("input keyevent WAKEUP")
        machine.sleep(2)
        adapter("sharer", opened, put("a.png", 10), [*share("friend-7", "a.png"), {"outcome": "failed", "reason": "locked"}])
        assert "isKeyguardShowing=true" in shell("dumpsys window")
        shell("input text 1234; input keyevent ENTER")
        machine.sleep(2)
        shell("locksettings clear --old 1234")
        assert said_by_the_app() == before, said_by_the_app()

    with subtest("an app that opens the file late gets it only while the adapter keeps it"):
        friend("opens-after-5")
        late = [opened, put("late.png"), [*share("opens-after-5", "late.png"), executed], fetched("late.png", 0, False)]
        adapter("sharer", *late, ["sleep", 1])
        machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp:I | grep -q 'shared: opens-after-5 FileNotFoundException'", timeout=30)
        [_, sent, *_] = adapter("sharer", *late, fetched("late.png", 20))
        machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp:I | grep -q 'shared: opens-after-5 late.png {size} image/png {sent['sha256']}'", timeout=30)
        gone()

    with subtest("a file is not fetched by an app that reads its beginning, and is by one that sends nothing"):
        for behaviour, whole in (("only-peeks", False), ("never-sends", True)):
            friend(behaviour)
            adapter("sharer", opened, put("a.png"), [*share(behaviour, "a.png"), executed], fetched("a.png", 5, whole))

    with subtest("a file goes with its connection and not with a lease, whatever ends either"):
        def holding(unit, *steps):
            start_adapter(unit, *steps, put("a.png", 10), piece("half.png", False), ["sleep", 50])
            answered(unit, "files.put")
            assert len(held()) == 2, held()

        holding("dies")
        machine.succeed("systemctl kill -s KILL dies")
        gone()
        holding("times-out", ["lease.open", {"grant": "share", "timeout": 1}])
        machine.sleep(3)
        assert len(held()) == 2, held()
        machine.succeed("systemctl stop times-out")
        gone()
        holding("owner-restarts")
        since = cursor()
        machine.succeed("systemctl restart puppetroid.service")
        gone()
        linked(since)
        adapter("sharer", ["device.wait_ready", {}])
        holding("companion-restarts")
        shell("su 0 sh -c 'kill -9 $(pidof puppetroid.companion)'")
        gone()

    with subtest("the audit tells of each share and names no conversation, no file and no byte"):
        records = [json.loads(line) for line in ledger(machine)]
        ops = [r for r in records if r.get("op") == "share.send"]
        done = [r for r in ops if r["result"] == "executed"]
        assert len(done) == 6 and all(r["args"]["package"] == "${testPackage}" and r["claim"] == "notifications/${testPackage}" for r in done), ops
        kept = json.dumps(records, ensure_ascii=False)
        for value in ("사진 1.png", "a.png", "late.png", "friend-7", "aGkh"):
            assert value not in kept, value
  '';
}
