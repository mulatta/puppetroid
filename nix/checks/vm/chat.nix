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

      environment.systemPackages = [
        mcpClient
        pkgs.android-tools
        pkgs.curl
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
        gateway.enable = true;
        clients.agent = {
          device = "phone1";
          apps = [ testPackage ];
          tokenHash = "sha256:${builtins.hashString "sha256" agentToken}";
        };
      };

      systemd.services.puppetroid-gateway.wantedBy = lib.mkForce [ ];
      systemd.services.puppetroid-invented.wantedBy = lib.mkForce [ ];
    };

  testScript = ''
    import json
    import shlex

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
        machine.succeed("puppetroid-invented chats deny 2003")

    with subtest("a client reads a photo by the ID that its message lists"):
        socket = "/run/puppetroid/owner.sock"
        api = "curl -sf -H 'Authorization: Bearer ${tokens.first}' http://127.0.0.1:7441/v1"
        machine.succeed("puppetroid-invented chats allow 2002 --send first --read second --read third")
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
