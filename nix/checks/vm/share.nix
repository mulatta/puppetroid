{
  lib,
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

  clientSocket = writers.writePython3Bin "client-socket" { } (
    builtins.readFile ./helpers/client-socket.py
  );

  tokens = {
    person = "a-token-of-a-person-of-this-test";
    agent = "a-token-of-an-agent-of-this-test";
  };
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
        clients =
          lib.mapAttrs
            (
              name: rights:
              {
                device = "phone";
                tokenHash = "sha256:${builtins.hashString "sha256" tokens.${name}}";
              }
              // rights
            )
            {
              person = {
                apps = [ ];
                take = true;
              };
              agent = {
                apps = [ ];
                configure = true;
                shell = true;
              };
            };
      };

      environment.etc = lib.mapAttrs' (name: text: {
        name = "puppetroid-test/${name}";
        value = { inherit text; };
      }) tokens;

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
        clientSocket
        leaseAdapter
      ];
    };

  testScript = ''
    import datetime as dt
    import re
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

    def start_adapter(unit, *steps, name="sharer"):
        machine.succeed(f"systemd-run --unit={unit} -p User={name}-adapter -p StandardOutput=file:/run/{unit}.jsonl lease-adapter {name} {shlex.quote(json.dumps(steps))}")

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
        machine.wait_until_succeeds(f"{adb} shell dumpsys power | grep -q mWakefulness=Asleep", timeout=10)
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
        since = cursor()
        shell("su 0 sh -c 'kill -9 $(pidof puppetroid.companion)'")
        gone()
        linked(since)

    with subtest("the audit tells of each share and names no conversation, no file and no byte"):
        records = [json.loads(line) for line in ledger(machine)]
        ops = [r for r in records if r.get("op") == "share.send"]
        done = [r for r in ops if r["result"] == "executed"]
        assert len(done) == 6 and all(r["args"]["package"] == "${testPackage}" and r["claim"] == "notifications/${testPackage}" for r in done), ops
        kept = json.dumps(records, ensure_ascii=False)
        for value in ("사진 1.png", "a.png", "late.png", "friend-7", "aGkh"):
            assert value not in kept, value

    as_client = "runuser -u puppetroid-gateway -- client-socket /etc/puppetroid-test"
    swipe = {"from": {"x": 40, "y": 300}, "to": {"x": 280, "y": 300}, "ms": 10000}

    def client(name, op, args):
        return json.loads(machine.succeed(f"{as_client}/{name} {shlex.quote(json.dumps([[op, args]]))}"))

    def take(cut, stopped=True):
        taken = client("person", "device.take", {})
        print(f"take: {json.dumps(taken)}")
        assert taken["result"] == {"cut": cut, "stopped": stopped, "left": 300}, taken
        return taken["seconds"]

    def give_back():
        assert client("person", "device.give_back", {})["ok"]

    def uptime():
        return float(shell("cat /proc/uptime").split()[0])

    def touched():
        dump = shell("dumpsys input")
        assert "TouchStates" in dump, dump
        return "no displays touched" not in dump

    def touch_ages():
        recent = shell("dumpsys input").split("RecentQueue", 1)[1].splitlines()
        ages = [int(age) for line in recent if "MotionEvent" in line for age in re.findall(r"age=(\d+)ms", line)]
        assert ages, recent
        return ages

    def nothing_touches(since):
        machine.sleep(3)
        least = (uptime() - since) * 1000
        assert min(touch_ages()) >= least, (touch_ages(), least)

    def answers(unit, count):
        machine.wait_until_succeeds(f"[ $(wc -l < /run/{unit}.jsonl) -ge {count} ]", timeout=60)
        return [json.loads(line) for line in machine.succeed(f"cat /run/{unit}.jsonl").splitlines()]

    with subtest("a client takes the phone during a swipe of 10 seconds, 20 times, within a second each"):
        seconds = []
        for n in range(20):
            start_adapter(f"swipes-{n}", ["lease.open", {}], ["input.swipe", swipe], ["input.key", {"key": "back"}], name="driver")
            retry(lambda _: touched(), timeout=dt.timedelta(seconds=60))
            seconds.append(take("input.swipe"))
            since = uptime()
            assert not touched()
            if n == 0:
                nothing_touches(since)
            *_, swiped, late = answers(f"swipes-{n}", 4)
            assert swiped["result"] == {"outcome": "unknown"}, swiped
            assert late["error"] == "the phone was taken", late
            give_back()
        print(f"a take during a swipe took {sorted(round(s, 3) for s in seconds)} s")
        assert max(seconds) < 1, seconds

    with subtest("nothing that a shell command of another client left on the phone goes on"):
        taps = "sh -c 'while :; do input tap 160 300; sleep 0.2; done' < /dev/null > /dev/null 2>&1 &"
        assert client("agent", "device.shell", {"argv": ["sh", "-c", taps]})["result"]["status"] == 0
        machine.sleep(3)
        assert min(touch_ages()) < 1500, touch_ages()
        take(None)
        nothing_touches(uptime())
        give_back()

    with subtest("a take says that it cannot know what Android does of a shell command that it cut"):
        argv = ["input", "swipe", "40", "300", "280", "300", "10000"]
        machine.succeed(f"systemd-run --unit=shell-swipe -p User=puppetroid-gateway -p StandardOutput=file:/run/shell-swipe.jsonl client-socket /etc/puppetroid-test/agent {shlex.quote(json.dumps([['device.shell', {'argv': argv}]]))}")
        retry(lambda _: touched(), timeout=dt.timedelta(seconds=30))
        take("device.shell", stopped=False)
        since = uptime()
        [ran] = answers("shell-swipe", 1)
        assert ran["error"] == "the phone was taken", ran
        machine.sleep(3)
        print(f"the last touch of the shell command was {min(touch_ages()) / 1000 - (uptime() - since):.1f} s before the answer, below 0 after it")
        give_back()

    with subtest("a reconcile run is cut off, and runs again when the phone is given back"):
        installed = f"{adb} shell pm list packages ${testPackage} | grep -q ${testPackage}"
        shell("pm uninstall --user 0 ${testPackage}")
        starts = "cat /var/lib/puppetroid/audit/metadata-*.jsonl | grep -c '\"kind\":\"run\",\"device\":\"phone\",\"event\":\"start\"'"
        before = int(machine.succeed(starts))
        machine.succeed(f"systemd-run --unit=asked -p User=puppetroid-gateway client-socket /etc/puppetroid-test/agent {shlex.quote(json.dumps([['device.reconcile', {}]]))}")
        machine.succeed(f"until [ $({starts}) -gt {before} ]; do sleep 0.1; done", timeout=30)
        taken = client("person", "device.take", {})
        print(f"take of a run: {json.dumps(taken)}")
        assert taken["result"]["cut"] == "device.reconcile", taken
        run = [r for r in map(json.loads, ledger(machine)) if r["kind"] == "run"][-1]
        assert run["event"] == "end" and "findings" not in run, run
        give_back()
        machine.wait_until_succeeds(installed, timeout=60)

    with subtest("an app gets nothing more of a shared file, whether it opened the file or not"):
        for kind, seen, shown_last in (
            ("opens-after-9", "share: 1 to opens-after-9", "FileNotFoundException"),
            ("reads-for-9", "share: opened", "IOException"),
        ):
            friend(kind)
            shell("logcat -c")
            start_adapter(kind, opened, put("cut.png"), [*share(kind, "cut.png"), executed], fetched("cut.png", 30))
            machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp:I | grep -q '{seen}'", timeout=60)
            take(None)
            assert held() == [], held()
            lost = answers(kind, 5)[4]
            assert lost["error"] == "the file did not reach the phone whole", lost
            machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp:I | grep -q 'shared: {kind} {shown_last}'", timeout=30)
            give_back()

    with subtest("the audit says who had the phone, who took it and what was cut"):
        records = [json.loads(line) for line in ledger(machine)]
        taken = [r for r in records if r["kind"] == "hold" and r["event"] == "took"]
        assert len(taken) == 25, taken
        assert taken[0] | {"peer": "client:person", "taken_from": "adapter:driver", "cut": "input.swipe"} == taken[0], taken[0]
        for record in records:
            if record["kind"] == "hold" or record.get("op") == "device.take":
                print(json.dumps({k: v for k, v in record.items() if k not in ("prev", "content")}))
  '';
}
