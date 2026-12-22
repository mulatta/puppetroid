{
  testers,
  runCommand,
  android-tools,
  androidenv,
  writers,
  module,
  companion-test,
  puppetroid-adapter,
}:
let
  testPackage = "puppetroid.testapp";
  ownerId = 960;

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

  testAdapter = writers.writePython3Bin "test-adapter" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./helpers/test-adapter.py
  );

  reply = writers.writePython3Bin "reply" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./helpers/reply.py
  );

  opens = writers.writePython3Bin "opens" { } ''
    import socket
    import sys

    try:
        socket.socket(socket.AF_UNIX).connect(sys.argv[1])
    except PermissionError:
        print("denied")
    else:
        print("opened")
  '';
in
testers.runNixOSTest {
  name = "puppetroid-notifications";

  nodes.machine =
    { lib, pkgs, ... }:
    {
      imports = [ module ];

      virtualisation = {
        memorySize = 6144;
        cores = 4;
        diskSize = 8192;
        fileSystems."/var/lib/puppetroid/audit" = {
          device = "tmpfs";
          fsType = "tmpfs";
          options = [
            "size=1M"
            "mode=0700"
            "uid=${toString ownerId}"
            "gid=${toString ownerId}"
          ];
        };
      };
      boot.kernelModules = [
        "kvm-amd"
        "kvm-intel"
      ];

      puppetroid = {
        enable = true;
        interval = 20;
        adbKeyFile = "/etc/puppetroid-test/adbkey";
        companion = {
          keystoreFile = "/run/companion.keystore";
          keystorePasswordFile = "/run/companion.password";
        };
        devices.phone = {
          serialFile = "/etc/puppetroid-test/serial-phone";
          dnd = "none";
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
        adapters.reader = {
          device = "phone";
          user = "reader-adapter";
          requires.apps.${testPackage}.notifications = true;
        };
      };

      users.users.puppetroid.uid = ownerId;
      users.groups.puppetroid.gid = ownerId;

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

      systemd.services.reader-adapter = {
        after = [ "puppetroid.service" ];
        requires = [ "puppetroid.service" ];
        serviceConfig = {
          User = "reader-adapter";
          Group = "reader-adapter";
          StateDirectory = "reader-adapter";
          ExecStart = "${testAdapter}/bin/test-adapter /var/lib/reader-adapter/events.jsonl ${testPackage} reader reader-reply";
        };
      };

      environment.etc = {
        "puppetroid-test/adbkey".source = "${adbkey}/adbkey";
        "puppetroid-test/serial-phone".text = "emulator-5554";
      };

      environment.systemPackages = [
        pkgs.android-tools
        pkgs.jq
        opens
        reply
      ];

      systemd.services.emulator = {
        environment = {
          ANDROID_SDK_ROOT = "${sdk}/libexec/android-sdk";
          ANDROID_USER_HOME = "/var/lib/emulator";
          ANDROID_AVD_HOME = "/var/lib/emulator/avd";
          HOME = "/var/lib/emulator";
        };
        serviceConfig.StateDirectory = "emulator";
        script = ''
          : > $HOME/.emulator_console_auth_token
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

    ${builtins.readFile ./helpers/audit-check.py}

    adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
    events = "/var/lib/test-adapter/events.jsonl"
    read_only = "/var/lib/reader-adapter/events.jsonl"
    listener = "puppetroid.companion/puppetroid.companion.Listener"
    allowed = f"{adb} shell settings get secure enabled_notification_listeners | grep -q {listener}"
    silenced = f"[ \"$({adb} shell settings get global zen_mode)\" = 2 ]"
    status = "/var/lib/puppetroid/phone/status.json"

    def received(text):
        return f"jq 'select(.text == \"{text}\")' {events} | jq -s length"

    def post(tag, text):
        machine.succeed(f"{adb} shell \"cmd notification post -t title {tag} '{text}'\"")

    def intercepted(record):
        return (
            f"{adb} shell dumpsys notification | awk -v record='{record}' "
            "'/NotificationRecord\\(/ { inside = $0 ~ record } "
            "inside && /mIntercept=true/ { found = 1 } END { exit !found }'"
        )

    def jpeg(size):
        data = bytearray((i * 7 + (i >> 8) * 13) & 0xFF for i in range(size))
        data[:3] = b"\xff\xd8\xff"
        return hashlib.sha256(bytes(data)).hexdigest()

    def post_pictures(names):
        return float(machine.succeed(
            "date +%s.%N; "
            f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Picture --es pictures {names} >&2"
        ))

    def picture(size):
        found = f"map(select(.event == \"posted\" and .messages[1].media.size == {size})) | first"
        return json.loads(machine.wait_until_succeeds(f"jq -sce '{found}' {events}", timeout=60))

    def read_back(size):
        machine.wait_until_succeeds(f"jq -e 'select(.media.size == {size})' {events}", timeout=60)
        lines = [json.loads(line) for line in machine.succeed(f"cat {events}").splitlines()]
        read = next(n for n, line in enumerate(lines) if line.get("media", {}).get("size") == size)
        gone = max(
            n for n, line in enumerate(lines[:read])
            if line.get("event") == "removed" and line["key"] == lines[read]["media"]["key"]
        )
        assert lines[gone]["reason"] == "app", lines[gone]
        return lines[gone]["received"], lines[read]["media"]

    def delivery(label, started, heard, gone, read):
        print(
            f"{label}: post to event {heard - started:.3f} s, event to removal {gone - heard:.3f} s, "
            f"removal to bytes {read - gone:.3f} s, total {read - started:.3f} s"
        )
        return read - started

    def interval_run_after(cursor):
        return json.loads(
            machine.wait_until_succeeds(
                f"journalctl -u puppetroid --after-cursor='{cursor}' -o json"
                " | awk '/phone: reconcile requested \\(interval\\)/ { asked = 1 } asked && /phone: run ended/ && !ended++'"
                " | grep .",
                timeout=60,
            )
        )

    def cursor():
        return json.loads(machine.succeed("journalctl -u puppetroid -n 1 -o json"))["__CURSOR"]

    def owner_since(start):
        return machine.succeed(f"journalctl -u puppetroid --after-cursor='{start}' -o cat")

    def linked(start):
        machine.wait_until_succeeds(f"journalctl -u puppetroid --after-cursor='{start}' -o cat | grep -q 'phone: companion link up'", timeout=60)

    def closed_after(start, why, since):
        closed = f"select(.MESSAGE == \"phone: companion link closed: {why}\")"
        found = machine.wait_until_succeeds(
            f"journalctl -u puppetroid --after-cursor='{start}' -o json | jq -ce '{closed}' | head -1 | grep .",
            timeout=30,
        )
        return int(json.loads(found)["__REALTIME_TIMESTAMP"]) / 1e6 - since

    def now():
        return float(machine.succeed("date +%s.%N"))

    machine.wait_for_unit("multi-user.target")
    machine.succeed("systemctl start emulator.service")
    machine.wait_for_console_text("Boot completed", timeout=900)
    machine.succeed("install -m 0400 ${../../../android/companion/test.keystore} /run/companion.keystore")
    machine.succeed("printf android | install -m 0400 /dev/stdin /run/companion.password")
    machine.succeed("systemctl start puppetroid.service")

    with subtest("the companion is installed and allowed as a listener"):
        machine.wait_until_succeeds(f"{adb} shell pm list packages puppetroid.companion | grep -q .", timeout=300)
        machine.wait_until_succeeds(allowed, timeout=120)
        machine.wait_until_succeeds("journalctl -u puppetroid | grep -q 'phone: companion link up'", timeout=120)
        services = machine.succeed(f"{adb} shell dumpsys activity services puppetroid.companion")
        assert ".Listener}" in services and ".LinkService}" not in services, services

    with subtest("the run turns Do Not Disturb to total silence"):
        machine.wait_until_succeeds(silenced, timeout=120)
        machine.wait_until_succeeds(f"jq -e '.findings == []' {status}", timeout=120)

    with subtest("in total silence, a test adapter receives a Korean notification"):
        machine.succeed("systemctl start test-adapter.service reader-adapter.service")
        machine.wait_until_succeeds(f"jq -e 'select(.subscribed)' {events}", timeout=300)
        machine.wait_until_succeeds(f"jq -e 'select(.subscribed)' {read_only}", timeout=300)
        post("greet", "안녕하세요")
        machine.wait_until_succeeds(f"[ $({received('안녕하세요')}) -ge 1 ]", timeout=30)
        machine.succeed(intercepted("pkg=com.android.shell .* tag=greet "))
        machine.succeed(silenced)

    with subtest("the test adapter runs as its own user and reaches the phone through the owner alone"):
        def opens(user, path):
            return machine.succeed(f"runuser -u {user} -- opens {path}").strip()

        pid = machine.succeed("systemctl show -p MainPID --value test-adapter").strip()
        assert machine.succeed(f"stat -c %U /proc/{pid}").strip() == "test-adapter"
        groups = machine.succeed("id -nG test-adapter").split()
        assert "puppetroid-adapters" in groups and "puppetroid" not in groups, groups
        machine.succeed("stat -c '%U:%G %a' /run/puppetroid/owner.sock | grep -x 'puppetroid:puppetroid-adapters 660'")
        modes = machine.succeed("stat -c %a /run/puppetroid/adb /run/puppetroid/companion").split()
        assert modes == ["700", "700"], modes
        assert opens("root", "/run/puppetroid/adb/adb.sock") == "opened"
        assert opens("test-adapter", "/run/puppetroid/adb/adb.sock") == "denied"
        assert opens("test-adapter", "/run/puppetroid/owner.sock") == "opened"
        assert opens("nobody", "/run/puppetroid/owner.sock") == "denied"

    with subtest("in total silence, a Korean reply reaches the test app"):
        machine.succeed(f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Post")
        machine.wait_until_succeeds(f"jq -e 'select(.reply.outcome == \"executed\")' {events}", timeout=60)
        machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp | grep -q '답장 확인'", timeout=30)
        machine.succeed(intercepted("pkg=${testPackage} "))
        machine.succeed(silenced)

    with subtest("a second reader of the test app is refused its reply, and the claimant's reply runs"):
        claim = "notifications/${testPackage}"
        refusal = f"adapter 'reader' holds no claim {claim}"
        refused = json.loads(machine.wait_until_succeeds(f"jq -sce 'map(select(.refused)) | first' {read_only}", timeout=60))
        assert refused == {"refused": refusal, "op": "notifications.reply"}, refused
        machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp | grep -q 'reply: 답장 확인'", timeout=30)
        machine.sleep(2)
        replies = machine.succeed(f"{adb} logcat -d -v raw -s PuppetroidTestApp:I | grep '^reply: ' || true").splitlines()
        assert replies == ["reply: 답장 확인"], replies
        kept = [json.loads(line) for line in ledger(machine)]
        replied = sorted((r["peer"], r["result"], r.get("claim")) for r in kept if r.get("op") == "notifications.reply")
        assert replied == [
            ("adapter:reader", f"error: {refusal}", claim),
            ("adapter:test", "executed", claim),
        ], replied

    with subtest("two messages with the same text differ by the IDs in their extras"):
        machine.succeed(f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Chat")
        chat = json.loads(machine.wait_until_succeeds(f"jq -sce 'map(select(.shortcut_id == \"friend-7\")) | first' {events}", timeout=60))
        same = [(m["extras"]["id"], m["sender_key"]) for m in chat["messages"] if m["text"] == "네"]
        assert same == [(101, "person-7"), (102, "person-7")], chat
        assert (chat["shortcut_label"], chat["truncated"]) == ("친구", 0), chat

    with subtest("notifications.act runs the action that takes no text"):
        machine.wait_until_succeeds(f"jq -e 'select(.act.outcome == \"executed\")' {events}", timeout=60)
        machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp | grep -q 'marked as read'", timeout=30)

    with subtest("a notification that the test app cancels arrives as removed"):
        machine.succeed(f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Cancel")
        removed = json.loads(machine.wait_until_succeeds(f"jq -sce 'map(select(.event == \"removed\")) | first' {events}", timeout=60))
        del removed["received"]
        assert removed == {"event": "removed", "session": chat["session"], "key": chat["key"], "reason": "app"}, removed

    with subtest("a picture reaches the adapter after the test app removed its notification"):
        pictures = "content://puppetroid.testapp.pictures"
        started = post_pictures("4096,missing")
        posted = picture(4096)
        text, whole, missing = [message["media"] for message in posted["messages"]]
        assert text is None, posted
        assert whole == {
            "state": "ready",
            "id": whole["id"],
            "uri": f"{pictures}/4096",
            "mime": "image/jpeg",
            "size": 4096,
            "sha256": jpeg(4096),
        }, whole
        assert missing == {
            "state": "failed",
            "uri": f"{pictures}/missing",
            "mime": "image/",
            "reason": "unreadable",
            "detail": "FileNotFoundException",
        }, missing
        gone, read = read_back(4096)
        assert read["sha256"] == jpeg(4096), read
        delivery("4 KiB", started, posted["received"], gone, read["read"])

    with subtest("1 MiB reaches the adapter within 5 seconds of its post"):
        started = post_pictures(1 << 20)
        heard = picture(1 << 20)["received"]
        gone, read = read_back(1 << 20)
        assert read["sha256"] == jpeg(1 << 20), read
        total = delivery("1 MiB", started, heard, gone, read["read"])
        assert total <= 5, f"{total:.3f} s is above 5 seconds"

    with subtest("an adapter that restarts receives what it did not acknowledge"):
        post("keep", "keep-1")
        machine.wait_until_succeeds(f"[ $({received('keep-1')}) -ge 1 ]", timeout=30)
        first = machine.succeed(f"jq -sc 'map(select(.text == \"keep-1\") | [.session, .seq]) | first' {events}").strip()
        post("later", "later-1")
        machine.wait_until_succeeds(f"[ $({received('later-1')}) -ge 1 ]", timeout=30)
        machine.succeed("systemctl restart test-adapter.service")
        again = "map(select(.text == \"keep-1\") | [.session, .seq]) | map(select(. == $first)) | length == 2"
        machine.wait_until_succeeds(f"jq -se --argjson first '{first}' '{again}' {events}", timeout=60)

    with subtest("a listener removed on the phone returns at the next scheduled run"):
        since = machine.succeed("date +%s").strip()
        machine.succeed(f"{adb} shell cmd notification disallow_listener {listener}")
        machine.wait_until_fails(allowed, timeout=10)
        machine.wait_until_succeeds(allowed, timeout=120)
        machine.succeed(f"journalctl -u puppetroid --since @{since} | grep -q 'phone: reconcile requested (interval)'")
        post("after", "after-1")
        machine.wait_until_succeeds(f"[ $({received('after-1')}) -ge 1 ]", timeout=60)

    with subtest("the first scheduled run after Do Not Disturb is turned off on the phone restores it"):
        last = json.loads(machine.succeed("journalctl -u puppetroid -n 1 -o json"))
        before = interval_run_after(last["__CURSOR"])
        machine.succeed(f"{adb} shell cmd notification set_dnd off")
        machine.wait_until_succeeds(f"[ \"$({adb} shell settings get global zen_mode)\" = 0 ]", timeout=10)
        machine.fail(f"journalctl -u puppetroid --after-cursor='{before['__CURSOR']}' -o cat | grep 'reconcile requested'")
        restore = interval_run_after(before["__CURSOR"])
        machine.succeed(silenced)
        assert restore["MESSAGE"] == "phone: run ended with 0 finding(s)", restore["MESSAGE"]
        post("silent", "silent-1")
        machine.wait_until_succeeds(f"[ $({received('silent-1')}) -ge 1 ]", timeout=60)

    with subtest("an app on the phone can neither feed the adapter nor keep the link down"):
        def pose(extras):
            machine.succeed(f"({adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Pose --es name puppetroid {extras} >/dev/null 2>&1 &)")

        def said(prefix):
            return machine.succeed(f"{adb} logcat -d -v raw -s PuppetroidTestApp:I | grep '^pose {prefix}' || true").splitlines()

        def posed(count, prefix):
            machine.wait_until_succeeds(f"[ $({adb} logcat -d -v raw -s PuppetroidTestApp:I | grep -c '^pose {prefix}') -ge {count} ]", timeout=120)
            return said(prefix)[count - 1]

        machine.fail(f"{adb} reverse --list | grep -q localabstract:puppetroid")

        start = cursor()
        pose("--ei duration 0")
        assert posed(1, "connect") == "pose connect: 0 closed, 1 refused, 0 answered"
        post("posed", "posed-1")
        machine.wait_until_succeeds(f"[ $({received('posed-1')}) -ge 1 ]", timeout=30)
        assert "companion link" not in owner_since(start), owner_since(start)

        start = cursor()
        pose("--ei duration 30000")
        machine.sleep(2)
        machine.succeed("systemctl restart puppetroid.service")
        linked(start)
        assert len(said("connect")) == 1, said("connect")
        flood = posed(2, "connect")
        assert flood.startswith("pose connect: 0 closed,") and flood.endswith(" 0 answered"), flood
        assert "not a hello with the token" not in owner_since(start), owner_since(start)

        start = cursor()
        pose("--ez bind true --ei duration 30000")
        assert posed(1, "bind") == "pose bind: bound"
        machine.succeed("systemctl restart puppetroid.service")
        linked(start)
        assert len(said("bind")) == 1, said("bind")
        assert posed(2, "bind") == "pose bind: nobody connected"
        assert "Address already in use" not in owner_since(start), owner_since(start)

        post("posed", "posed-2")
        machine.wait_until_succeeds(f"[ $({received('posed-2')}) -ge 1 ]", timeout=60)
        assert machine.succeed(received("posed by an app")).strip() == "0"

    with subtest("a link that the companion drops is seen closed at once"):
        start = cursor()
        dropped = now()
        machine.succeed(f"{adb} shell am broadcast -n puppetroid.companion/.TokenReceiver --es token dropped --es address localabstract:nowhere")
        took = closed_after(start, "the companion closed the link", dropped)
        print(f"the owner saw the dropped link after {took:.3f} s")
        assert took < 2, took
        linked(start)

    with subtest("a phone that stops answering is seen closed within the silence of the heartbeat"):
        start = cursor()
        paused = now()
        machine.succeed(f"{adb} emu avd pause")
        try:
            took = closed_after(start, "no line from the companion in 6 s", paused)
        finally:
            machine.succeed(f"{adb} emu avd resume")
        print(f"the owner saw the silent link after {took:.3f} s")
        assert 4 <= took <= 8, took
        silent = "select(.kind == \"link\" and .why == \"no line from the companion in 6 s\")"
        machine.succeed(f"journalctl -t puppetroid-audit -o cat | jq -e '{silent}'")
        linked(start)
        post("awake", "awake-1")
        machine.wait_until_succeeds(f"[ $({received('awake-1')}) -ge 1 ]", timeout=60)

    with subtest("100 notifications reach the adapter, 95% within 1 second"):
        machine.succeed(
            "for i in $(seq 1 100); do "
            "date +%s.%N | sed \"s/^/$i /\" >> /tmp/sent; "
            f"{adb} shell cmd notification post -t perf perf \"perf-$i\"; "
            "sleep 0.2; done"
        )
        machine.sleep(5)
        sent = dict(line.split() for line in machine.succeed("cat /tmp/sent").splitlines())
        arrived: dict[str, float] = {}
        for line in machine.succeed(f"cat {events}").splitlines():
            entry = json.loads(line)
            text = str(entry.get("text", ""))
            if text.startswith("perf-"):
                arrived.setdefault(text.removeprefix("perf-"), float(entry["received"]))
        missing = sorted(set(sent) - set(arrived), key=int)
        assert not missing, f"notifications that never arrived: {missing}"
        latencies = sorted(arrived[i] - float(t) for i, t in sent.items())
        p95 = latencies[94]
        print(f"post to adapter: median {latencies[49]:.3f} s, p95 {p95:.3f} s")
        assert p95 <= 1.0, f"p95 {p95:.3f} s is above 1 second"

    with subtest("the audit holds one record per request of the test adapter, and its chain verifies"):
        def called():
            lines = machine.succeed(f"jq -c 'select(.called) | .called' {events}").split()
            return Counter(json.loads(line) for line in lines)

        check_audit(machine, "adapter:test", called, {"op", "link", "run", "adb"}, ["답장 확인"])

    with subtest("two replies through a notification that the test app cancelled reach the test app"):
        def chats(event):
            return [e for line in machine.succeed(f"cat {events}").splitlines() if (e := json.loads(line)).get("event") == event and e["key"] == chat["key"]]

        for receiver, event in ((".Chat", "posted"), (".Cancel", "removed")):
            before = len(chats(event))
            machine.succeed(f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/{receiver}")
            with machine.nested(f"waiting for {event}"):
                retry(lambda _: len(chats(event)) > before, timeout=dt.timedelta(seconds=60))
        cancelled = chats("removed")[-1]
        for text in ("지운-뒤-첫째", "지운-뒤-둘째"):
            outcome = json.loads(machine.succeed(f"runuser -u test-adapter -- reply {cancelled['session']} '{cancelled['key']}' {text}"))
            assert outcome == {"outcome": "executed"}, outcome
            machine.wait_until_succeeds(f"{adb} logcat -d -v raw -s PuppetroidTestApp:I | grep -qx 'reply: {text}'", timeout=30)

    with subtest("a reply to an acknowledged notification runs after only the owner restarted"):
        def companion():
            return machine.succeed(f"{adb} shell pidof puppetroid.companion").strip()

        machine.succeed(f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Post")
        machine.sleep(5)
        posted = json.loads(machine.succeed(f"jq -sc 'map(select(.event == \"posted\" and .package == \"${testPackage}\")) | last' {events}"))
        delivered = machine.succeed(f"cat {events}").count(posted["key"])
        process, start = companion(), cursor()
        machine.succeed("systemctl restart puppetroid.service")
        linked(start)
        assert companion() == process, (process, companion())
        machine.sleep(5)
        assert machine.succeed(f"cat {events}").count(posted["key"]) == delivered, "the notification came again"
        outcome = json.loads(machine.succeed(f"runuser -u test-adapter -- reply {posted['session']} '{posted['key']}' 다시-답장"))
        assert outcome == {"outcome": "executed"}, outcome
        machine.wait_until_succeeds(f"{adb} logcat -d -v raw -s PuppetroidTestApp:I | grep -qx 'reply: 다시-답장'", timeout=30)

    with subtest("while the audit file cannot be written, the ops that act are refused"):
        audit = "/var/lib/puppetroid/audit"
        unavailable = f"jq -e '.audit == \"unavailable\"' {status}"

        def replies():
            return machine.succeed(f"{adb} logcat -d -v raw -s PuppetroidTestApp:I | grep -c '^reply: ' || true").strip()

        def outcomes(kind):
            return int(machine.succeed(f"jq -s 'map(select(.{kind})) | length' {events}"))

        assert machine.succeed(f"findmnt -no FSTYPE {audit}").strip() == "tmpfs"
        machine.fail(f"dd if=/dev/zero of={audit}/zeros bs=4096")
        machine.wait_until_succeeds(f"systemctl reload puppetroid.service; sleep 1; {unavailable}", timeout=60)
        assert "No space left on device" in json.loads(machine.succeed(f"cat {status}"))["auditError"]

        replied, refused = replies(), outcomes("refused")
        machine.succeed(f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Post")
        machine.wait_until_succeeds(f"[ $(jq -s 'map(select(.refused)) | length' {events}) -gt {refused} ]", timeout=60)
        last = json.loads(machine.succeed(f"jq -sc 'map(select(.refused)) | last' {events}"))
        assert last["op"] == "notifications.reply", last
        assert last["refused"].startswith("audit unavailable: "), last
        status_code, out = machine.execute("puppetroid shell -- true 2>&1")
        assert status_code != 0 and "audit unavailable: " in out, (status_code, out)
        machine.sleep(2)
        assert replies() == replied, (replies(), replied)

        machine.succeed(f"rm {audit}/zeros")
        machine.execute("puppetroid audit verify")
        machine.wait_until_fails(unavailable, timeout=30)
        machine.succeed(f"jq -e 'has(\"audit\") | not' {status}")

        executed = outcomes("reply")
        machine.succeed(f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Post")
        machine.wait_until_succeeds(f"[ $(jq -s 'map(select(.reply)) | length' {events}) -gt {executed} ]", timeout=60)
        assert json.loads(machine.succeed(f"jq -sc 'map(select(.reply)) | last' {events}"))["reply"]["outcome"] == "executed"

        journal = {json.loads(line)["id"] for line in machine.succeed("journalctl -t puppetroid-audit -o cat").splitlines()}
        kept = {json.loads(line)["id"] for line in machine.succeed(f"cat {audit}/metadata-*.jsonl").splitlines()}
        missing = sorted(journal - kept)
        assert missing and max(kept) > max(missing), (missing, max(kept))
        status_code, out = machine.execute("puppetroid audit verify")
        print(f"audit verify after the full disk: {out.strip()}; ids missing from the file: {missing[0]} to {missing[-1]}")
        assert status_code != 0 and f"broken at id {missing[0]}:" in out, (status_code, out)
  '';
}
