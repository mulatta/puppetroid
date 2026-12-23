{
  testers,
  runCommand,
  android-tools,
  androidenv,
  writers,
  module,
  smsModule,
  puppetroid-adapter,
}:
let
  sender = "5550100";
  token = "invented-token";
  backlog = 300;
  mmscPort = "7442";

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

  smsAdapter = writers.writePython3Bin "sms-adapter" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./helpers/sms-adapter.py
  );

  mmsc = writers.writePython3Bin "mmsc" { } (builtins.readFile ./helpers/mmsc.py);
in
testers.runNixOSTest {
  name = "puppetroid-sms";

  nodes.machine =
    { lib, pkgs, ... }:
    {
      imports = [
        module
        smsModule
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
        adapters.texts = {
          device = "phone";
          user = "sms-adapter";
          requires.sms = true;
        };
        adapters.sms = {
          device = "phone";
          sms.country = "+1";
          chat = {
            enable = true;
            clients.first = {
              tokenHash = "sha256:${builtins.hashString "sha256" token}";
              send = true;
            };
          };
        };
      };

      systemd.services.puppetroid-sms.wantedBy = lib.mkForce [ ];

      users.users.sms-adapter = {
        isSystemUser = true;
        group = "sms-adapter";
      };
      users.groups.sms-adapter = { };

      # adb scans emulator ports only when its server starts.
      systemd.services.puppetroid.wantedBy = lib.mkForce [ ];

      systemd.services.sms-adapter = {
        after = [ "puppetroid.service" ];
        requires = [ "puppetroid.service" ];
        serviceConfig = {
          User = "sms-adapter";
          Group = "sms-adapter";
          StateDirectory = "sms-adapter";
          ExecStart = "${smsAdapter}/bin/sms-adapter /var/lib/sms-adapter/events.jsonl ${sender}";
        };
      };

      environment.etc = {
        "puppetroid-test/adbkey".source = "${adbkey}/adbkey";
        "puppetroid-test/serial-phone".text = "emulator-5554";
      };

      environment.systemPackages = [
        pkgs.android-tools
        pkgs.curl
        pkgs.jq
        pkgs.sqlite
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
          # An empty token lets adb emu use the console without authentication.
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
    ${builtins.readFile ./helpers/audit-check.py}

    adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
    events = "/var/lib/sms-adapter/events.jsonl"
    status = "/var/lib/puppetroid/phone/status.json"

    api = "curl -sf -H 'Authorization: Bearer ${token}' http://127.0.0.1:7441"
    stream = "/tmp/stream"

    counted = "sqlite3 'file:/var/lib/puppetroid-sms/state.db?mode=ro' 'SELECT count(*) FROM messages'"

    def stored():
        senders = machine.succeed("puppetroid-sms chats senders ${sender}")
        return sum(int(line.split("\t")[2]) for line in senders.splitlines())

    def kept_by_phone():
        found = "map(select(.table)) | unique_by([.table, .id]) | length"
        return int(machine.succeed(f"jq -s '{found}' {events}"))

    def held_by_phone():
        queries = (
            "content://sms --where 'type IN (1, 2)'",
            "content://mms --where 'msg_box IN (1, 2) AND m_type IN (128, 132)'",
        )
        rows = "".join(machine.succeed(f"{adb} shell \"content query --projection _id --uri {q}\"") for q in queries)
        return sum(line.startswith("Row: ") for line in rows.splitlines())

    def streamed(text):
        found = f"grep -m1 '\"text\": \"{text}\"' {stream}"
        line = machine.wait_until_succeeds(found, timeout=60)
        arrived, data = line.split(" ", 1)
        return float(arrived), json.loads(data.removeprefix("data: "))

    def link_service(adb=adb):
        dumped = machine.succeed(f"{adb} shell dumpsys activity services puppetroid.companion")
        return next((r for r in dumped.split("* ServiceRecord{") if ".LinkService}" in r.splitlines()[0]), "")

    def audited(kind):
        lines = machine.succeed(f"journalctl -t puppetroid-audit -o cat | jq -c 'select(.kind == \"{kind}\")'").splitlines()
        return [json.loads(line) for line in lines]

    def row(kind, body):
        found = f"map(select(.type == \"{kind}\" and .body == \"{body}\")) | first"
        try:
            return json.loads(machine.wait_until_succeeds(f"jq -sce '{found}' {events}", timeout=60))
        except Exception:
            print(machine.execute(f"{adb} shell content query --uri content://sms --projection _id:type:body | tail -n 5")[1])
            print(machine.execute(f"{adb} logcat -b all -d | grep -iE 'sms|messaging|puppetroid' | tail -n 300")[1])
            raise

    machine.wait_for_unit("multi-user.target")
    machine.succeed("systemctl start emulator.service")
    machine.wait_for_console_text("Boot completed", timeout=900)
    machine.succeed("install -m 0400 ${../../../android/companion/test.keystore} /run/companion.keystore")
    machine.succeed("printf android | install -m 0400 /dev/stdin /run/companion.password")
    machine.succeed("systemctl start puppetroid.service")

    with subtest("the owner installs the companion and grants it the SMS permissions"):
        machine.wait_until_succeeds(f"jq -e '.findings == []' {status}", timeout=300)
        granted = machine.succeed(f"{adb} shell dumpsys package puppetroid.companion")
        for permission in ("READ_SMS", "RECEIVE_SMS", "SEND_SMS"):
            assert f"android.permission.{permission}: granted=true" in granted, permission
        machine.wait_until_succeeds("journalctl -u puppetroid | grep -q 'phone: companion link up'", timeout=120)

    with subtest("the link stays up while nothing happens on the phone"):
        machine.sleep(60)
        links = audited("link")
        assert [link["event"] for link in links] == ["up"], links

    with subtest("the service holds the link though the companion may show no notification"):
        assert "isForeground=true" in link_service(), link_service()
        assert "POST_NOTIFICATIONS" not in machine.succeed(f"{adb} shell dumpsys package puppetroid.companion")
        machine.fail(f"{adb} shell dumpsys notification | grep -q 'NotificationRecord.*pkg=puppetroid.companion '")

    with subtest("a companion that a person stops in the list of active apps is linked again after one retry"):
        def starts():
            return [r for r in audited("adb") if "start-foreground-service" in r["argv"]]

        links, started = len(audited("link")), len(starts())
        # SystemUI's FgsManagerController calls stopAppForUser, as this command does.
        stopped = float(machine.succeed(f"date +%s.%N; {adb} shell am stop-app puppetroid.companion"))
        machine.sleep(20)
        closed, up = audited("link")[links:]
        assert (closed["event"], up["event"]) == ("closed", "up"), (closed, up)
        assert len(starts()) == started + 1, starts()[started:]
        assert "isForeground=true" in link_service(), link_service()
        print(f"closed {closed['time'] - stopped:.1f} s and up again {up['time'] - stopped:.1f} s after the stop")

    with subtest("an adapter that reads sms without the claim is refused its send"):
        machine.succeed("systemctl start sms-adapter.service")
        refused = json.loads(machine.wait_until_succeeds(f"jq -sce 'map(select(.refused)) | first' {events}", timeout=120))
        assert refused["refused"] == "adapter 'texts' holds no claim sms", refused
        machine.sleep(10)
        held = machine.succeed(f"{adb} shell \"content query --projection body --uri content://sms\"")
        assert "puppetroid sent" not in held, held
        found = "select(.op == \"sms.send\" and .peer == \"adapter:texts\")"
        record = json.loads(machine.succeed(f"journalctl -t puppetroid-audit -o cat | jq -c '{found}'"))
        assert (record["result"], record["claim"]) == ("error: " + refused["refused"], "sms"), record

    with subtest("an SMS that arrives reaches the adapter through the store"):
        started = float(machine.succeed(f"date +%s.%N; {adb} emu sms send ${sender} puppetroid-inbound >&2"))
        inbound = row("inbox", "puppetroid-inbound")
        assert inbound["address"] == "${sender}", inbound
        print(f"SMS to adapter: {inbound['received'] - started:.3f} s")

    with subtest("an adapter that starts again finds the SMS still in the store"):
        machine.succeed("systemctl restart sms-adapter.service")
        machine.wait_until_succeeds(
            f"[ $(jq -s 'map(select(.body == \"puppetroid-inbound\")) | length' {events}) = 2 ]",
            timeout=120,
        )

    with subtest("the sms adapter backfills every row that sms.read returns"):
        for n in range(${toString backlog}):
            machine.succeed(f"{adb} emu sms send ${sender} puppetroid-backlog-{n}")
        row("inbox", "puppetroid-backlog-${toString (backlog - 1)}")
        kept = kept_by_phone()
        held = held_by_phone()
        assert kept == held > ${toString backlog}, (kept, held)
        started, ended = map(float, machine.succeed(
            "date +%s.%N; systemctl start puppetroid-sms.service;"
            f" for _ in $(seq 2400); do [ \"$({counted} 2>/dev/null)\" = {kept} ] && break; sleep 0.05; done;"
            " date +%s.%N"
        ).split())
        print(f"backfill of {kept} rows: {ended - started:.3f} s from the start of the unit until the store held them")
        assert stored() == kept, stored()

    with subtest("an SMS reaches the adapter's event stream within two seconds"):
        machine.succeed("puppetroid-sms chats allow ${sender} --client first")
        machine.succeed(
            f"(curl -sfN -H 'Authorization: Bearer ${token}' 'http://127.0.0.1:7441/v1/events?after=0'"
            f" | while IFS= read -r line; do case $line in data:*) echo \"$(date +%s.%N) $line\";; esac; done > {stream}) >/dev/null 2>&1 &"
        )
        machine.sleep(1)
        started = float(machine.succeed(f"date +%s.%N; {adb} emu sms send ${sender} puppetroid-streamed >&2"))
        arrived, message = streamed("puppetroid-streamed")
        print(f"SMS to the event stream: {arrived - started:.3f} s")
        assert (message["chat_id"], message["sender_key"]) == ("${sender}", "${sender}"), message
        assert message["message_id"].startswith("sms:"), message
        assert arrived - started < 2, arrived - started

    with subtest("an MMS with two pictures reaches the API as two ready files with the same bytes"):
        attached = (
            ("image/jpeg", "one.jpg", "\\377\\330\\377", 1 << 20),
            ("image/png", "two.png", "\\211PNG\\r\\n\\032\\n", 4096),
            ("video/3gpp", "three.3gp", "invented", 4096),
            ("application/pdf", "four.pdf", "%%PDF-", 4096),
        )
        mms = "content://mms"
        machine.succeed(
            f"{adb} shell cmd appops set com.android.shell WRITE_SMS allow",
            f"{adb} shell content insert --uri {mms}/1/addr --bind address:s:${sender} --bind type:i:137 --bind charset:i:106",
            f"{adb} shell content insert --uri {mms}/1/part --bind seq:i:0 --bind ct:s:text/plain --bind text:s:puppetroid-pictures",
        )
        for seq, (mime, name, start, size) in enumerate(attached, 1):
            machine.succeed(
                f"{adb} shell content insert --uri {mms}/1/part --bind seq:i:{seq} --bind ct:s:{mime} --bind name:s:{name} --bind cl:s:{name}",
                f"(printf '{start}'; head -c {size} /dev/urandom) | head -c {size} > /tmp/{name}",
            )
        listed = machine.succeed(f"{adb} shell content query --uri {mms}/1/part --projection _id:name")
        parts = {row.split("name=")[1]: row.split("_id=")[1].split(",")[0] for row in listed.splitlines()}
        for _, name, _, _ in attached:
            machine.succeed(f"{adb} shell content write --uri {mms}/part/{parts[name]} < /tmp/{name}")
        started = float(machine.succeed(
            f"date +%s.%N; {adb} shell content insert --uri {mms} --bind msg_box:i:1 --bind m_type:i:132"
            " --bind date:l:$(date +%s) --bind thread_id:l:1 >&2"
        ))
        arrived, message = streamed("puppetroid-pictures")
        assert (message["message_id"], message["chat_id"]) == ("mms:1", "${sender}"), message
        assert [(f["name"], f["state"], f["mime"], f["size"], f.get("reason")) for f in message["files"]] == [
            ("one.jpg", "ready", "image/jpeg", 1 << 20, None),
            ("two.png", "ready", "image/png", 4096, None),
            ("three.3gp", "failed", "video/3gpp", None, "unsupported_type"),
            ("four.pdf", "failed", "application/pdf", None, "unsupported_type"),
        ], message
        for file in message["files"][:2]:
            machine.succeed(f"{api}/v1/files/{file['id']} | cmp - /tmp/{file['name']}")
        print(f"MMS with 1 MiB to the event stream: {arrived - started:.3f} s")
        assert arrived - started <= 5, f"{arrived - started:.3f} s is above 5 seconds"

    with subtest("an MMS that Android writes in steps reaches the API whole and delays no SMS"):
        machine.succeed(
            f"{adb} shell content insert --uri {mms} --bind msg_box:i:1 --bind m_type:i:132"
            " --bind date:l:$(date +%s) --bind thread_id:l:1 >&2"
        )
        machine.sleep(1)
        started = float(machine.succeed(f"date +%s.%N; {adb} emu sms send ${sender} puppetroid-meanwhile >&2"))
        arrived, _ = streamed("puppetroid-meanwhile")
        print(f"SMS while an MMS is written to the event stream: {arrived - started:.3f} s")
        assert arrived - started < 2, arrived - started
        machine.succeed(
            f"{adb} shell content insert --uri {mms}/2/part --bind seq:i:0 --bind ct:s:text/plain --bind text:s:puppetroid-steps",
            f"{adb} shell content insert --uri {mms}/2/part --bind seq:i:1 --bind ct:s:image/png --bind name:s:two.png --bind cl:s:two.png",
        )
        listed = machine.succeed(f"{adb} shell content query --uri {mms}/2/part --projection _id --where \"\\\"name='two.png'\\\"\"")
        machine.succeed(f"{adb} shell content write --uri {mms}/part/{listed.split('_id=')[1].strip()} < /tmp/two.png")
        machine.sleep(1)
        machine.succeed(f"{adb} shell content insert --uri {mms}/2/addr --bind address:s:${sender} --bind type:i:137 --bind charset:i:106")
        _, message = streamed("puppetroid-steps")
        assert (message["message_id"], message["chat_id"]) == ("mms:2", "${sender}"), message
        assert [(f["name"], f["state"], f["size"]) for f in message["files"]] == [("two.png", "ready", 4096)], message

    with subtest("an SMS that comes while only the link is down reaches the adapters without a second one"):
        links = len(audited("link"))
        machine.succeed(
            f"{adb} shell am broadcast -n puppetroid.companion/.TokenReceiver --es token dropped --es address localabstract:nowhere;"
            f" {adb} emu sms send ${sender} puppetroid-unlinked"
        )
        listed = f"{adb} shell \"content query --projection body --uri content://sms\" | grep -q puppetroid-unlinked"
        held = float(machine.succeed(f"until {listed}; do sleep 0.2; done; date +%s.%N"))
        inbound = row("inbox", "puppetroid-unlinked")
        closed, up = audited("link")[links:]
        assert (closed["event"], up["event"]) == ("closed", "up"), (closed, up)
        assert up["time"] < inbound["received"], (up, inbound)
        print(f"in the store {up['time'] - held:.1f} s before the link, at the adapter {inbound['received'] - up['time']:.1f} s after it")
        streamed("puppetroid-unlinked")

    with subtest("a reply through the API is sent and audited with its outbox item"):
        body = json.dumps({"chat_id": "${sender}", "text": "puppetroid-chat-sent", "client_key": "vm-1"})
        item = json.loads(machine.succeed(f"{api}/v1/outbox -H 'Content-Type: application/json' -d '{body}'"))
        machine.wait_until_succeeds(f"{api}/v1/outbox/{item['id']} | jq -e '.state == \"executed\"'", timeout=120)
        found = f"select(.op == \"sms.send\" and .ref == \"outbox:{item['id']}\")"
        record = json.loads(machine.succeed(f"journalctl -t puppetroid-audit -o cat | jq -c '{found}'"))
        assert (record["peer"], record["result"], record["claim"]) == ("adapter:sms", "executed", "sms"), record
        mine = row("sent", "puppetroid-chat-sent")
        assert (mine["table"], mine["address"], mine["media"]) == ("sms", "${sender}", []), mine
        journal = "\n".join(whole_lines(machine, "journalctl -t puppetroid-audit -o cat"))
        assert "puppetroid-chat-sent" not in journal and "${sender}" not in journal
        _, echoed = streamed("puppetroid-chat-sent")
        assert (echoed["sender"], echoed["sender_key"]) == ("me", None), echoed

    with subtest("a reply that the carrier takes as an MMS leaves as one and reads back once as the phone's own"):
        machine.succeed("systemd-run --unit mmsc ${mmsc}/bin/mmsc ${mmscPort} /tmp/mmsc")
        machine.succeed(
            f"{adb} shell \"su 0 content update --uri content://telephony/carriers --bind mmsproxy:s:10.0.2.2 --bind mmsport:s:${mmscPort} --where \\\"numeric='310260'\\\"\"",
            f"{adb} shell su 0 cmd phone cc set-value enabledMMS true",
            f"{adb} shell su 0 cmd phone cc set-value smsToMmsTextLengthThreshold 80",
        )
        machine.wait_until_succeeds(f"{adb} shell su 0 cmd phone cc get-value smsToMmsTextLengthThreshold | grep -qw 80", timeout=30)
        before, sent_sms = stored(), held_by_phone()
        text = "puppetroid-long " + "가나다라마바사아자차" * 20
        body = json.dumps({"chat_id": "${sender}", "text": text, "client_key": "vm-2"})
        item = json.loads(machine.succeed(f"{api}/v1/outbox -H 'Content-Type: application/json' -d '{body}'"))
        machine.wait_until_succeeds(f"{api}/v1/outbox/{item['id']} | jq -e '.state == \"executed\"'", timeout=120)
        _, echoed = streamed(text)
        assert (echoed["message_id"].split(":")[0], echoed["chat_id"], echoed["sender"], echoed["files"]) == ("mms", "${sender}", "me", []), echoed
        machine.sleep(5)
        assert (stored(), held_by_phone()) == (before + 1, sent_sms + 1), (stored(), held_by_phone())
        assert len(machine.succeed("cat /tmp/mmsc").splitlines()) == 1

    with subtest("the sms adapter starts again without a duplicate"):
        before = stored()
        machine.succeed("systemctl restart puppetroid-sms.service")
        machine.wait_until_succeeds("curl -sf http://127.0.0.1:7441/healthz", timeout=60)
        machine.succeed(f"{adb} emu sms send ${sender} puppetroid-after-restart")
        machine.wait_until_succeeds(f"[ $({counted}) = {before + 1} ]", timeout=60)
        assert stored() == before + 1, stored()
  '';
}
