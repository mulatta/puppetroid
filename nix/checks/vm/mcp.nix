{
  testers,
  callPackage,
  writers,
  module,
  companion-test,
  puppetroid-adapter,
  puppetroid-client,
}:
let
  testPackage = "puppetroid.testapp";
  token = "a-bearer-token-made-for-this-test";
  limitedToken = "another-bearer-token-made-for-this-test";
  canary = "a-canary-token-of-a-client-of-this-test";

  emulator = callPackage ./emulator.nix { };
  desk = callPackage ./desk.nix { inherit puppetroid-client; };
  together = callPackage ./together.nix { };

  leaseAdapter = writers.writePython3Bin "lease-adapter" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./helpers/lease-adapter.py
  );

  clientSocket = writers.writePython3Bin "client-socket" { } (
    builtins.readFile ./helpers/client-socket.py
  );

  asks = writers.writePython3Bin "asks" { } ''
    import json
    import socket
    import sys

    asked = {
        "id": 1,
        "protocol": 2,
        "op": "device.shell",
        "args": {"argv": ["id"]},
    }
    with socket.socket(socket.AF_UNIX) as owner:
        owner.settimeout(30)
        try:
            owner.connect(sys.argv[1])
            owner.sendall(json.dumps(asked).encode() + b"\n")
            print(owner.makefile().readline().strip() or "closed")
        except PermissionError:
            print("denied")
        except ConnectionError:
            print("closed")
  '';

  mcpClient = writers.writePython3Bin "mcp-client" {
    libraries = ps: [
      ps.mcp
      ps.pillow
    ];
    doCheck = false;
  } (builtins.readFile ./helpers/mcp-client.py);

  machine =
    { lib, pkgs, ... }:
    {
      imports = [
        emulator.phone
        emulator.owner
        module
        desk.node
      ];

      # The phones of one check would share an address on a network between machines.
      virtualisation.vlans = [ ];

      puppetroid = {
        interval = 3600;
        devices.phone = {
          serialFile = "/etc/puppetroid-test/serial-phone";
          apps.${testPackage}.apk = companion-test;
        };
        gateway.enable = true;
        clients.agent = {
          device = "phone";
          apps = "all";
          capture = [ testPackage ];
          tokenHash = "sha256:${builtins.hashString "sha256" token}";
        };
        clients.limited = {
          device = "phone";
          apps = [ testPackage ];
          tokenHash = "sha256:${builtins.hashString "sha256" limitedToken}";
        };
        clients.reader = {
          device = "phone";
          apps = [ testPackage ];
          tokenHash = "sha256:${builtins.hashString "sha256" canary}";
        };
        adapters.test = {
          device = "phone";
          user = "test-adapter";
          requires.screen = true;
        };
      };

      users.users.test-adapter = {
        isSystemUser = true;
        group = "test-adapter";
      };
      users.groups.test-adapter = { };

      systemd.services.puppetroid-gateway.wantedBy = lib.mkForce [ ];

      environment.etc."puppetroid-test/token".text = canary;
      environment.etc."puppetroid-test/nobody".text = "a-token-of-nobody";

      environment.systemPackages = [
        pkgs.android-tools
        pkgs.curl
        asks
        clientSocket
        leaseAdapter
        mcpClient
      ];
    };

  imports = ''
    import datetime as dt
    import re
    import shlex
    import statistics

    ${builtins.readFile ./helpers/audit-check.py}
  '';

  common = ''
    url = "http://127.0.0.1:7442/mcp"
    ids = "${testPackage}:id"
    korean = "안녕하세요, 에이전트"
    cut_in = "끼어든 글"
    private = [korean, cut_in, "open-link-of-the-test"]
    field = {"resourceId": f"{ids}/field"}
    send = {"resourceId": f"{ids}/send"}
    shown = {"resourceId": f"{ids}/shown"}

    adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
    answered = []
    ops = {"nodes": "screen.read", "app_start": "app.start", "wait": "screen.wait", "wait_idle": "screen.wait", "set_text": "input.text", "click": "input.tap", "scroll": "screen.scroll", "swipe": "input.swipe", "info": "screen.info", "done": "screen.done", "capture": "screen.capture", "click_at": "input.tap"}

    def said(answer):
        return answer["text"].split(". ", 1)[0]

    def unnamed(answer):
        return re.sub(r"\b([Ss])creen [b-z]{5}\b", r"\1creen NAME", answer["text"])

    def show(lines):
        for line in lines:
            print(json.dumps(line, ensure_ascii=False))
        return lines

    def agent(*steps, mode="auto"):
        output = machine.succeed(f"mcp-client {url} ${token} {shlex.quote(json.dumps(steps))} {mode}")
        lines = show([json.loads(line) for line in output.splitlines()])
        answered.extend(lines)
        return lines

    def start_agent(name, *steps):
        machine.succeed(f"systemd-run --unit={name} -p StandardOutput=file:/run/{name}.jsonl mcp-client {url} ${token} {shlex.quote(json.dumps(steps))}")

    def answers(name, count):
        machine.wait_until_succeeds(f"[ $(wc -l < /run/{name}.jsonl) -ge {count} ]", timeout=300)
        lines = [json.loads(line) for line in machine.succeed(f"cat /run/{name}.jsonl").splitlines()]
        assert len(lines) == count, lines
        return lines

    def post(op, **args):
        body = shlex.quote(json.dumps({"op": op, "args": args}))
        lines = machine.succeed(f"curl -sSf -H 'Authorization: Bearer ${token}' -d {body} http://127.0.0.1:7442/v1/ops")
        return json.loads(lines.splitlines()[-1])

    def adapter(user, name, *steps):
        output = machine.succeed(f"runuser -u {user} -- lease-adapter {name} {shlex.quote(json.dumps(steps))}")
        batch = show([json.loads(line) for line in output.splitlines()])
        assert not [answer for answer in batch if answer["op"] == "unexpected"], batch
        return batch

    def records():
        return [json.loads(line) for line in ledger(machine)]

    def calls(peer):
        return [r for r in records() if r["kind"] in ("op", "maintenance") and r["peer"] == peer and r["op"] != "hello"]

    machine.wait_for_unit("multi-user.target")
    ${emulator.boot}
    machine.succeed("systemctl start puppetroid.service")
    adapter("test-adapter", "test", ["device.wait_ready", {}])
    machine.succeed("systemctl start puppetroid-gateway.service")
    machine.wait_for_open_port(7442)

  '';

  parts.agent = ''
    with subtest("an MCP client lists the tools and reaches no shell"):
        connected, listed, shell = agent(["list", {}], ["device.shell", {"argv": ["id"]}])
        assert connected["version"] == "2026-07-28", connected
        assert set(listed["tools"]) == {"nodes", "click", "long_click", "set_text", "wait", "wait_idle", "press", "app_start", "scroll", "swipe", "info", "done", "capture", "click_at"}, listed
        handshake, listed_again = agent(["list", {}], mode="legacy")
        assert handshake["version"] == "2025-11-25", handshake
        assert listed_again["tools"] == listed["tools"], listed_again
        assert [name for name, properties in listed["tools"].items() if {"x", "y"} & set(properties)] == ["click_at"], listed
        assert "device.shell" in shell["error"], shell
        refused = post("device.shell", argv=["id"])
        assert refused == {"id": None, "ok": False, "error": "client 'agent' has no right to device.shell"}, refused
        refusals = [(r["kind"], r["op"], r["result"]) for r in calls("client:agent")]
        assert refusals == [("maintenance", "device.shell", f"error: {refused['error']}")], refusals

    with subtest("whoever takes over the gateway reaches no service socket, no adb and no audit, and runs nothing without a token"):
        gateway = "runuser -u puppetroid-gateway -- env"
        assert machine.succeed("systemctl show -P User puppetroid-gateway").strip() == "puppetroid-gateway"
        assert "uid=" in machine.succeed(f"{adb} shell id")
        denied = machine.fail(f"{gateway} {adb} shell id 2>&1")
        assert "Permission denied" in denied and "uid=" not in denied, denied
        for directory in ("/var/lib/puppetroid/audit", "/run/puppetroid/adb"):
            machine.succeed(f"ls {directory}")
            denied = machine.fail(f"{gateway} ls {directory} 2>&1")
            assert "Permission denied" in denied, denied
        before = len(records())
        for headers in ("", "-H 'Authorization: Bearer invented'", "-H 'X-Token: ${token}'"):
            status = machine.succeed(f"curl -s -o /dev/null -w '%{{http_code}}' {headers} -d '{{\"op\": \"screen.read\"}}' http://127.0.0.1:7442/v1/ops")
            assert status == "401", (headers, status)
        asked = machine.succeed(f"{gateway} client-socket /etc/puppetroid-test/nobody {shlex.quote(json.dumps([['screen.read', {}]]))}")
        assert json.loads(asked)["reason"] == "unknown_token", asked
        assert not [r for r in records()[before:] if r["kind"] in ("op", "maintenance")], records()[before:]

    with subtest("a user of the host without a token gets nothing from either socket, and neither does root"):
        before = len(records())
        for user in ("nobody", "root"):
            for path in ("owner", "client"):
                got = machine.succeed(f"runuser -u {user} -- asks /run/puppetroid/{path}.sock").strip()
                assert got in ("denied", "closed") or not json.loads(got)["ok"], (user, path, got)
            refused = machine.fail(f"runuser -u {user} -- puppetroid-owner observe --direct 2>&1")
            assert ("the owner runs" if user == "root" else "puppetroid observe") in refused, refused
        assert not [r for r in records()[before:] if r["kind"] == "adb" and "shell" in r["argv"] and ["id"] in r["argv"]], records()[before:]

    with subtest("an agent reads, starts the test app, types Korean, taps send and waits for the text"):
        before = len(calls("client:agent"))
        _, unread, home, started, opened, typed, read, tapped, waited = agent(
            ["click", send],
            ["nodes", {}],
            ["app_start", {"package_name": "${testPackage}"}],
            ["wait", {**send, "timeout": 20}],
            ["set_text", {**field, "text": korean}],
            ["nodes", {}],
            ["click", send],
            ["wait", {**shown, "text": korean, "timeout": 20}],
        )
        assert unread["isError"] and "nodes" in unread["text"], unread
        answered.remove(unread)
        assert not any(answer["isError"] for answer in (home, started, opened, typed, read, tapped, waited))
        assert [said(a) for a in (started, opened, typed, tapped, waited)] == ["done", "present", "done", "done", "present"], (started, opened, typed, tapped, waited)
        assert unnamed(typed).startswith("done. Screen NAME after it, at rest"), typed["text"]
        assert f'textbox "{korean}" [' in typed["text"], typed["text"]
        assert unnamed(tapped).startswith("done. Screen NAME after it, at rest, as changes since screen NAME ("), tapped["text"]
        assert tapped["text"].endswith(f'\n+ text "{korean}"'), tapped["text"]
        assert f'textbox "{korean}" [' in read["text"], read["text"]
        assert 'button "보내기" [' in read["text"] and 'button "닫힘" [' in read["text"], read["text"]
        assert 'text "첫째 줄"' in read["text"], read["text"]
        made = calls("client:agent")[before:]
        assert [r["op"] for r in made] == ["screen.read", "app.start", "screen.wait", "input.text", "screen.read", "input.tap", "screen.wait"], made
        assert [made[i]["result"] for i in (1, 2, 3, 5, 6)] == ["done", "met", "done", "done", "met"], made
        assert all(r["ref"].startswith("mcp:") for r in made) and len({r["ref"] for r in made}) == len(made), made
        assert made[1]["saw"] == made[0]["id"] and "screen" in made[1]["args"], made
        assert [r["args"].get("then") for r in made] == [None, "read", None, "read", None, "read", None], made

    with subtest("an ambiguous selector taps nothing and lists its candidates by instance in the order the server counts, and a ref keeps its number"):
        before = len(calls("client:agent"))
        _, _, _, _, refused, second, picked_second = agent(
            ["nodes", {}],
            ["app_start", {"package_name": "${testPackage}"}],
            ["wait", {**send, "timeout": 20}],
            ["click", {"text": "고르기"}],
            ["click", {"text": "고르기", "instance": 1, "full": True}],
            ["wait", {"resourceId": f"{ids}/picked", "text": "second", "timeout": 20}],
        )
        head, *rest = unnamed(refused).splitlines()
        candidates = [c for c in rest if c.startswith("instance=")]
        assert refused["isError"] and "ambiguous" in head, refused
        assert len(candidates) == 2 and rest[2] == "Screen NAME after it, at rest:", refused
        assert candidates == [f'instance={n}: button "고르기"' for n in range(2)], refused
        assert (second["isError"], said(second), picked_second["text"]) == (False, "done", "present"), (second, picked_second)
        assert unnamed(second).startswith("done. Screen NAME after it, at rest:\n"), second["text"]
        made = calls("client:agent")[before:]
        assert [(r["op"], r["result"]) for r in made if r["op"] == "input.tap"] == [("input.tap", "failed: ambiguous"), ("input.tap", "done")], made
        picks = [line for line in second["text"].splitlines() if line.startswith('button "고르기" [')]
        private.append(picks[0].split('"')[1])
        _, read, tapped, picked = agent(
            ["nodes", {}],
            ["click", {"ref": int(picks[0].split("[", 1)[1].split("]", 1)[0])}],
            ["wait", {"resourceId": f"{ids}/picked", "text": "first", "timeout": 20}],
        )
        assert len(picks) == 2 and all(line in read["text"] for line in picks), (second, read)
        assert (tapped["isError"], said(tapped), picked["text"]) == (False, "done", "present"), (tapped, picked)
        [tap] = [r for r in calls("client:agent")[before:] if r["op"] == "input.tap"][-1:]
        assert tap["result"] == "done" and "within" in tap["args"]["selector"], tap
        assert "index" not in json.dumps(tap["args"]["selector"]), tap

    with subtest("while the agent thinks, another adapter's lease waits until the agent is done, and what it then writes makes the agent read again"):
        start_agent(
            "thinking",
            ["nodes", {}],
            ["sleep", 6],
            ["click", send],
            ["done", {}],
            ["sleep", 12],
            ["click", send],
            ["nodes", {}],
            ["click", send],
            ["wait", {**shown, "text": cut_in, "timeout": 20}],
        )
        _, read = answers("thinking", 2)
        assert not read["isError"], read
        _, refused, opened, typed, reread, closed = adapter(
            "test-adapter",
            "test",
            ["lease.open", {"wait": 0}],
            ["lease.open", {}, {"timeout": 60}],
            ["input.text", {"selector": {"res_id": f"{ids}/field"}, "text": cut_in, "then": "read"}, {"outcome": "done"}],
            ["screen.read", {"all": True}],
            ["lease.close", {}, {}],
        )
        screen = typed["result"]["screen"]
        assert screen["rested"] and screen["version"] == reread["result"]["version"], (screen, reread)
        assert screen["nodes"] == reread["result"]["nodes"], (screen, reread)
        assert any(node["text"] == cut_in for node in screen["nodes"]), screen
        thought = answers("thinking", 8)
        answered.extend(show(thought))
        _, _, kept, done, stale, again, tapped, waited = thought
        assert not refused["ok"] and "not free within 0 s" in refused["error"], refused
        assert read["time"] < refused["time"] < kept["time"] < opened["time"] < closed["time"] < stale["time"], (read, refused, kept, opened, closed, stale)
        assert [(a["isError"], said(a)) for a in (kept, done)] == [(False, "done"), (False, "Others may use the phone now.")], (kept, done)
        assert stale["isError"] and "changed" in stale["text"] and "nodes" in stale["text"], stale
        assert not again["isError"] and f'textbox "{cut_in}" [' in again["text"], again
        assert (tapped["isError"], said(tapped), waited["text"]) == (False, "done", "present"), (tapped, waited)
        taps = [r for r in calls("client:agent") if r["op"] == "input.tap"]
        assert [r["result"] for r in taps[-3:]] == ["done", "failed: stale", "done"], taps
        holds = [(r["event"], r.get("why")) for r in records() if r["kind"] == "hold" and r["peer"] == "client:agent"]
        assert ("ended", "done") in holds, holds

    with subtest("an agent that gives up on a tap and sends it again taps once"):
        _, _, _, lost, retried, _, tapped = agent(
            ["nodes", {}],
            ["app_start", {"package_name": "${testPackage}"}],
            ["give up", [0.5, ["click", send]]],
            ["click", send],
            ["nodes", {}],
            ["click", send],
        )
        assert lost["text"] == "no answer", lost
        assert retried["isError"] and retried["text"].startswith("Nothing was done: the screen changed"), retried
        assert (tapped["isError"], said(tapped)) == (False, "done"), tapped
        taps = [r for r in calls("client:agent") if r["op"] == "input.tap"]
        assert [r["result"] for r in taps[-3:]] == ["cancelled", "failed: stale", "done"], taps

    with subtest("an agent scrolls the test app to a line below the fold and reads it"):
        page = {"className": "android.widget.ScrollView"}
        line = 'text "줄 60"'
        private.append(line.split('"')[1])
        before = len(calls("client:agent"))
        _, _, _, _, hidden, scrolled, read = agent(
            ["nodes", {}],
            ["app_start", {"package_name": "${testPackage}"}],
            ["wait", {**send, "timeout": 20}],
            ["nodes", {}],
            ["scroll", {"container": page, "text": "줄 60"}],
            ["nodes", {}],
        )
        assert line not in hidden["text"], hidden["text"]
        assert (scrolled["isError"], said(scrolled)) == (False, "in view"), scrolled
        assert line in scrolled["text"] and line in read["text"], (scrolled, read)
        [scroll] = [r for r in calls("client:agent")[before:] if r["op"] == "screen.scroll"]
        assert (scroll["args"]["container"], scroll["result"]) == ({"class": "android.widget.ScrollView"}, "found"), scroll
        assert "screen" in scroll["args"] and "text" in scroll["args"]["target"], scroll

    with subtest("a client with audit reads what the agent saw and typed, and the journal holds none of it"):
        kept = [json.loads(line) for line in ledger(machine)]
        typed = next(r for r in kept if r.get("op") == "input.text" and r["peer"] == "client:agent" and r["result"] == "done" and r["args"].get("text_len") == len(korean))
        assert typed["app"] == "${testPackage}", typed
        content = json.loads(machine.succeed(f"desk audit show {typed['id']}"))["content"]
        assert content["args"]["text"] == korean, content
        assert korean in [node.get("text") for node in content["read"]["nodes"]], content
        assert machine.succeed("stat -c %a:%U /var/lib/puppetroid/audit/content-*").split() == ["600:puppetroid"] * len(machine.succeed("ls /var/lib/puppetroid/audit/content-*").split())

    ${audited}
  '';

  parts.screens = ''
    with subtest("an agent scrolls a sideways list and a pager to a node out of view only across"):
        strip = {"resourceId": f"{ids}/strip"}
        pager = {"resourceId": f"{ids}/pager"}
        before = len(calls("client:agent"))
        _, _, opened, down, cell, page = agent(
            ["nodes", {}],
            ["app_start", {"package_name": "${testPackage}", "url": "puppetroid-side://cards"}],
            ["scroll", {"container": strip, "text": "칸 30"}],
            ["scroll", {"container": strip, "text": "칸 30", "direction": "horizontal"}],
            ["scroll", {"container": pager, "text": "쪽 3", "direction": "horizontal"}],
        )
        shown_first = [line in opened["text"] for line in ('text "칸 1"', 'text "칸 30"', 'text "쪽 1"', 'text "쪽 3"')]
        assert shown_first == [True, False, True, False], opened["text"]
        assert [(a["isError"], said(a)) for a in (down, cell, page)] == [(False, "not in view"), (False, "in view"), (False, "in view")], (down, cell, page)
        assert 'text "칸 30"' in cell["text"] and 'text "쪽 3"' in page["text"], (cell, page)
        private += re.findall(r'"(\S+ 30)"', cell["text"])
        scrolls = [r for r in calls("client:agent")[before:] if r["op"] == "screen.scroll"]
        assert [(r["args"]["direction"], r["result"]) for r in scrolls] == [("vertical", "not found"), ("horizontal", "found"), ("horizontal", "found")], scrolls

    with subtest("an agent swipes a pager to its next page and back, and a row of cells once, by their nodes"):
        strip = {"resourceId": f"{ids}/strip"}
        pager = {"resourceId": f"{ids}/pager"}

        def cells(answer):
            return [int(line.split("칸 ")[1].rstrip('"')) for line in answer["text"].splitlines() if line.startswith('text "칸 ')]

        before = len(calls("client:agent"))
        _, _, opened, left, turned, right, back, moved, read = agent(
            ["nodes", {}],
            ["app_start", {"package_name": "${testPackage}", "url": "puppetroid-side://pages"}],
            ["swipe", {**pager, "direction": "left"}],
            ["nodes", {}],
            ["swipe", {**pager, "direction": "right"}],
            ["nodes", {}],
            ["swipe", {**strip, "direction": "left"}],
            ["nodes", {}],
        )
        assert 'text "쪽 1"' in opened["text"] and 'text "쪽 2"' not in opened["text"], opened["text"]
        assert [(a["isError"], said(a)) for a in (left, right, moved)] == [(False, "done")] * 3, (left, right, moved)
        assert 'text "쪽 2"' in left["text"] and 'text "쪽 1"' in right["text"], (left, right)
        assert 'text "쪽 2"' in turned["text"] and 'text "쪽 1"' not in turned["text"], turned["text"]
        assert 'text "쪽 1"' in back["text"] and 'text "쪽 2"' not in back["text"], back["text"]
        assert max(cells(read)) > max(cells(back)), (back["text"], read["text"])
        swipes = [r for r in calls("client:agent")[before:] if r["op"] == "input.swipe"]
        assert [(r["args"]["direction"], r["result"]) for r in swipes] == [("left", "done"), ("right", "done"), ("left", "done")], swipes
        assert all("screen" in r["args"] and "from" not in r["args"] for r in swipes), swipes

    with subtest("an agent names the window and the app in front"):
        before = len(calls("client:agent"))
        _, _, _, info = agent(
            ["nodes", {}],
            ["app_start", {"package_name": "${testPackage}"}],
            ["info", {}],
        )
        assert not info["isError"] and info["text"].endswith(", rotation 0, ${testPackage} in front"), info
        made = calls("client:agent")[before:]
        assert [(r["op"], r["result"]) for r in made] == [("screen.read", "ok"), ("app.start", "done"), ("screen.info", "ok")], made

    with subtest("while a dialog is up, a read shows the dialog alone, and its close shows the screen behind"):
        notice = 'text "새 소식이 있습니다"'
        _, _, started, read, closed = agent(
            ["nodes", {}],
            ["app_start", {"package_name": "${testPackage}", "url": "puppetroid-test://notice"}],
            ["nodes", {}],
            ["click", {"text": "닫기"}],
        )
        def unnumbered(answer):
            return [line.split(" [", 1)[0] for line in unnamed(answer).splitlines()]

        dialog = [notice, 'button "닫기"']
        assert (started["isError"], unnumbered(started)) == (False, ["done. Screen NAME after it, at rest:", *dialog]), started
        assert (read["isError"], unnumbered(read)) == (False, ["Screen NAME:", *dialog]), read
        assert not closed["isError"] and 'button "보내기" [' in closed["text"] and notice not in closed["text"], closed

    with subtest("an agent opens a link alone and in the test app, and a link nothing opens or of a local scheme opens nothing"):
        before = len(calls("client:agent"))
        alone = "puppetroid-test://open-link-of-the-test/a?b=1&c=it's$(id);`x`|y"
        aimed = "puppetroid-test://open-link-of-the-test/aimed"
        _, _, opened, shown_alone, aimed_opened, shown_aimed, local, _, nothing = agent(
            ["nodes", {}],
            ["app_start", {"url": alone}],
            ["wait", {**shown, "text": alone, "timeout": 20}],
            ["app_start", {"url": aimed, "package_name": "${testPackage}"}],
            ["wait", {**shown, "text": aimed, "timeout": 20}],
            ["app_start", {"url": "file:///sdcard/open-link-of-the-test"}],
            ["nodes", {}],
            ["app_start", {"url": "puppetroid-nothing://open-link-of-the-test"}],
        )
        assert [said(a) for a in (opened, shown_alone, aimed_opened, shown_aimed)] == ["done", "present", "done", "present"], (opened, shown_alone, aimed_opened, shown_aimed)
        assert local["isError"] and "scheme file" in local["text"], local
        assert nothing["isError"] and "no_handler" in nothing["text"], nothing
        made = calls("client:agent")[before:]
        assert [r["op"] for r in made] == ["screen.read", "app.start", "screen.wait", "app.start", "screen.wait", "app.start", "screen.read", "app.start"], made
        assert [made[i]["result"] for i in (1, 3, 7)] == ["done", "done", "failed: no_handler"], made
        assert made[5]["result"].startswith("error: url of the scheme file"), made[5]
        assert all(made[i]["args"]["url"].startswith("h:") for i in (1, 3, 5, 7)), made
        assert made[3]["args"]["package"] == "${testPackage}", made[3]

    with subtest("the reads of a hold share one start of the server, and an accessibility service is bound again when the hold is over"):
        def watched():
            log = machine.succeed(f"{adb} shell logcat -d -s PuppetroidTestApp")
            return [line.split("watch: ")[1].strip() for line in log.splitlines() if "watch: " in line]

        def since(last, kind):
            return [r for r in records() if r["id"] > last and r["kind"] == kind]

        def server_starts(last):
            return [r for r in since(last, "adb") if r["status"] == "started" and "puppetroid.uiautomator.Main" in str(r["argv"])]

        def wait_watched(seen):
            with machine.nested(f"waiting until the service was {seen}"):
                retry(lambda _: watched() == seen, timeout=dt.timedelta(seconds=60))

        agent(["done", {}])
        machine.succeed(f"{adb} shell settings put secure enabled_accessibility_services ${testPackage}/.Watch")
        machine.succeed(f"{adb} shell settings put secure accessibility_enabled 1")
        wait_watched(["bound"])
        last = records()[-1]["id"]
        _, *reads = agent(*[["nodes", {}]] * 10)
        assert not [read for read in reads if read["isError"]], reads
        assert len(server_starts(last)) == 1 and not since(last, "server"), since(last, "adb")
        assert watched() == ["bound", "unbound"], watched()
        agent(["done", {}])
        wait_watched(["bound", "unbound", "bound"])
        assert [(r["event"], r["why"]) for r in since(last, "server")] == [("stopped", "idle")], since(last, "server")
        machine.succeed(f"{adb} shell settings delete secure enabled_accessibility_services")

    with subtest("reads of an adapter without MCP share one start too"):
        last = records()[-1]["id"]
        hello, *reads = adapter("test-adapter", "test", *[["screen.read", {}]] * 21)
        assert all(read["ok"] for read in reads), reads
        assert len(server_starts(last)) == 1, since(last, "adb")
        times = [read["time"] for read in reads]
        took = sorted(after - before for before, after in zip(times, times[1:]))
        print(f"20 reads outside a lease: median {statistics.median(took):.3f} s, from {took[0]:.3f} to {took[-1]:.3f} s, and the first, which starts the server, {times[0] - hello['time']:.3f} s")

    ${audited}
  '';

  parts.apps = ''
    with subtest("a write shows the screen that draws once it comes to rest, and one still drawing after five seconds"):
        draw = "puppetroid-draw://lines?every=300&count="
        before = len(calls("client:agent"))
        _, _, started, tapped, rested, again, busy = agent(
            ["nodes", {}],
            ["app_start", {"package_name": "${testPackage}", "url": f"{draw}7"}],
            ["click", {"text": "칸 1"}],
            ["wait_idle", {"timeout": 10}],
            ["click", {"text": "칸 1"}],
            ["app_start", {"package_name": "${testPackage}", "url": f"{draw}30"}],
        )
        assert unnamed(started).startswith("done. Screen NAME after it, at rest"), started["text"]
        assert all(f'text "칸 {n}"' in started["text"] for n in range(1, 8)), started["text"]
        assert [(a["isError"], said(a)) for a in (tapped, rested, again)] == [(False, "done"), (False, "at rest"), (False, "done")], (tapped, rested, again)
        assert unnamed(again) == "done. Screen NAME after it, at rest, shows the same lines as screen NAME.", again["text"]
        assert unnamed(busy).startswith("done. Screen NAME after it, still changing"), busy["text"]
        assert 4 <= busy["took"] < 8, busy
        made = calls("client:agent")[before:]
        assert [r["op"] for r in made] == ["screen.read", "app.start", "input.tap", "screen.wait", "input.tap", "app.start"], made
        assert [r["args"].get("then") for r in made] == [None, "read", "read", None, "read", "read"], made
        print(f"then read: app.start answered {started['took']:.2f} s for 7 lines drawn over 2.1 s, and {busy['took']:.2f} s for a screen still drawing")

    with subtest("a list row named only by the texts inside it has a ref, and a tap by that ref reaches that row"):
        before = len(calls("client:agent"))
        _, _, opened = agent(
            ["nodes", {}],
            ["app_start", {"package_name": "${testPackage}", "url": "puppetroid-rows://list"}],
        )
        rows = {}
        for line in opened["text"].splitlines():
            if line.startswith('button "') and line.endswith("]"):
                label, ref = line.rsplit(" [", 1)
                rows[label] = int(ref[:-1])
        assert list(rows) == ['button "1개 우유"', 'button "1개 두부"', 'button "2개 달걀"'], opened["text"]
        _, _, tofu, tofu_picked, egg, egg_picked = agent(
            ["nodes", {}],
            ["click", {"ref": rows['button "1개 두부"']}],
            ["wait", {"text": "고른 줄: 두부", "timeout": 20}],
            ["click", {"ref": rows['button "2개 달걀"']}],
            ["wait", {"text": "고른 줄: 달걀", "timeout": 20}],
        )
        assert [(a["isError"], said(a)) for a in (tofu, egg)] == [(False, "done")] * 2, (tofu, egg)
        assert (tofu_picked["text"], egg_picked["text"]) == ("present", "present"), (tofu_picked, egg_picked)
        taps = [r for r in calls("client:agent")[before:] if r["op"] == "input.tap"]
        assert [(t["result"], t["args"]["selector"]["class"]) for t in taps] == [("done", "android.widget.TextView")] * 2, taps

    with subtest("an agent taps a pin that no node names by a picture of a map that moves"):
        def touches():
            log = machine.succeed(f"{adb} shell logcat -d -s PuppetroidTestApp")
            return [line.split("city: a touch on ")[1].strip() for line in log.splitlines() if "city: a touch on " in line]

        def named(answer):
            return answer["text"].split("Screen ", 1)[1][:5]

        _, _, opened, read, shown = agent(
            ["nodes", {}],
            ["app_start", {"package_name": "${testPackage}", "url": "puppetroid-city://map"}],
            ["nodes", {}],
            ["capture", {}],
        )
        assert not opened["isError"] and "button" not in read["text"] and "image" not in read["text"], (opened, read)
        picture = shown["picture"]
        width, height = picture["size"]
        assert not shown["isError"] and picture["kind"] == "image/jpeg" and f"a picture of {width}x{height} pixels" in shown["text"], shown
        assert (width, height < 640) == (320, True), shown
        x, y = picture["red"]
        _, tapped = agent(["click_at", {"screen": named(shown), "x": x, "y": y}])
        assert (tapped["isError"], said(tapped)) == (False, "done"), tapped
        assert touches() == ["the pin"], touches()
        _, again = agent(["click_at", {"screen": named(shown), "x": x, "y": y}])
        assert again["isError"] and "Nothing was tapped" in again["text"], again
        assert touches() == ["the pin"], touches()
        print(f"a capture took {shown['took']:.2f} s, and the tap with the screen after it {tapped['took']:.2f} s")

        taken = [r for r in calls("client:agent") if "capture" in r][-1]
        touched = [r for r in calls("client:agent") if r["op"] == "input.tap" and r["result"] == "done"][-1]
        assert touched["saw"] == taken["id"] and "at" not in touched["args"], (touched, taken)
        kept = json.loads(machine.succeed(f"desk audit show {taken['id']}"))["content"]["picture"]
        file = machine.succeed("ls /var/lib/puppetroid/audit/pictures-*/*.jpg").split()
        assert [path.rsplit("/", 1)[1] for path in file] == [f"{kept['sha256']}.jpg"], (file, kept)
        machine.succeed(f"echo {kept['sha256']} {file[0]} | sha256sum -c")
        drawn = machine.succeed(f"desk audit show {touched['id']} --picture")
        assert f'viewBox="0 0 {width} {height}"' in drawn and f'cx="{x}" cy="{y}"' in drawn, drawn[-300:]

    with subtest("an agent with a list of apps uses the one on it, and gets nothing of another that comes to the front"):
        settings = "com.android.settings"
        hidden = "an app is in front that you may not use, so nothing of it is shown."
        spoken = "목록에 있는 앱"

        def limited(*steps):
            output = machine.succeed(f"mcp-client {url} ${limitedToken} {shlex.quote(json.dumps([*steps, ['done', {}]]))}")
            return show([json.loads(line) for line in output.splitlines()])[1:-1]

        def in_front():
            _, read = adapter("test-adapter", "test", ["screen.read", {"all": True}])
            return read["result"]["package"], [n["text"] for n in read["result"]["nodes"] if n["text"]]

        agent(["done", {}])
        machine.succeed(f"{adb} shell input keyevent KEYCODE_HOME")
        machine.sleep(3)
        launcher, refused, by_link, opened, typed, sent = limited(
            ["nodes", {}],
            ["app_start", {"package_name": settings}],
            ["app_start", {"url": "puppetroid-test://notice"}],
            ["app_start", {"package_name": "${testPackage}"}],
            ["set_text", {**field, "text": spoken}],
            ["click", send],
        )
        assert launcher["isError"] and unnamed(launcher).startswith(f"Screen NAME: {hidden}"), launcher
        for answer in (refused, by_link):
            assert answer["isError"] and "may use only ${testPackage}" in answer["text"], answer
        assert [(a["isError"], said(a)) for a in (opened, typed, sent)] == [(False, "done")] * 3, (opened, typed, sent)
        assert 'button "보내기" [' in opened["text"] and f'\n+ text "{spoken}"' in sent["text"], (opened, sent)

        machine.succeed(f"{adb} shell am start -W -a android.settings.SETTINGS")
        machine.sleep(3)
        front, texts = in_front()
        assert front == settings and len(texts) > 5, (front, texts)
        seen_there = {"text": texts[-1]}
        whole = {"className": "android.widget.FrameLayout", "instance": 0}
        before = len(calls("client:limited"))
        behind = limited(
            ["nodes", {}],
            ["nodes", {"within": whole}],
            ["wait", {**seen_there, "timeout": 1}],
            ["wait", {**seen_there, "exists": False, "timeout": 1}],
            ["wait_idle", {"timeout": 2}],
            ["info", {}],
            ["click", seen_there],
            ["long_click", seen_there],
            ["set_text", {"className": "android.widget.EditText", "text": spoken}],
            ["scroll", {"container": whole, "text": texts[-1]}],
            ["swipe", {**whole, "direction": "up"}],
            ["press", {"key": "back"}],
            ["press", {"key": "enter"}],
        )
        assert all(a["isError"] and hidden in a["text"] for a in behind), behind
        assert in_front() == (settings, texts), (texts, in_front())
        made = calls("client:limited")[before:-1]
        assert [r["result"] for r in made] == ["failed: outside_grant"] * len(behind), made
        assert [r.get("app") for r in made] == [settings] * len(behind), made
        assert settings not in json.dumps(behind, ensure_ascii=False), behind
        told = json.dumps([behind, made], ensure_ascii=False)
        assert not [text for text in texts if len(text) > 3 and text in told], (texts, told)

        _, away, back = limited(
            ["nodes", {}],
            ["press", {"key": "home"}],
            ["app_start", {"package_name": "${testPackage}"}],
        )
        assert not away["isError"] and unnamed(away).startswith(f"done. Screen NAME after it: {hidden}"), away
        assert not back["isError"] and 'button "보내기" [' in back["text"], back
        print(f"settings: {len(texts)} texts on the screen, none told")

    with subtest("a client with one app reads it with its token, and gets nothing of another app in front"):
        token = "/etc/puppetroid-test/token"

        def client(*steps):
            output = machine.succeed(f"runuser -u puppetroid-gateway -- client-socket {token} {shlex.quote(json.dumps(steps))}")
            return show([json.loads(line) for line in output.splitlines()])

        asked = f"client-socket {token} {shlex.quote(json.dumps([['screen.read', {}]]))}"
        machine.fail(f"runuser -u test-adapter -- {asked}")
        status, said_to_root = machine.execute(asked)
        assert status != 0 or json.loads(said_to_root)["error"] == "closed", said_to_root
        [first] = client(["screen.read", {}])
        name = first["result"]["name"]
        opened, read, touched, shell, _ = client(
            ["app.start", {"package": "${testPackage}", "screen": name, "then": "read"}],
            ["screen.read", {}],
            ["input.tap", {"x": 1, "y": 1, "screen": name}],
            ["device.shell", {"argv": ["id"]}],
            ["screen.done", {}],
        )
        assert opened["result"]["outcome"] == "done", opened
        assert read["result"]["package"] == "${testPackage}" and f"{ids}/send" in [n["res_id"] for n in read["result"]["nodes"]], read
        assert "may use only ${testPackage}" in touched["error"], touched
        assert shell["error"] == "client 'reader' has no right to device.shell", shell
        machine.succeed(f"{adb} shell am start -W -a android.settings.SETTINGS")
        machine.sleep(3)
        front, texts = in_front()
        assert front == settings and len(texts) > 5, (front, texts)
        hidden, tapped, _ = client(
            ["screen.read", {}],
            ["input.tap", {"selector": {"text": texts[-1]}, "screen": read["result"]["name"]}],
            ["screen.done", {}],
        )
        assert [a["result"]["reason"] for a in (hidden, tapped)] == ["outside_grant"] * 2, (hidden, tapped)
        assert settings not in json.dumps([hidden, tapped]) and not [t for t in texts if t in json.dumps([hidden, tapped], ensure_ascii=False)], (hidden, tapped)
        assert in_front() == (settings, texts), (texts, in_front())

    with subtest("one connection of a client reads, another taps, and the audit links the tap to that read"):
        [hidden] = client(["screen.read", {}])
        opened, read, later = client(
            ["app.start", {"package": "${testPackage}", "screen": hidden["result"]["name"], "then": "read"}],
            ["screen.read", {"all": True}],
            ["screen.read", {"all": True}],
        )
        assert opened["result"]["outcome"] == "done", opened
        shown = read["result"]
        [button] = [n["element"] for n in shown["nodes"] if n["res_id"] == f"{ids}/send"]
        assert shown["name"] != later["result"]["name"] and not {"version", "record"} & shown.keys(), (read, later)
        tap = {"element": button, "then": "read"}
        tapped, again, _ = client(
            ["input.tap", {"screen": shown["name"], **tap}],
            ["input.tap", {"screen": shown["name"], **tap}],
            ["screen.done", {}],
        )
        assert tapped["result"]["outcome"] == "done", tapped
        assert tapped["result"]["screen"]["before"]["nodes"] == shown["nodes"], tapped
        assert again["result"] == {"outcome": "failed", "reason": "stale"}, again
        made = calls("client:reader")
        first_read, _ = [r["id"] for r in made if r["op"] == "screen.read"][-2:]
        linked = [(r["result"], r["saw"]) for r in made if r["op"] == "input.tap"][-2:]
        assert linked == [("done", first_read), ("failed: stale", first_read)], (linked, first_read)

    with subtest("a tap that waits reaches the phone, and never after the client is revoked"):
        declared = machine.succeed("cat /etc/puppetroid/config.json")

        def downs():
            dump = machine.succeed(f"{adb} shell dumpsys input")
            assert "RecentQueue" in dump, dump
            return {at for line in dump.splitlines() if "MotionEvent(" in line and "action=DOWN" in line for at in re.findall(r"eventTime=(\d+)", line)}

        def leases():
            return len([r for r in records() if r["kind"] == "lease" and r["event"] == "opened"])

        def waiting_tap(name, meanwhile):
            [hidden] = client(["screen.read", {}])
            opened, read, _ = client(
                ["app.start", {"package": "${testPackage}", "screen": hidden["result"]["name"], "then": "read"}],
                ["screen.read", {}],
                ["screen.done", {}],
            )
            before, held = downs(), leases()
            lease = [["lease.open", {}], ["sleep", 12], ["lease.close", {}]]
            machine.succeed(f"systemd-run --unit={name}-lease -p User=test-adapter lease-adapter test {shlex.quote(json.dumps(lease))}")
            with machine.nested("waiting for the lease"):
                retry(lambda _: leases() > held)
            tap = [["input.tap", {"selector": {"res_id": f"{ids}/send"}, "screen": read["result"]["name"]}]]
            machine.succeed(f"systemd-run --unit={name} -p User=puppetroid-gateway -p StandardOutput=file:/run/{name}.jsonl client-socket {token} {shlex.quote(json.dumps(tap))}")
            machine.sleep(3)
            machine.fail(f"ps -eww -o args | grep -F -f {token}")
            assert machine.succeed("ps -eww -o args").count("client-socket") > 0
            meanwhile()
            [tapped] = answers(name, 1)
            machine.wait_until_succeeds(f"! systemctl is-active {name}-lease", timeout=60)
            machine.sleep(3)
            return tapped, downs() - before

        tapped, new = waiting_tap("allowed", lambda: None)
        assert tapped.get("result") == {"outcome": "done"} and new, (tapped, new)
        client(["screen.done", {}])

        def revoke():
            without = json.loads(declared)
            without["clients"] = {}
            machine.succeed(f"rm /etc/puppetroid/config.json && printf %s {shlex.quote(json.dumps(without))} > /etc/puppetroid/config.json")
            machine.succeed("systemctl reload puppetroid")

        tapped, new = waiting_tap("revoked", revoke)
        assert tapped["error"] == "closed" and not new, (tapped, new)
        [refused] = client(["screen.read", {}])
        assert refused["reason"] == "unknown_token", refused
        taps = [(r["peer"], r["result"]) for r in records() if r.get("op") == "input.tap" and r["peer"] == "client:reader"]
        assert taps[-1] == ("client:reader", "cancelled"), taps

    with subtest("10000 wrong tokens are a count in the audit, and the token of the client is nowhere"):
        def size():
            return int(machine.succeed("du -sb /var/lib/puppetroid/audit").split()[0])

        def turned_away():
            return sum(r["count"] for r in records() if r["kind"] == "refused")

        with machine.nested("waiting for the count of the refusals before"):
            retry(lambda _: turned_away() == 1)
        before = size()
        machine.succeed(f"runuser -u puppetroid-gateway -- client-socket {token} wrong 10000", timeout=300)
        with machine.nested("waiting for the count"):
            retry(lambda _: turned_away() == 10001)
        grown = size() - before
        assert grown < 100_000, grown
        print(f"10000 wrong tokens added {grown} bytes to the audit")
        machine.succeed(f"grep -qF -f {token} {token}")
        machine.fail(f"grep -rqF -f {token} /var/lib/puppetroid")
        machine.fail(f"journalctl -o export | grep -F -f {token}")

    ${audited}
  '';

  audited = ''
    with subtest("the audit holds one record per tool call that reached the owner, and its chain verifies"):
        def reached(answer):
            return answer["step"] in ops and not answer.get("error")

        def ran():
            made = Counter(ops[a["step"]] for a in answered if reached(a))
            hellos = len([r for r in records() if r.get("op") == "hello" and r["peer"] == "client:agent"])
            assert hellos >= made.total(), (hellos, made)
            return made + Counter({"hello": hellos})

        check_audit(machine, "client:agent", ran, {"op", "run", "adb"}, private)
        took = {}
        for answer in answered:
            if reached(answer) and not answer["isError"]:
                took.setdefault(answer["step"], []).append(answer["took"])
        print("tool call seconds: " + ", ".join(f"{step} median {statistics.median(t):.2f} of {len(t)}, slowest {max(t):.2f}" for step, t in sorted(took.items())))
  '';
in
testers.runNixOSTest {
  name = "puppetroid-mcp";

  nodes = { inherit machine; };

  testScript =
    imports
    + together {
      inherit common parts;
    };
}
