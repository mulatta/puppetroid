{
  lib,
  testers,
  callPackage,
  python3,
  writers,
  writeShellApplication,
  module,
  companion-test,
  puppetroid-adapter,
  puppetroid-client,
}:
let
  testPackage = "puppetroid.testapp";

  emulator = callPackage ./emulator.nix { };

  sources = lib.fileset.toSource {
    root = ../../../tests/adapter/chat;
    fileset = lib.fileset.unions [
      ../../../tests/adapter/chat/patient_adapter.py
      ../../../tests/adapter/chat/invented.py
      ../../../tests/adapter/chat/invented.toml
      ../../../tests/adapter/chat/photo_owner.py
    ];
  };

  python = "${python3.withPackages (_: [ puppetroid-adapter ])}/bin/python3";

  invented = writeShellApplication {
    name = "puppetroid-invented";
    text = ''
      exec ${python} ${sources}/patient_adapter.py "$@"
    '';
  };

  mcpClient = writers.writePython3Bin "mcp-client" {
    libraries = ps: [
      ps.mcp
      ps.pillow
    ];
    doCheck = false;
  } (builtins.readFile ./helpers/mcp-client.py);

  tokens = {
    first = "invented-token";
    second = "invented-second-token";
    third = "invented-third-token";
  };
  agentToken = "invented-agent-token";
  deskToken = "invented-desk-token";

  personToken = "invented-token-of-a-person";

  clientSocket = writers.writePython3Bin "client-socket" { } (
    builtins.readFile ./helpers/client-socket.py
  );
in
testers.runNixOSTest {
  name = "puppetroid-chat";

  nodes.machine =
    { pkgs, ... }:
    {
      imports = [
        emulator.phone
        emulator.owner
        emulator.signing.node
        module
      ];

      environment.etc."puppetroid-test/person".text = personToken;
      environment.systemPackages = [
        clientSocket
        mcpClient
        pkgs.android-tools
        pkgs.curl
        pkgs.jq
      ];

      puppetroid = {
        devices.phone1.serialFile = "/etc/puppetroid-test/serial-phone";
        adapters.invented = {
          device = "phone1";
          package = invented;
          claims = [ "notifications/${testPackage}" ];
          grants.share.app = testPackage;
          requires.apps.${testPackage} = {
            state = "installed";
            apk = companion-test;
            permissions."android.permission.POST_NOTIFICATIONS" = "grant";
          };
          chat = {
            enable = true;
            sendFiles = true;
            clients = lib.mapAttrs (name: token: {
              tokenHash = "sha256:${builtins.hashString "sha256" token}";
              send = if name == "third" then "none" else "listed";
            }) tokens;
          };
        };
        clients.person = {
          device = "phone1";
          apps = [ ];
          take = true;
          tokenHash = "sha256:${builtins.hashString "sha256" personToken}";
        };
        gateway.enable = true;
        gateway.listen = "0.0.0.0:7442";
        clients.agent = {
          device = "phone1";
          apps = [ testPackage ];
          tokenHash = "sha256:${builtins.hashString "sha256" agentToken}";
        };
        clients.desk = {
          device = "phone1";
          apps = "all";
          shell = true;
          configure = true;
          audit = true;
          services = true;
          tokenHash = "sha256:${builtins.hashString "sha256" deskToken}";
        };
      };
      networking.firewall.allowedTCPPorts = [ 7442 ];

      systemd.services.puppetroid-gateway.wantedBy = lib.mkForce [ ];
      systemd.services.puppetroid-invented.wantedBy = lib.mkForce [ ];
    };

  nodes.desk = {
    environment.systemPackages = [ puppetroid-client ];
  };

  testScript = ''
    import re
    import shlex

    ${builtins.readFile ./helpers/audit-check.py}

    machine.wait_for_unit("multi-user.target")
    ${emulator.boot}
    ${emulator.signing.script}
    machine.succeed("systemctl start puppetroid.service puppetroid-invented.service")
    machine.wait_for_unit("puppetroid.service")
    machine.wait_for_unit("puppetroid-invented.service")

    with subtest("the adapter runs as its own user with its own state directory"):
        user = machine.succeed("systemctl show -P User puppetroid-invented.service").strip()
        assert user == "puppetroid-invented", user
        machine.succeed("id -nG puppetroid-invented | grep -w puppetroid-adapters")
        machine.wait_for_file("/var/lib/puppetroid-invented/state.db")
        owner = machine.succeed("stat -c '%U %a' /var/lib/puppetroid-invented").strip()
        assert owner == "puppetroid-invented 700", owner

    with subtest("the adapter reaches the owner's socket"):
        machine.wait_until_succeeds("curl -sf http://127.0.0.1:7441/healthz", timeout=60)

    with subtest("the command on the PATH runs as the adapter's user"):
        machine.succeed("puppetroid-invented chats list")
        machine.fail("su -s /bin/sh nobody -c 'puppetroid-invented chats list'")

    def agent(token, *steps):
        said = machine.succeed(f"mcp-client http://127.0.0.1:7441/mcp {token} {shlex.quote(json.dumps(steps))}")
        return [json.loads(line) for line in said.splitlines()][1:]

    def read(answer):
        assert not answer["isError"], answer
        return json.loads(answer["text"])

    def call(token, path, options=""):
        said = machine.succeed(
            f"curl -s -w '\n%{{http_code}}' -H 'Authorization: Bearer {token}' {options} http://127.0.0.1:7441/v1/{path}"
        )
        body, status = said.rsplit("\n", 1)
        return int(status), json.loads(body)

    with subtest("an agent lists the chats, reads a message of the test app and answers it once"):
        adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
        first, third = "${tokens.first}", "${tokens.third}"

        def write(message, extras=""):
            machine.succeed(f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Invented --es chat 2003 --el message {message} {extras} >&2")

        machine.wait_until_succeeds("journalctl -u puppetroid | grep -q 'phone1: companion link up'", timeout=300)
        machine.succeed("puppetroid-invented chats allow 2003 --send first --read third")
        write(1)
        machine.wait_until_succeeds("puppetroid-invented messages --chat 2003 | grep -q .", timeout=60)

        listed, chats, page = agent(first, ["list", {}], ["chats", {}], ["messages", {"chat": "2003"}])
        assert set(listed["tools"]) == {"chats", "messages", "file", "send", "sent"}, listed
        assert [(c["chat_id"], c["name"], c["can_reply"]) for c in read(chats)["chats"]] == [("2003", "친구", True)], chats
        page = read(page)
        assert [(m["sender"], m["text"]) for m in page["messages"]] == [("친구", "답장해 주세요")], page

        answered = {"chat": page["chat"], "store": page["store"], "text": "invented by an agent", "after": page["position"]}
        queued = read(agent(first, ["send", answered])[0])
        machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp | grep -q 'reply: invented by an agent'", timeout=60)
        write(2)
        machine.wait_until_succeeds("puppetroid-invented messages --chat 2003 | wc -l | grep -qx 2", timeout=60)
        repeated, state, stale = agent(
            first,
            ["send", answered],
            ["sent", {"id": queued["id"]}],
            ["send", answered | {"text": "invented too late"}],
        )
        assert read(repeated) == read(state) == queued | {"state": "executed", "reason": None}, (queued, repeated, state)
        assert stale["isError"], stale
        refusal = json.loads(stale["text"])
        assert (refusal["state"], [m["message_id"] for m in refusal["messages"]]) == ("not_sent", ["2"]), refusal

        listed, chats, refused = agent(third, ["list", {}], ["chats", {}], ["send", answered])
        assert set(listed["tools"]) == {"chats", "messages", "file"}, listed
        assert [(c["chat_id"], c["can_reply"]) for c in read(chats)["chats"]] == [("2003", False)], chats
        assert "no tool" in refused["error"], refused
        chats, hidden, unknown = agent("${tokens.second}", ["chats", {}], ["messages", {"chat": "2003"}], ["messages", {"chat": "2999"}])
        assert read(chats) == {"chats": []}, chats
        assert hidden["isError"] and hidden["text"].replace("2003", "2999") == unknown["text"], (hidden, unknown)


    def converse(message, shortcut):
        machine.succeed(f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Friend --es id {shortcut} >&2")
        write(message, f"--es shortcut {shortcut}")
        machine.wait_until_succeeds(f"puppetroid-invented messages --chat 2003 | wc -l | grep -qx {message}", timeout=60)

    def post_file(name, key=None):
        return call(first, f"'outbox/files?chat_id=2003&client_key={key or name}&name={name}'", f"--data-binary @/tmp/{name}")

    def becomes(item, state):
        machine.wait_until_succeeds(
            f"curl -sf -H 'Authorization: Bearer {first}' http://127.0.0.1:7441/v1/outbox/{item['id']} | grep -q '\"state\": \"{state}\"'",
            timeout=120,
        )

    def said_by_the_app(shortcut):
        logged = machine.succeed(f"{adb} logcat -d -v raw -s PuppetroidTestApp:I").splitlines()
        return [line for line in logged if shortcut in line]

    def leaves(shortcut):
        machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp:I | grep -q 'share: left {shortcut}'", timeout=30)

    def nothing_stays_behind():
        machine.wait_until_succeeds("test -z \"$(ls -A /var/lib/puppetroid-invented/outgoing)\"", timeout=30)
        machine.wait_until_succeeds(f"test -z \"$({adb} shell su 0 ls /data/data/puppetroid.companion/cache/files 2>/dev/null)\"", timeout=30)

    with subtest("a file goes from a request to the app that shows it"):
        machine.succeed(f"{adb} shell 'svc power stayon true; input keyevent WAKEUP'")
        machine.succeed("head -c 1048576 /dev/urandom > /tmp/a.png; head -c 1048576 /dev/urandom > /tmp/b.png")
        converse(3, "friend-7")
        status, queued = post_file("a.png")
        assert (status, queued["state"]) == (202, "queued"), (status, queued)
        becomes(queued, "executed")
        leaves("friend-7")
        sha256 = machine.succeed("sha256sum /tmp/a.png").split()[0]
        assert said_by_the_app("friend-7") == [
            "share: 1 to friend-7",
            f"shared: friend-7 a.png 1048576 image/png {sha256}",
            "share: left friend-7",
        ], said_by_the_app("friend-7")
        assert post_file("a.png") == (202, queued | {"state": "executed"})
        nothing_stays_behind()
        replies = machine.succeed(f"{adb} logcat -d -s PuppetroidTestApp:I -v raw | grep '^reply: '").splitlines()
        assert replies == ["reply: invented by an agent"], replies

    with subtest("beside an older file, a file is told as sent only when the app has it and shows it"):
        behaviours = {
            "again-posts-at-once": "executed",
            "again-opens-after-3": "executed",
            "again-asks-first": "unknown",
            "again-only-peeks": "unknown",
            "never-sends": "unknown",
        }
        for message, (behaviour, state) in enumerate(behaviours.items(), 4):
            converse(message, behaviour)
            status, queued = post_file("a.png", behaviour)
            assert (status, queued["state"]) == (202, "queued"), (status, queued)
            becomes(queued, state)
            leaves(behaviour)
            assert post_file("a.png", behaviour) == (202, queued | {"state": state})
            nothing_stays_behind()
        print(machine.succeed(f"{adb} logcat -d -v epoch -s PuppetroidTestApp:I | grep share"))
        for behaviour in behaviours:
            said = [line for line in said_by_the_app(behaviour) if line.startswith("share: ")]
            assert said == [f"share: 1 to {behaviour}", f"share: left {behaviour}"], said

    with subtest("a file that finds an agent on the screen between two of its calls fails at once, and the agent goes on"):
        def on_the_screen(count):
            machine.wait_until_succeeds(f"[ $(wc -l < /run/on-the-screen.jsonl) -ge {count} ]", timeout=120)
            return [json.loads(line) for line in machine.succeed("cat /run/on-the-screen.jsonl").splitlines()]

        def item(queued):
            status, found = call(first, f"outbox/{queued['id']}")
            assert status == 200, (status, found)
            return found["state"], found["reason"]

        converse(9, "friend-8")
        machine.succeed("systemctl start puppetroid-gateway.service")
        machine.wait_for_open_port(7442)
        steps = [
            ["nodes", {}],
            ["app_start", {"package_name": "${testPackage}"}],
            ["sleep", 8],
            ["click", {"resourceId": "${testPackage}:id/send"}],
            ["done", {}],
        ]
        machine.succeed(
            "systemd-run --unit=on-the-screen -p StandardOutput=file:/run/on-the-screen.jsonl"
            f" mcp-client http://127.0.0.1:7442/mcp ${agentToken} {shlex.quote(json.dumps(steps))}"
        )
        assert not on_the_screen(3)[2]["isError"], on_the_screen(3)
        status, file = post_file("a.png", "while-in-use")
        assert (status, file["state"]) == (202, "queued"), (status, file)
        body = json.dumps({"chat_id": "2003", "text": "invented behind a file", "client_key": "behind-a-file"})
        status, behind = call(first, "outbox", f"-d '{body}'")
        assert (status, behind["state"]) == (202, "queued"), (status, behind)
        becomes(file, "failed")
        becomes(behind, "executed")
        assert item(file) == ("failed", "screen_in_use"), item(file)
        thinking = on_the_screen(3)
        assert len(thinking) == 3, thinking
        nothing_stays_behind()

        *_, tapped, done = on_the_screen(5)
        assert (tapped["isError"], tapped["text"].split(". ", 1)[0]) == (False, "done"), tapped
        assert not done["isError"], done
        assert said_by_the_app("friend-8") == [], said_by_the_app("friend-8")
        assert post_file("a.png", "while-in-use") == (202, file | {"state": "failed", "reason": "screen_in_use"})
        status, again = post_file("a.png", "after-the-agent")
        assert (status, again["state"]) == (202, "queued"), (status, again)
        becomes(again, "executed")
        leaves("friend-8")
        assert said_by_the_app("friend-8") == [
            "share: 1 to friend-8",
            f"shared: friend-8 a.png 1048576 image/png {sha256}",
            "share: left friend-8",
        ], said_by_the_app("friend-8")
        nothing_stays_behind()

    with subtest("the gateway is killed during an op, the chat service still sends, and the next request works"):
        def op(name, **args):
            body = shlex.quote(json.dumps({"op": name, "args": args}))
            return f"curl -sSiN -H 'Authorization: Bearer ${agentToken}' -d {body} http://127.0.0.1:7442/v1/ops"

        def answer(name, **args):
            said = json.loads(machine.succeed(op(name, **args)).splitlines()[-1])
            assert said["ok"], said
            return said["result"]

        begun = answer("app.start", package="${testPackage}", screen=answer("screen.read")["name"])
        assert begun["outcome"] == "done", begun
        never = {"text": "invented and never there"}
        waits = op("screen.wait", selector=never, until="present", timeout=20) + " -D /tmp/cut-off-head"
        machine.succeed(f"systemd-run --unit=cut-off --property StandardOutput=file:/tmp/cut-off {waits}")
        machine.wait_until_succeeds("grep -q '^HTTP/1.1 200 ' /tmp/cut-off-head", timeout=30)
        machine.succeed("systemctl kill -s KILL puppetroid-gateway.service")
        machine.wait_until_succeeds("systemctl is-failed cut-off", timeout=10)
        machine.fail("grep -q '\"ok\"' /tmp/cut-off")
        body = json.dumps({"chat_id": "2003", "text": "invented without a gateway", "client_key": "without-a-gateway"})
        status, queued = call(first, "outbox", f"-d '{body}'")
        assert (status, queued["state"]) == (202, "queued"), (status, queued)
        becomes(queued, "executed")
        machine.wait_for_open_port(7442)
        assert answer("screen.read")["nodes"]
        answer("screen.done")

    desk.wait_for_unit("multi-user.target")
    services = {"phone": {"kind": "screen", "url": "http://machine:7442", "token": {"file": "/root/token"}}}
    desk.succeed(
        "printf %s ${deskToken} | install -m 0600 /dev/stdin /root/token",
        f"printf %s {shlex.quote(json.dumps({'services': services}))} | install -D /dev/stdin /root/.config/puppetroid/services.json",
    )
    ids = "${testPackage}:id"
    field, send, shown = (f"--resource-id {ids}/{name}" for name in ("field", "send", "shown"))

    def line(command, code=0):
        status, said = desk.execute(f"puppetroid {command} 2>&1", timeout=120)
        print(said)
        assert status == code, (command, status, said)
        return said

    def named(said):
        found = re.search(r"^Screen ([b-z]{5}),", said, re.MULTILINE)
        assert found, said
        return f"--screen {found[1]}"

    def of_desk():
        return [r for r in map(json.loads, ledger(machine)) if r["kind"] in ("op", "maintenance") and r["peer"] == "client:desk" and r["op"] != "hello"]

    def run_script(name, script):
        desk.succeed(f"printf %s {shlex.quote(script)} > /root/{name}.py")
        desk.succeed(f"systemd-run --unit={name} -p StandardOutput=file:/root/{name}.out -p StandardError=file:/root/{name}.err -E HOME=/root puppetroid run -f /root/{name}.py")

    with subtest("a machine without an account on the host reads and taps with a token"):
        assert desk.succeed("puppetroid services").split("\t")[3] == "ok"
        opened = line(f"open ${testPackage} {named(line('read'))}")
        assert line(f"wait {send} --timeout 20") == "present\n"
        read = line("read")
        number = re.search(r'^button "[^"]+" \[(\d+)\]$', read, re.MULTILINE)
        assert number, read
        typed = line(f"type {field} {named(read)} 'invented at a desk'")
        tapped = line(f"tap {number[1]} {named(typed)}")
        assert '+ text "invented at a desk"' in tapped, tapped
        assert line(f"wait {shown} --text 'invented at a desk'") == "present\n"
        *_, typed, tapped, _ = of_desk()
        assert (typed["op"], tapped["op"], tapped["args"]["element"], tapped["result"]) == ("input.text", "input.tap", int(number[1]), "done"), tapped

    with subtest("a terminal taps on the screen that it printed"):
        pair = f"puppetroid read; puppetroid tap {number[1]}"
        said = desk.succeed(f"script -qec {shlex.quote(pair)} /dev/null")
        read, tapped = of_desk()[-2:]
        assert (read["op"], tapped["op"], tapped["saw"], tapped["result"]) == ("screen.read", "input.tap", read["id"], "done"), (said, tapped)

    with subtest("a tap after somebody else wrote runs nothing"):
        before = line("read")
        line("done")
        name = json.loads(machine.succeed(op("screen.read")).splitlines()[-1])["result"]["name"]
        pressed = json.loads(machine.succeed(op("input.key", key="back", screen=name)).splitlines()[-1])
        assert pressed["result"]["outcome"] == "done", pressed
        machine.succeed(op("screen.done"))
        refused = line(f"tap {number[1]} {named(before)}", code=1)
        assert "something else wrote" in refused, refused
        assert of_desk()[-1]["result"] == "failed: stale", of_desk()[-1]

    with subtest("a script runs in two parts, and another party waits until it ends"):
        pause = "import time\ntime.sleep(4)\n"
        first_part = f"d.app_start('${testPackage}')\nassert d(resourceId='{ids}/send').wait(timeout=20)\nd(resourceId='{ids}/field').set_text('invented in two parts')\nprint('half', flush=True)\n"
        second_part = f"d(resourceId='{ids}/send').click()\nassert d(resourceId='{ids}/shown', text='invented in two parts').wait(timeout=20)\nprint('whole')\n"
        run_script("parts", first_part + pause + second_part)
        desk.wait_until_succeeds("grep -q half /root/parts.out", timeout=90)
        other = json.loads(machine.succeed(op("screen.read")).splitlines()[-1])
        assert other["ok"], other
        desk.wait_until_succeeds("grep -q whole /root/parts.out", timeout=60)
        kept = [json.loads(r) for r in ledger(machine)]
        [script] = [r for r in kept if r.get("op") == "script.open"]
        of_script = [r for r in kept if r.get("ref") == f"run:{script['id']}"]
        assert [r["op"] for r in of_script] == ["screen.read", "app.start", "screen.wait", "input.text", "input.tap", "screen.wait", "screen.done"], of_script
        [read_by_agent] = [r for r in kept if r.get("peer") == "client:agent" and r.get("op") == "screen.read" and r["id"] > script["id"]]
        assert read_by_agent["id"] > of_script[-2]["id"], (read_by_agent, of_script)
        text = json.loads(line(f"audit show {script['id']}"))["content"]["args"]["script"]
        assert text == first_part + pause + second_part, text
        machine.succeed(op("screen.done"))

    with subtest("two scripts of one token run at once, and the audit keeps them apart"):
        start = max(r["id"] for r in of_desk())
        for name, count in (("one", 4), ("two", 6)):
            run_script(name, f"import time\nfor _ in range({count}):\n    d.nodes()\n    time.sleep(1)\nprint('whole')\n")
        for name in ("one", "two"):
            desk.wait_until_succeeds(f"grep -q whole /root/{name}.out", timeout=90)
        made = [r for r in of_desk() if r["id"] > start]
        scripts = [f"run:{r['id']}" for r in made if r["op"] == "script.open"]
        reads = [r["ref"] for r in made if r["op"] == "screen.read"]
        assert sorted(reads.count(ref) for ref in scripts) == [4, 6] and len(reads) == 10, made
        assert max(reads.index(ref) for ref in scripts) < min(len(reads) - 1 - reads[::-1].index(ref) for ref in scripts), reads

    with subtest("the shell of the phone runs for the token"):
        assert "uid=2000(shell)" in line("shell -- id")
        line("shell -- sh -c 'exit 7'", code=7)

    with subtest("a command of a service runs for the token, and the relay logs it without its arguments"):
        line("admin invented chats allow 2002 --send first --read second --read third")
        row = machine.succeed("puppetroid-invented chats list").splitlines()
        assert any(r.startswith("2002\t") for r in row), row
        assert line("admin invented chats list").splitlines() == row, row
        line("admin invented chats allow", code=2)
        assert [(r["args"]["service"], r["result"]) for r in of_desk()[-3:]] == [("invented", "exit 0"), ("invented", "exit 0"), ("invented", "exit 2")], of_desk()[-3:]
        socket = machine.succeed("stat -c '%U %a' /run/puppetroid-commands/invented.sock").strip()
        assert socket == "puppetroid 600", socket
        logged = "journalctl -t puppetroid-invented-command -o cat"
        machine.wait_until_succeeds(f"test $({logged} | wc -l) -ge 3")
        uid = int(machine.succeed("id -u puppetroid"))
        logs = [json.loads(r) for r in machine.succeed(logged).splitlines()]
        assert logs == [
            {"uid": uid, "command": "chats allow", "status": 0},
            {"uid": uid, "command": "chats list", "status": 0},
            {"uid": uid, "command": None, "status": 2},
        ], logs
        assert "2002" not in machine.succeed("journalctl -u 'puppetroid-invented-command*' -o cat")

    with subtest("a token with configure observes, plans and applies"):
        permission = "android.permission.POST_NOTIFICATIONS"
        line("done")
        observed = json.loads(desk.succeed("puppetroid observe --package ${testPackage}"))
        assert observed["permissions"]["${testPackage}"][permission] == "grant", observed
        machine.succeed(f"{adb} shell pm revoke ${testPackage} {permission}")
        assert f"grant permissions.${testPackage}.{permission}" in line("plan", code=2)
        line("apply")
        line("plan")
        assert [(r["op"], r["result"]) for r in of_desk()[-4:]] == [("device.observe", "ok"), ("device.plan", "ok"), ("device.reconcile", "ok"), ("device.plan", "ok")], of_desk()[-4:]

    with subtest("the network is cut in the middle of a script, and the phone is free when the hold is over"):
        run_script("cut", f"d.app_start('${testPackage}')\nassert d(resourceId='{ids}/send').wait(timeout=20)\nprint('half', flush=True)\nwhile True: d(resourceId='{ids}/field').set_text('invented before a cut')\n")
        desk.wait_until_succeeds("grep -q half /root/cut.out", timeout=90)
        desk.sleep(3)
        desk.block()
        machine.sleep(3)
        last = of_desk()[-1]
        assert (last["op"], last["result"]) == ("input.text", "done"), last
        said = json.loads(machine.succeed(op("screen.read"), timeout=60).splitlines()[-1])
        assert said["ok"], said
        kept = [json.loads(r) for r in ledger(machine)]
        ended = [r for r in kept if r["kind"] == "hold" and r["peer"] == "client:desk"][-1]
        assert (ended["event"], ended["why"]) == ("ended", "idle"), ended
        assert of_desk()[-1] == last, (last, of_desk()[-1])
        name = said["result"]["name"]
        machine.succeed(op("input.key", key="back", screen=name))
        machine.succeed(op("screen.done"))
        desk.unblock()
        desk.wait_until_succeeds("systemctl is-failed cut", timeout=150)
        why = desk.succeed("cat /root/cut.err")
        assert any(known in why for known in ("stale", "Nobody knows", "cannot reach")), why

    with subtest("a file whose service was killed after the share is unknown and never goes again"):
        converse(10, "opens-after-10")
        status, queued = post_file("b.png")
        assert (status, queued["state"]) == (202, "queued"), (status, queued)
        machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp:I | grep -q 'share: 1 to opens-after-10'", timeout=60)
        becomes(queued, "sending")
        machine.succeed("systemctl kill -s KILL puppetroid-invented.service")
        becomes(queued, "unknown")
        nothing_stays_behind()
        machine.wait_until_succeeds("curl -sf http://127.0.0.1:7441/healthz", timeout=60)
        assert post_file("b.png") == (202, queued | {"state": "unknown"})
        machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp:I | grep -q 'shared: opens-after-10'", timeout=30)
        machine.sleep(3)
        assert said_by_the_app("opens-after-10") == [
            "share: 1 to opens-after-10",
            "shared: opens-after-10 FileNotFoundException",
        ], said_by_the_app("opens-after-10")

    with subtest("a file that somebody cut by taking the phone is unknown and never goes again, and a text goes on"):
        for message, (behaviour, last) in enumerate((("opens-after-20", "FileNotFoundException"), ("reads-for-20", "IOException")), 11):
            converse(message, behaviour)
            status, queued = post_file("a.png", behaviour)
            assert (status, queued["state"]) == (202, "queued"), (status, queued)
            machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp:I | grep -q 'share: 1 to {behaviour}'", timeout=60)
            machine.sleep(3)
            taken = json.loads(machine.succeed("runuser -u puppetroid-gateway -- client-socket /etc/puppetroid-test/person '[[\"device.take\", {}]]'"))
            print(f"take during a share: {json.dumps(taken)}")
            assert taken["result"]["stopped"], taken
            becomes(queued, "unknown")
            body = json.dumps({"chat_id": "2003", "text": f"invented beside {behaviour}", "client_key": f"text-{behaviour}"})
            status, text = call(first, "outbox", f"-d '{body}'")
            assert (status, text["state"]) == (202, "queued"), (status, text)
            becomes(text, "executed")
            machine.succeed("systemctl restart puppetroid.service puppetroid-invented.service")
            machine.wait_until_succeeds("curl -sf http://127.0.0.1:7441/healthz", timeout=60)
            machine.wait_until_succeeds(f"{adb} logcat -d -s PuppetroidTestApp:I | grep -q 'shared: {behaviour} {last}'", timeout=60)
            machine.sleep(5)
            assert post_file("a.png", behaviour) == (202, queued | {"state": "unknown"})
            shares = [line for line in said_by_the_app(behaviour) if line.startswith("share: 1 to")]
            assert len(shares) == 1, said_by_the_app(behaviour)
            nothing_stays_behind()
        machine.succeed("puppetroid-invented chats deny 2003")

    with subtest("a client reads a photo by the ID that its message lists"):
        socket = "/run/puppetroid/owner.sock"
        api = "curl -sf -H 'Authorization: Bearer ${tokens.first}' http://127.0.0.1:7441/v1"
        machine.succeed(f"mv {socket} {socket}.real")
        machine.succeed(f"systemd-run --unit photo-owner ${python} ${sources}/photo_owner.py {socket} /tmp/photo")
        machine.wait_for_file(socket)
        machine.succeed("systemctl restart puppetroid-invented.service")
        photo, text = json.loads(machine.wait_until_succeeds(f"{api}/messages | grep 3002", timeout=60))["messages"]
        size = int(machine.succeed("stat -c %s /tmp/photo"))
        (file,) = photo["files"]
        assert file == {"state": "ready", "id": file["id"], "name": None, "mime": "image/jpeg", "size": size}, file
        assert text["files"] == [], text
        assert file["id"] != photo["seq"], photo
        machine.succeed(f"{api}/files/{file['id']} | cmp - /tmp/photo")
        machine.fail(f"{api}/files/{photo['seq']}")
        machine.fail(f"curl -sf http://127.0.0.1:7441/v1/files/{file['id']}")

    def answer(token, key):
        body = json.dumps({"chat_id": "2002", "text": "invented answer", "client_key": key})
        return call(token, "outbox", f"-d '{body}'")

    tokens = json.loads('${builtins.toJSON tokens}')
    refused = (403, {"error": "chat_not_allowed"})

    with subtest("three clients stream one chat, and only the one that answers sends"):
        for name, token in tokens.items():
            machine.succeed(
                f"systemd-run --unit stream-{name} --property StandardOutput=file:/tmp/stream-{name}"
                f" curl -sN -H 'Authorization: Bearer {token}' 'http://127.0.0.1:7441/v1/events?after=0'"
            )
        status, queued = answer(tokens["first"], "key-1")
        assert (status, queued["state"]) == (202, "queued"), (status, queued)
        assert answer(tokens["second"], "key-1") == refused
        assert answer(tokens["third"], "key-1") == refused
        for name, token in tokens.items():
            machine.wait_until_succeeds(f"grep -c '\"message_id\"' /tmp/stream-{name} | grep -qx 2", timeout=30)
            _, listed = call(token, "chats")
            assert [(c["chat_id"], c["can_reply"]) for c in listed["chats"]] == [("2002", name == "first")], (name, listed)
        machine.wait_until_succeeds("grep -q '^event: item' /tmp/stream-first", timeout=30)
        machine.fail("grep -q '^event: item' /tmp/stream-second /tmp/stream-third")

    with subtest("another client answers, and a client that the host lets only read does not"):
        machine.fail("puppetroid-invented chats allow 2002 --send third")
        machine.succeed("puppetroid-invented chats allow 2002 --send second")
        row = machine.succeed("puppetroid-invented chats list").rstrip("\n").split("\t")
        assert row[4:6] == ["second", "first,third"], row
        assert answer(tokens["first"], "key-2") == refused
        assert answer(tokens["second"], "key-2")[0] == 202
        machine.succeed("puppetroid-invented chats deny 2002 --client first")
        assert call(tokens["first"], "messages")[1]["messages"] == []
        assert len(call(tokens["third"], "messages")[1]["messages"]) == 2
  '';
}
