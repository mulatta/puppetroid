{
  lib,
  testers,
  callPackage,
  writeShellApplication,
  android-tools,
  writers,
  python3,
  module,
  callsModule,
  companion-test,
  puppetroid-adapter,
}:
let
  controller = "00:11:22:33:44:55";
  caller = "5550111";
  stranger = "5550222";
  dialed = "5550333";
  blocked = "5550444";
  placed = "5550444";
  longest = 25;
  testPackage = "puppetroid.testapp";
  rounds = 5;
  token = "a test token";
  secondToken = "another test token";
  takes = 10;
  called = "+15550666";

  emulator = callPackage ./emulator.nix { };

  callsAdapter = writers.writePython3Bin "calls-adapter" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./helpers/calls-adapter.py
  );

  leaseAdapter = writers.writePython3Bin "lease-adapter" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./helpers/lease-adapter.py
  );
  audioHelper = writers.writePython3Bin "audio-helper" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./helpers/audio-helper.py
  );

  linked = {
    systemd.services.puppetroid-audio.wantedBy = lib.mkForce [ ];
    puppetroid = {
      devices.phone.audioLink.enable = true;
      package = callPackage ../../packages/puppetroid.nix {
        android-tools = writeShellApplication {
          name = "adb";
          text = ''
            if [[ "$*" == "-s emulator-5554 shell dumpsys bluetooth_manager" ]]; then
              printf 'Bonded devices:\n  ${controller} Audio\n\n'
              printf 'Metadata:\n  ${controller} {profile connection policy(PBAP=0|MAP=0)}\n'
            else
              exec ${android-tools}/bin/adb "$@"
            fi
          '';
        };
      };
    };
  };

  service = {
    imports = [
      callsModule
      linked
    ];
    puppetroid = {
      adapters.agent.claims = lib.mkForce [ ];
      adapters.calls = {
        device = "phone";
        calls = {
          enable = true;
          clients.first = {
            tokenHash = "sha256:${builtins.hashString "sha256" token}";
            take = true;
          };
          clients.second = {
            tokenHash = "sha256:${builtins.hashString "sha256" secondToken}";
            take = true;
          };
        };
      };
    };
  };

  client = writers.writeBash "calls-client" ''
    exec ${python3.withPackages (ps: [ ps.aiohttp ])}/bin/python3 ${../../../docs/guide/calls-client.py}
  '';

  dialers = writers.writeBash "dial-clients" ''
    exec ${
      python3.withPackages (ps: [ ps.aiohttp ])
    }/bin/python3 ${./helpers/dial-clients.py} ${toString rounds}
  '';

  takers = writers.writeBash "take-clients" ''
    exec ${
      python3.withPackages (ps: [ ps.aiohttp ])
    }/bin/python3 ${./helpers/take-clients.py} ${toString takes}
  '';
in
testers.runNixOSTest {
  name = "puppetroid-calls";

  nodes.machine =
    { lib, pkgs, ... }:
    {
      imports = [
        emulator.phone
        emulator.owner
        emulator.signing.node
        module
      ];

      puppetroid = {
        audit.hashKeyFile = "/etc/puppetroid-test/audit-key";
        devices.phone = {
          serialFile = "/etc/puppetroid-test/serial-phone";
          dnd = "none";
        };
        adapters.agent = {
          device = "phone";
          user = "calls-adapter";
          claims = [ "calls" ];
        };
        adapters.listener = {
          device = "phone";
          user = "listener-adapter";
          requires.calls = true;
        };
        adapters.test = {
          device = "phone";
          user = "test-adapter";
          requires = {
            screen = true;
            apps.${testPackage} = {
              state = "installed";
              apk = companion-test;
            };
          };
        };
      };

      specialisation.service.configuration = service;

      specialisation.dialing.configuration = {
        imports = [ linked ];
        puppetroid.devices.phone.dial = {
          enable = true;
          inherit longest;
        };
      };

      specialisation.declining.configuration = {
        imports = [ service ];
        puppetroid.adapters.calls.calls = {
          country = "+1";
          nationalPrefix = "";
          others = "decline";
        };
      };

      specialisation.serving.configuration = {
        imports = [ service ];
        puppetroid.adapters.calls.calls = {
          country = "+1";
          others = "serve";
        };
      };

      specialisation.dialers.configuration = {
        imports = [ service ];
        puppetroid.devices.phone.dial.enable = true;
        puppetroid.adapters.calls.calls = {
          country = "+1";
          nationalPrefix = "1";
          clients.first.dial = "any";
        };
      };

      specialisation.off.configuration.puppetroid.adapters = lib.mkForce { };

      users.users.calls-adapter = {
        isSystemUser = true;
        group = "calls-adapter";
      };
      users.groups.calls-adapter = { };
      users.users.listener-adapter = {
        isSystemUser = true;
        group = "listener-adapter";
      };
      users.groups.listener-adapter = { };
      users.users.test-adapter = {
        isSystemUser = true;
        group = "test-adapter";
      };
      users.groups.test-adapter = { };

      environment.etc."puppetroid-test/audit-key".text = "a test hash key";

      environment.systemPackages = [
        pkgs.android-tools
        pkgs.flac
        pkgs.jq
        audioHelper
        callsAdapter
        leaseAdapter
      ];

      systemd.services.emulator = {
        environment.HOME = "/var/lib/emulator";
        script = lib.mkBefore ''
          # An empty token lets adb emu use the console without authentication.
          : > $HOME/.emulator_console_auth_token'';
      };
    };

  testScript = ''
    import shlex
    import statistics

    ${builtins.readFile ./helpers/audit-check.py}

    owned = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
    alone = "ADB_VENDOR_KEYS=/etc/puppetroid-test/adbkey adb -s emulator-5554"
    status = "/var/lib/puppetroid/phone/status.json"
    holders = "cmd role get-role-holders --user 0 android.app.role.DIALER"
    sms = "dumpsys package puppetroid.companion | grep -c '_SMS: granted=true'"
    runs = "journalctl -u puppetroid -o cat | grep -c 'run ended'"
    idle, ringing, off_hook = range(3)
    started = {}
    users = {"agent": "calls-adapter", "listener": "listener-adapter"}

    def call_state(adb=owned):
        registry = machine.succeed(f"{adb} shell dumpsys telephony.registry")
        return int(registry.split("mCallState=", 1)[1].split()[0])

    def wait_for_call_state(state, adb=owned, timeout=60):
        machine.wait_until_succeeds(f"{adb} shell dumpsys telephony.registry | grep -q 'mCallState={state}'", timeout=timeout)

    def link_service(adb=owned):
        dumped = machine.succeed(f"{adb} shell dumpsys activity services puppetroid.companion")
        return next((r for r in dumped.split("* ServiceRecord{") if ".LinkService}" in r.splitlines()[0]), "")

    def now():
        return float(machine.succeed("date +%s.%N"))

    def ring(number="${caller}"):
        return float(machine.succeed(f"date +%s.%N; {owned} emu gsm call {number} >&2"))

    def give_up(number="${caller}"):
        machine.succeed(f"{owned} emu gsm cancel {number}")

    def start(name, *steps, adapter="agent"):
        started[name] = adapter
        machine.succeed(
            f"systemd-run --unit={name} -p User={users[adapter]} -p StandardOutput=file:/run/{name}.jsonl"
            f" calls-adapter {shlex.quote(json.dumps(steps))} {adapter}"
        )
        said(name, 0)

    def said(name, count):
        try:
            machine.wait_until_succeeds(f"[ $(wc -l < /run/{name}.jsonl) -ge {3 + count} ]", timeout=90)
        except Exception:
            for command in (
                f"cat /run/{name}.jsonl",
                f"{owned} shell dumpsys telephony.registry | grep -m1 -o 'mCallState=[0-9]'",
                f"{owned} shell dumpsys activity processes | grep -A30 ':puppetroid.companion/' | grep -m2 -E 'setProcState|isFrozen'",
                f"{owned} logcat -d -v time -b all | grep -E 'Telecom|CallTracker|puppetroid' | tail -300",
            ):
                print(f"{command}:\n{machine.execute(command)[1]}")
            raise
        lines = machine.succeed(f"cat /run/{name}.jsonl").splitlines()
        return [json.loads(line) for line in lines][3:]

    def records():
        kept = ledger(machine)
        return [json.loads(line) for line in kept]

    def recorded(call):
        dropped = ("id", "time", "prev", "kind", "device", "call", "number")
        return [
            {k: v for k, v in record.items() if k not in dropped}
            for record in records()
            if record["kind"] == "call" and record["call"] == call
        ]

    def last_call():
        return [r for r in records() if r["kind"] == "call"][-1]

    def front():
        return machine.succeed(f"{owned} shell dumpsys activity activities | grep -m1 ResumedActivity")

    def type_in_test_app(text):
        ids = "${testPackage}:id"
        done, met = {"outcome": "done"}, {"met": True}

        def present(selector):
            return ["screen.wait", {"selector": selector, "until": "present", "timeout": 20}, met]

        steps = [
            ["lease.open", {}, {}],
            ["app.start", {"package": "${testPackage}"}, done],
            present({"res_id": f"{ids}/send"}),
            ["input.text", {"selector": {"res_id": f"{ids}/field"}, "text": text}, done],
            ["input.tap", {"selector": {"res_id": f"{ids}/send"}}, done],
            present({"res_id": f"{ids}/shown", "text": text}),
        ]
        output = machine.succeed(f"runuser -u test-adapter -- lease-adapter test {shlex.quote(json.dumps(steps))}")
        answers = [json.loads(line) for line in output.splitlines()]
        assert len(answers) == 1 + len(steps) and answers[-1]["result"]["met"], answers
        assert "${testPackage}" in front(), front()
        machine.succeed(f"{owned} shell logcat -d -s PuppetroidTestApp | grep -q 'typed: {text}$'")

    def voip(do):
        machine.succeed(f"{owned} shell am start -n ${testPackage}/.Voip --es do {do}")

    def take_in_app(ring):
        voip(ring)
        machine.wait_until_succeeds(f"{owned} shell dumpsys telecom | grep -q 'TC@.*state=RINGING'", timeout=30)
        taken = now()
        voip("answer")
        return taken

    def dial():
        machine.succeed(f"{owned} shell am start -a android.intent.action.CALL -d tel:${dialed}")

    def press_end():
        machine.succeed(f"{owned} shell input keyevent KEYCODE_ENDCALL")

    def telecom_calls(adb=owned):
        dumped = machine.succeed(f"{adb} shell dumpsys telecom | grep -oE 'TC@[0-9]+, state=[A-Z_]+' | sort -u || true")
        return sorted(line.split("state=")[1] for line in dumped.split() if "state=" in line)

    machine.wait_for_unit("multi-user.target")
    ${emulator.boot}
    ${emulator.signing.script}
    machine.succeed("systemctl start puppetroid.service")

    with subtest("the owner installs the companion and gives it the dialer role"):
        machine.wait_until_succeeds(f"jq -e '.findings == []' {status}", timeout=300)
        assert machine.succeed(f"{owned} shell {holders}").strip() == "puppetroid.companion"
        machine.wait_until_succeeds("journalctl -u puppetroid | grep -q 'phone: companion link up'", timeout=120)

    with subtest("the link stays up while nothing happens on the phone, held by the service"):
        machine.sleep(60)
        links = [r["event"] for r in records() if r["kind"] == "link"]
        assert links == ["up"], links
        assert "isForeground=true" in link_service(), link_service()

    with subtest("the next run leaves the SMS permissions that Android gave with the role"):
        before = int(machine.succeed(runs))
        machine.succeed("systemctl reload puppetroid")
        machine.wait_until_succeeds(f"[ $({runs}) -gt {before} ]", timeout=300)
        machine.succeed(f"jq -e '.findings == []' {status}")
        assert int(machine.succeed(f"{owned} shell \"{sms}\"")) == 3
        revokes = [r for r in records() if r["kind"] == "adb" and "revoke" in r["argv"]]
        assert not revokes, revokes

    with subtest("with Do Not Disturb at none, a call still reaches the adapter, which declines it"):
        assert machine.succeed(f"{owned} shell settings get global zen_mode").strip() == "2"
        start("declined", ["expect", "ringing"], ["end"], ["expect", "ended"])
        ring()
        rang, declined, ended = said("declined", 3)
        assert (rang["event"], rang["number"]) == ("ringing", "${caller}"), rang
        assert declined["outcome"] == "executed", declined
        assert (ended["call"], ended["why"]) == (rang["call"], "adapter"), ended
        wait_for_call_state(idle)
        assert recorded(rang["call"]) == [{"event": "ringing"}, {"event": "ended", "why": "adapter"}], recorded(rang["call"])

    with subtest("an adapter answers a call, sees it active, and ends it"):
        to_ringing, to_active = [], []
        for n in range(${toString rounds}):
            start(f"round{n}", ["expect", "ringing"], ["answer"], ["expect", "active"], ["end"], ["expect", "ended"])
            placed = ring()
            rang, answered, active, hung_up, ended = said(f"round{n}", 5)
            assert rang["number"] == "${caller}", rang
            assert (answered["outcome"], hung_up["outcome"]) == ("executed", "executed"), (answered, hung_up)
            assert (active["call"], ended["call"], ended["why"]) == (rang["call"], rang["call"], "adapter"), (active, ended)
            to_ringing.append(rang["time"] - placed)
            to_active.append(active["time"] - answered["sent"])
            wait_for_call_state(idle)
        rung, picked_up, over = recorded(rang["call"])
        assert (rung, picked_up) == ({"event": "ringing"}, {"event": "answered", "peer": "adapter:agent"}), (rung, picked_up)
        assert over.pop("ms") >= 0 and over == {"event": "ended", "peer": "adapter:agent", "why": "adapter"}, over
        for name, took in (("the console's call to ringing", to_ringing), ("call.answer to active", to_active)):
            shown = ", ".join(f"{t:.3f}" for t in took)
            print(f"{name}: median {statistics.median(took):.3f} s of ${toString rounds} ({shown})")

    with subtest("an adapter that reads calls without the claim can neither answer nor end one"):
        refusal = "adapter 'listener' holds no claim calls"
        start("listener", ["expect", "ringing"], ["answer"], ["until", "/run/claimant-active"], ["end"], adapter="listener")
        start(
            "claimant",
            ["expect", "ringing"],
            ["until", "/run/listener-answered"],
            ["answer"],
            ["expect", "active"],
            ["until", "/run/listener-ended"],
            ["end"],
            ["expect", "ended"],
        )
        ring()
        rang, answering = said("listener", 2)
        assert (answering["op"], answering["refused"]) == ("call.answer", refusal), answering
        machine.succeed("touch /run/listener-answered")
        _, answered, active = said("claimant", 3)
        assert (answered["outcome"], active["call"]) == ("executed", rang["call"]), (answered, active)
        machine.succeed("touch /run/claimant-active")
        *_, ending = said("listener", 3)
        assert (ending["op"], ending["refused"]) == ("call.end", refusal), ending
        machine.sleep(5)
        assert call_state() == off_hook
        assert [r["event"] for r in recorded(rang["call"])] == ["ringing", "answered"], recorded(rang["call"])
        machine.succeed("touch /run/listener-ended")
        *_, hung_up, ended = said("claimant", 5)
        assert (hung_up["outcome"], ended["call"], ended["why"]) == ("executed", rang["call"], "adapter"), (hung_up, ended)
        wait_for_call_state(idle)
        refused = [
            (r["op"], r["result"], r["claim"])
            for r in records()
            if r["kind"] == "op" and r["peer"] == "adapter:listener" and r.get("op") in ("call.answer", "call.end")
        ]
        assert refused == [("call.answer", f"error: {refusal}", "calls"), ("call.end", f"error: {refusal}", "calls")], refused

    with subtest("a call that the other party gives up ends with the other party as why"):
        start("missed", ["expect", "ringing"], ["expect", "ended"])
        ring()
        said("missed", 1)
        give_up()
        _, ended = said("missed", 2)
        assert ended["why"] == "remote", ended
        assert recorded(ended["call"])[-1] == {"event": "ended", "why": "remote"}, recorded(ended["call"])
        wait_for_call_state(idle)
        start("hung", ["expect", "ringing"], ["answer"], ["expect", "active"], ["expect", "ended"])
        ring()
        said("hung", 3)
        assert call_state() == off_hook
        give_up()
        *_, ended = said("hung", 4)
        assert ended["why"] == "remote", ended
        wait_for_call_state(idle)

    with subtest("an adapter that starts while a call rings learns of it"):
        ring()
        wait_for_call_state(ringing)
        start("late", ["expect", "ringing"], ["end"], ["expect", "ended"])
        rang, _, _ = said("late", 3)
        assert rang["number"] == "${caller}", rang
        wait_for_call_state(idle)

    with subtest("a call that no adapter placed is told without a request, and ends after 10 s"):
        start("unplaced", ["expect", "dialing"], ["expect", "dialedactive"], ["expect", "dialedended"])
        dial()
        dialing, active, ended = said("unplaced", 3)
        assert [told["request"] for told in (dialing, active, ended)] == [None] * 3, (dialing, active, ended)
        assert ended["why"] == "unattended", ended
        began, picked_up, over = recorded(dialing["call"])
        assert (began, picked_up) == ({"event": "dialed"}, {"event": "answered"}), (began, picked_up)
        assert 9000 <= over.pop("ms") <= 20000 and over == {"event": "ended", "why": "unattended"}, over
        wait_for_call_state(idle)

    with subtest("a call that becomes active without an answer of an adapter ends after 10 s"):
        start("unanswered", ["expect", "ringing"], ["expect", "active"], ["expect", "ended"])
        ring()
        said("unanswered", 1)
        machine.succeed(f"{owned} shell input keyevent KEYCODE_CALL")
        rang, _, ended = said("unanswered", 3)
        assert (ended["call"], ended["why"]) == (rang["call"], "unattended"), ended
        assert [r.get("peer") for r in recorded(rang["call"])] == [None] * 3, recorded(rang["call"])
        wait_for_call_state(idle)

    with subtest("the call of an app reaches no adapter and no record, and an answer beside it is busy"):
        start(
            "app",
            ["expect", "ringing"],
            ["answer"],
            ["expect", "ended"],
            ["expect", "ringing"],
            ["answer"],
            ["expect", "active"],
            ["end"],
            ["expect", "ended"],
        )
        known = {r["call"] for r in records() if r["kind"] == "call"}
        take_in_app("ring")
        machine.sleep(2)
        assert telecom_calls() == ["ACTIVE"], telecom_calls()
        ring()
        rang, busy = said("app", 2)
        assert (rang["number"], busy["outcome"], busy["reason"]) == ("${caller}", "failed", "busy"), (rang, busy)
        give_up()
        said("app", 3)
        voip("end")
        machine.wait_until_succeeds(f"{owned} shell dumpsys audio | grep -q 'Actual mode = MODE_NORMAL'", timeout=30)
        ring()
        *_, again, answered, _, _, ended = said("app", 8)
        assert (answered["outcome"], ended["call"]) == ("executed", again["call"]), (answered, ended)
        assert {r["call"] for r in records() if r["kind"] == "call"} - known == {rang["call"], again["call"]}
        wait_for_call_state(idle)

    with subtest("the taps of another adapter's lease reach its app while a call rings and while it is active"):
        start(
            "beside",
            ["expect", "ringing"],
            ["until", "/run/answer"],
            ["answer"],
            ["expect", "active"],
            ["until", "/run/end"],
            ["end"],
            ["expect", "ended"],
        )
        ring()
        said("beside", 1)
        type_in_test_app("ringing")
        assert call_state() == ringing
        machine.succeed("touch /run/answer")
        said("beside", 3)
        type_in_test_app("active")
        assert call_state() == off_hook
        machine.succeed("touch /run/end")
        said("beside", 5)
        wait_for_call_state(idle)

    with subtest("a call that an adapter answered ends once the link was down for the grace time"):
        grace = ${toString (builtins.fromJSON (builtins.readFile ../../../contract/internal/companion.json)).call_grace}
        start("cut", ["expect", "ringing"], ["answer"], ["expect", "active"])
        ring()
        rang, _, _ = said("cut", 3)
        stopping = now()
        machine.succeed("systemctl stop puppetroid")
        machine.succeed(f"{alone} wait-for-device")
        assert call_state(alone) == off_hook
        assert not link_service(alone), link_service(alone)
        wait_for_call_state(idle, alone, grace + 30)
        took = now() - stopping
        print(f"the call ended {took:.1f} s after the owner began to stop")
        assert grace - 1 <= took <= grace + 20, took
        machine.succeed("adb kill-server")
        machine.succeed("systemctl start puppetroid")
        machine.wait_until_succeeds("journalctl -u puppetroid -o cat | tac | grep -m1 'companion link' | grep -q 'link up'", timeout=180)
        assert "isForeground=true" in link_service(), link_service()
        for _ in range(60):
            if len(recorded(rang["call"])) == 3:
                break
            machine.sleep(1)
        *_, cut = recorded(rang["call"])
        assert cut.pop("ms") >= grace * 1000 and cut == {"event": "ended", "why": "link"}, cut

    with subtest("the number is in no record and no log line, and audit find finds its calls"):
        def ran():
            files = " ".join(f"/run/{name}.jsonl" for name, adapter in started.items() if adapter == "agent")
            lines = machine.succeed(f"cat {files}").splitlines()
            return Counter(entry["op"] for entry in map(json.loads, lines) if "op" in entry)

        check_audit(machine, "adapter:agent", ran, {"op", "call", "link", "run", "adb"}, ["${caller}", "${dialed}"])
        logged = machine.succeed("journalctl -u puppetroid -o cat")
        assert "${caller}" not in logged and "${dialed}" not in logged
        found, dialed = [
            [json.loads(line) for line in machine.succeed(f"printf %s {number} | puppetroid audit find").splitlines()]
            for number in ("${caller}", "${dialed}")
        ]
        calls = [record for record in records() if record["kind"] == "call"]
        assert found == [r for r in calls if r not in dialed] and len(found) >= 3 * ${toString rounds}, (len(found), len(calls))
        assert [r["event"] for r in dialed] == ["dialed", "answered", "ended"], dialed

    def helper(until, mode=""):
        machine.execute("systemctl stop helper")
        links = machine.succeed("journalctl -u puppetroid -o cat | grep -c 'phone: audio helper connected' || true")
        address = machine.succeed(f"{owned} shell settings get secure bluetooth_address").strip().upper()
        machine.succeed(f"systemd-run --collect --unit=helper -p User=puppetroid-audio audio-helper {until} ${controller} {address} {mode}")
        machine.wait_until_succeeds(f"[ $(journalctl -u puppetroid -o cat | grep -c 'phone: audio helper connected') -gt {int(links)} ]", timeout=30)

    def client(name):
        machine.succeed(
            f"systemd-run --collect --unit={name} -p DynamicUser=yes -p StandardOutput=file:/run/{name}.txt"
            " -E CALLS_URL=http://127.0.0.1:7443 -E 'CALLS_TOKEN=${token}' ${client}"
        )
        machine.wait_until_succeeds("journalctl -u puppetroid-calls -o cat | grep -q 'the owner tells of calls'", timeout=30)

    with subtest("a device that declares no dial dials nothing"):
        start("undeclared", ["dial", "${placed}"])
        (refused,) = said("undeclared", 1)
        assert (refused["outcome"], refused["reason"]) == ("failed", "not_declared"), refused
        assert telecom_calls() == [], telecom_calls()

    with subtest("an adapter dials, sees the call dialing and active under its request, and ends it"):
        ups = "journalctl -u puppetroid -o cat | grep -c 'phone: companion link up'"
        before = int(machine.succeed(ups))
        machine.succeed("/run/current-system/specialisation/dialing/bin/switch-to-configuration test")
        machine.wait_until_succeeds(f"[ $({ups}) -gt {before} ]", timeout=180)
        helper(100000)
        machine.wait_until_succeeds("puppetroid apply phone", timeout=90)
        granted = machine.succeed(f"{owned} shell dumpsys package puppetroid.companion | grep -m1 'CALL_PHONE: granted'").strip()
        print(f"the role gave the companion: {granted}")
        assert "granted=true" in granted, granted
        to_dialing, to_active = [], []
        for n in range(${toString rounds}):
            start(f"dial{n}", ["dial", "${placed}"], ["expect", "dialing"], ["expect", "dialedactive"], ["end"], ["expect", "dialedended"])
            asked, dialing, active, hung_up, ended = said(f"dial{n}", 5)
            assert (asked["outcome"], hung_up["outcome"]) == ("dialed", "executed"), (asked, hung_up)
            calls = {asked["call"], dialing["call"], active["call"], ended["call"]}
            assert len(calls) == 1 and ended["why"] == "adapter", (asked, dialing, active, ended)
            assert dialing["request"] == active["request"] and len(dialing["request"]) == 32, (dialing, active)
            to_dialing.append(dialing["time"] - asked["sent"])
            to_active.append(active["time"] - dialing["time"])
            wait_for_call_state(idle)
            machine.sleep(3)
        began, picked_up, over = recorded(asked["call"])
        mine = {"peer": "adapter:agent"}
        assert (began, picked_up) == ({"event": "dialed"} | mine, {"event": "answered"} | mine), (began, picked_up)
        assert over.pop("ms") >= 0 and over.pop("audio_in") >= 0 and over.pop("audio_out") >= 0, over
        assert over == {"event": "ended", "why": "adapter"} | mine, over
        for name, took in (("call.dial to dialing", to_dialing), ("dialing to active, which the emulator sends by itself", to_active)):
            shown = ", ".join(f"{t:.3f}" for t in took)
            print(f"{name}: median {statistics.median(took):.3f} s of ${toString rounds} ({shown})")
        assert max(to_dialing) <= 2, to_dialing

    with subtest("the phone has the call that the adapter dialed, and the number is in no record and no log line"):
        start("shown", ["dial", "${placed}"], ["expect", "dialing"], ["expect", "dialedactive"], ["until", "/run/shown"], ["end"], ["expect", "dialedended"])
        said("shown", 3)
        assert telecom_calls() == ["ACTIVE"] and call_state() == off_hook, telecom_calls()
        print("the console lists:", repr(machine.succeed(f"{owned} emu gsm list").replace("\r", "").strip()))
        machine.succeed("touch /run/shown")
        said("shown", 5)
        wait_for_call_state(idle)
        machine.sleep(3)
        assert "${placed}" not in machine.succeed("journalctl -u puppetroid -o cat")
        assert "${placed}" not in "".join(ledger(machine))
        found = [json.loads(line) for line in machine.succeed("printf %s ${placed} | puppetroid audit find").splitlines()]
        dials = [r["result"] for r in found if r.get("op") == "call.dial"]
        assert dials == ["failed: not_declared"] + (${toString rounds} + 1) * ["executed"], dials
        assert len([r for r in found if r["kind"] == "call"]) == 3 * (${toString rounds} + 1), found

    with subtest("a code of the carrier and an emergency number reach no call"):
        start("refused", ["dial", "*21*${placed}#"], ["dial", "#31#${placed}"], ["dial", "112"], ["dial", "911"])
        star, hash_, *emergency = said("refused", 4)
        for refused in (star, hash_):
            assert refused["refused"] == "number is not digits after at most one +", refused
        for refused in emergency:
            assert (refused["outcome"], refused["reason"], refused["detail"]) == ("failed", "rejected", "emergency number"), refused
        assert telecom_calls() == [] and call_state() == idle, telecom_calls()
        ops = [r for r in records() if r.get("op") == "call.dial"][-4:]
        assert [r["result"] for r in ops] == 2 * ["error: number is not digits after at most one +"] + 2 * ["failed: rejected"], ops

    with subtest("no dial beside a call that rings"):
        start("beside-ring", ["expect", "ringing"], ["dial", "${placed}"], ["end"], ["expect", "ended"])
        ring()
        _, busy, _, _ = said("beside-ring", 4)
        assert (busy["outcome"], busy["reason"]) == ("failed", "busy"), busy
        wait_for_call_state(idle)

    with subtest("the owner ends a dialed call that lasts longer than the device allows"):
        start("long", ["dial", "${placed}"], ["expect", "dialing"], ["expect", "dialedactive"], ["listen"], ["expect", "dialedended"])
        active = said("long", 3)[2]
        *_, ended = said("long", 5)
        took = ended["time"] - active["time"]
        print(f"the call ended {took:.1f} s after it was active, and the device allows ${toString longest} s")
        assert ended["why"] == "limit" and ${toString longest} - 1 <= took <= ${toString longest} + 10, (ended, took)
        wait_for_call_state(idle)
        machine.sleep(3)

    with subtest("a dialed call ends once the link was down for the grace time"):
        start("dial-cut", ["dial", "${placed}"], ["expect", "dialing"])
        _, dialing = said("dial-cut", 2)
        stopping = now()
        machine.succeed("systemctl stop puppetroid")
        machine.succeed(f"{alone} wait-for-device")
        print(f"at the cut Telecom had {telecom_calls(alone)}")
        assert call_state(alone) == off_hook
        wait_for_call_state(idle, alone, grace + 30)
        took = now() - stopping
        print(f"the dialed call ended {took:.1f} s after the owner began to stop")
        assert grace - 1 <= took <= grace + 20, took
        machine.succeed("adb kill-server")
        machine.succeed("systemctl start puppetroid")
        machine.wait_until_succeeds("journalctl -u puppetroid -o cat | tac | grep -m1 'companion link' | grep -q 'link up'", timeout=180)
        for _ in range(60):
            if recorded(dialing["call"])[-1]["event"] == "ended":
                break
            machine.sleep(1)
        *_, cut = recorded(dialing["call"])
        assert cut["event"] == "ended" and cut["why"] == "link", cut

    with subtest("a client of the call service answers a call, speaks, is interrupted, and hangs up"):
        machine.succeed("/run/booted-system/specialisation/service/bin/switch-to-configuration test || true")
        machine.wait_for_open_port(7443)
        machine.wait_until_succeeds("journalctl -u puppetroid -o cat | tac | grep -m1 'companion link' | grep -q 'link up'", timeout=180)
        machine.succeed("puppetroid-calls allow '555-0111'")
        assert machine.succeed("puppetroid calls list").strip() == "${caller}"
        helper(50)
        machine.wait_until_succeeds("puppetroid apply phone", timeout=90)
        client("talks")
        ring()
        machine.wait_until_succeeds("grep -q \"'why': 'client'\" /run/talks.txt", timeout=60)
        printed = machine.succeed("cat /run/talks.txt")
        print(printed)
        assert printed.index("'type': 'start', 'rate': 8000") < printed.index("'type': 'mark', 'name': 'tone'"), printed
        assert "silence after sound" in machine.succeed("journalctl -u helper -o cat")
        wait_for_call_state(idle)
        ended = last_call()
        assert (ended["peer"], ended["why"]) == ("adapter:calls", "adapter") and ended["audio_in"] == ended["audio_out"] > 0, ended

    with subtest("the call that the client spoke on is a FLAC file whose hashes the row, the log and the audit hold"):
        machine.wait_until_succeeds("puppetroid-calls recordings list | grep -q ' closed noted$'", timeout=30)
        (listed,) = machine.succeed("puppetroid-calls recordings list").splitlines()
        tape, call, holder, sides, _, seconds, dropped, *_ = listed.split()
        assert (call, holder, sides, dropped) == (ended["call"], "first", "sent", "0.0") and float(seconds) > 1, listed
        file = f"/var/lib/puppetroid-calls/recordings/{tape}.flac"
        assert machine.succeed(f"stat -c '%U %a' {file}").split() == ["puppetroid-calls", "600"]
        raw = f"flac --silent --decode --stdout --force-raw-format --endian=little --sign=signed {file}"
        pcm = machine.succeed(f"{raw} | sha256sum").split()[0]
        sha = machine.succeed(f"sha256sum {file}").split()[0]
        spoken = int(machine.succeed(f"{raw} | tr -d '\\0' | wc -c"))
        assert spoken > 8000, spoken
        hashes = f"pcm sha256:{pcm}, file sha256:{sha}"
        machine.succeed(f"journalctl -u puppetroid-calls -o cat | grep -F 'recording {tape} of call {call}: closed' | grep -qF '{hashes}'")
        assert machine.succeed("puppetroid-calls recordings verify").strip() == f"{tape} ok"
        noted = {"call": call, "event": "closed", "pcm": f"sha256:{pcm}", "file": f"sha256:{sha}", "state": "closed", "dropped": 0, "missing": 0}

        def notes():
            return [(r["args"], r["ref"], r["peer"], r["result"]) for r in records() if r.get("op") == "call.recording"]

        assert notes() == [(noted, f"recording:{tape}", "adapter:calls", "ok")], notes()
        assert machine.succeed(f"puppetroid-calls recordings export {tape} | base64 -d | sha256sum").split()[0] == sha
        assert notes()[1:] == [(noted | {"event": "exported"}, f"recording:{tape}", "adapter:calls", "ok")], notes()
        assert "intact" in machine.succeed("puppetroid audit verify 2>&1")

    with subtest("a call of the client whose service dies ends"):
        helper(100000)
        ring()
        machine.wait_until_succeeds("journalctl -u helper -o cat | grep -c 'chunks with sound: 1$' | grep -qx 2", timeout=60)
        machine.succeed("systemctl kill -s KILL puppetroid-calls")
        killed = now()
        wait_for_call_state(idle)
        took = now() - killed
        print(f"the call ended {took:.1f} s after its service was killed")
        assert took <= 20, took
        ended = last_call()
        assert (ended["peer"], ended["why"]) == ("adapter:calls", "adapter"), ended

    def heard(what):
        return int(machine.succeed(f"journalctl -u helper -o cat | grep -c '^{what}$' || true"))

    def wait_until_heard(what, count):
        machine.wait_until_succeeds(f"[ $(journalctl -u helper -o cat | grep -c '^{what}$') -ge {count} ]", timeout=60)

    def talking():
        begun = heard("sound begins")
        ring()
        wait_until_heard("sound begins", begun + 1)
        return begun + 1, heard("sound ends")

    def goes_on(name, begun):
        wait_until_heard("sound begins", begun + 1)
        machine.wait_until_succeeds(f"grep -q \"'why': 'client'\" /run/{name}.txt", timeout=60)
        wait_for_call_state(idle)
        ended = last_call()
        assert (ended["peer"], ended["why"]) == ("adapter:calls", "adapter"), ended

    with subtest("the audio of a call waits while another call goes out, which ends, and goes on after it"):
        machine.wait_for_open_port(7443)
        helper(100000)
        client("beside-dialed")
        begun, ended = talking()
        dial()
        wait_until_heard("sound ends", ended + 1)
        goes_on("beside-dialed", begun)
        machine.succeed("systemctl stop beside-dialed")

    with subtest("the audio of a call waits for the call of an app, and goes on when the companion took it off hold"):
        client("beside-app")
        begun, ended = talking()
        take_in_app("ring")
        wait_until_heard("sound ends", ended + 1)
        machine.sleep(12)
        assert telecom_calls() == ["ACTIVE", "ON_HOLD"], telecom_calls()
        assert heard("sound begins") == begun
        voip("end")
        goes_on("beside-app", begun)

    with subtest("a call on hold beside an app that hides its call ends after 10 s, and the call of the app goes on"):
        begun, ended = talking()
        taken = take_in_app("ring_hidden")
        machine.wait_until_succeeds("grep -q \"'why': 'audio_link'\" /run/beside-app.txt", timeout=60)
        took = now() - taken
        print(f"the call ended {took:.1f} s after the app's call was taken")
        assert 9 <= took <= 20, took
        assert last_call()["why"] == "audio_link", last_call()
        assert telecom_calls() == ["ACTIVE"], telecom_calls()
        voip("end")
        machine.succeed("systemctl stop beside-app")

    with subtest("an owner that starts anew ends the call that the last one answered"):
        machine.wait_for_open_port(7443)
        client("left")
        ring()
        machine.wait_until_succeeds("grep -q \"'type': 'start'\" /run/left.txt", timeout=60)
        machine.succeed("systemctl stop puppetroid-calls")
        machine.succeed("systemctl restart puppetroid")
        restarted = now()
        machine.wait_until_succeeds(f"{owned} get-state", timeout=30)
        assert call_state() == off_hook
        helper(100000)
        wait_for_call_state(idle)
        took = now() - restarted
        print(f"the call ended {took:.1f} s after its owner started anew")
        assert took <= 25, took
        ended = last_call()
        assert "peer" not in ended and ended["why"] in ("unattended", "audio_link"), ended
        machine.succeed("systemctl start puppetroid-calls")

    with subtest("two clients take one call from each other, and the phone keeps it"):
        machine.wait_for_open_port(7443)
        helper(100000, "voices")
        machine.execute("systemctl stop left")
        machine.succeed(
            "systemd-run --collect --unit=takers -p DynamicUser=yes -p StandardOutput=file:/run/takers.txt"
            " -E CALLS_URL=http://127.0.0.1:7443 -E 'FIRST=${token}' -E 'SECOND=${secondToken}' ${takers}"
        )
        machine.wait_until_succeeds("grep -q listening /run/takers.txt", timeout=30)
        ring()
        machine.wait_until_succeeds("grep -q 'took ${toString takes} times' /run/takers.txt", timeout=90)
        assert telecom_calls() == ["ACTIVE"], telecom_calls()
        assert call_state() == off_hook
        call = last_call()["call"]
        assert [r["event"] for r in recorded(call)] == ["ringing", "answered"], recorded(call)
        machine.succeed("touch /run/takers-end")
        machine.wait_until_succeeds("grep -q \"'why': 'client'\" /run/takers.txt", timeout=30)
        wait_for_call_state(idle)
        printed = machine.succeed("cat /run/takers.txt")
        print(printed)
        turns = [json.loads(line) for line in printed.splitlines() if line.startswith("{\"")]
        assert len(turns) == ${toString takes}, turns
        for turn in turns:
            assert (turn["closed"], turn["end"]) == ([4005, "taken"], [409, "not_held"]), turn
        assert "the other party" in turns[0]["heard"], turns[0]
        assert all(turn["heard"] == ["the other party"] for turn in turns[1:]), turns
        voices = [line.split() for line in machine.succeed("journalctl -u helper -o cat | grep '^voice '").splitlines()]
        print(f"silent chunks of 20 ms at the phone before each new holder: {[int(v[3]) for v in voices[1:]]}")
        assert [v[1] for v in voices] == [("1111", "2222")[n % 2] for n in range(${toString takes} + 1)], voices
        ended = last_call()
        assert (ended["call"], ended["peer"], ended["why"]) == (call, "adapter:calls", "adapter"), ended
        helper(100000)

    with subtest("a call of a number that is not allowed rings on and reaches no client"):
        machine.wait_for_open_port(7443)
        machine.succeed("puppetroid-calls deny ${caller}")
        client("denied")
        ring()
        machine.wait_until_succeeds("journalctl -u puppetroid-calls -o cat | grep -q 'no client is served'", timeout=30)
        machine.sleep(3)
        assert call_state() == ringing
        assert machine.succeed("cat /run/denied.txt") == ""
        give_up()
        wait_for_call_state(idle)

    def declines():
        return int(machine.succeed("journalctl -u puppetroid-calls -o cat | grep -c 'was declined' || true"))

    def is_declined(number):
        before = declines()
        placed = ring(number)
        machine.wait_until_succeeds(f"[ $(journalctl -u puppetroid-calls -o cat | grep -c 'was declined') -gt {before} ]", timeout=30)
        print(f"the call was over {now() - placed:.1f} s after the console placed it")
        wait_for_call_state(idle)
        ended = last_call()
        found = machine.succeed(f"printf %s {number} | puppetroid audit find").splitlines()
        assert json.loads(found[-1]) == ended, (found[-1], ended)
        assert "peer" not in ended and ended["why"] == "adapter", ended
        ends = [r for r in records() if r.get("op") == "call.end"]
        assert (ends[-1]["ref"], ends[-1]["args"]["call"]) == ("not_allowed", ended["call"]), ends[-1]

    with subtest("a call of a blocked number is declined where other calls ring on"):
        machine.succeed("puppetroid-calls block ${blocked}")
        assert machine.succeed("puppetroid calls list --blocked").strip() == "${blocked}"
        is_declined("${blocked}")
        assert machine.succeed("cat /run/denied.txt") == ""

    with subtest("with others = decline, the phone declines such a call and still rings for an allowed number"):
        machine.succeed("/run/booted-system/specialisation/declining/bin/switch-to-configuration test")
        machine.wait_for_open_port(7443)
        client("declining")
        is_declined("${caller}")
        assert machine.succeed("cat /run/declining.txt") == ""
        machine.succeed("puppetroid-calls allow ${caller}")
        ring()
        machine.wait_until_succeeds("grep -q \"'type': 'start'\" /run/declining.txt", timeout=60)
        assert call_state() == off_hook
        give_up()
        wait_for_call_state(idle)

    with subtest("with others = serve, a client gets the calls of an allowed number and of a stranger, and none of a blocked one"):
        machine.succeed("/run/booted-system/specialisation/serving/bin/switch-to-configuration test")
        machine.wait_for_open_port(7443)
        client("serving")
        for count, (number, who) in enumerate((("${caller}", "listed"), ("${stranger}", "stranger")), 1):
            ring(number)
            machine.wait_until_succeeds(f"[ $(grep -c \"'type': 'start'\" /run/serving.txt) -ge {count} ]", timeout=60)
            shown = f"'number': '{number}', 'caller': '{who}', 'state': 'ringing', 'held_by': None"
            assert shown in machine.succeed("cat /run/serving.txt"), shown
            assert call_state() == off_hook
            give_up(number)
            wait_for_call_state(idle)
        is_declined("${blocked}")
        printed = machine.succeed("cat /run/serving.txt")
        print(printed)
        assert "${blocked}" not in printed, printed
        for number in ("${caller}", "${stranger}", "${blocked}"):
            for unit in ("puppetroid", "puppetroid-calls"):
                assert number not in machine.succeed(f"journalctl -u {unit} -o cat"), (number, unit)
            assert number not in "".join(ledger(machine)), number

    with subtest("a client places a call: the same request sent again dials once, and a second client takes the call where the emulator keeps it"):
        machine.execute("systemctl stop serving")
        machine.succeed("/run/booted-system/specialisation/dialers/bin/switch-to-configuration test")
        machine.wait_for_open_port(7443)
        helper(100000, "voices")
        machine.wait_until_succeeds("puppetroid apply phone", timeout=90)
        machine.wait_until_succeeds("journalctl -u puppetroid-calls -o cat | tac | grep -m1 'owner' | grep -q 'the owner tells of calls'", timeout=60)
        def stays_up(number):
            machine.succeed(f"{owned} shell am start -a android.intent.action.CALL -d tel:{number}")
            machine.sleep(1)
            states = telecom_calls()
            if call_state() != idle:
                press_end()
                wait_for_call_state(idle)
            machine.sleep(3)
            return states

        machine.succeed("systemctl stop puppetroid-calls")
        states = {number: stays_up(number) for number in ("5550777", "+15550777")}
        print(f"what Telecom has 1 s after a dial that no client asked for: {states}")
        kept = bool({"DIALING", "ACTIVE"} & set(states["+15550777"]))
        machine.succeed("systemctl start puppetroid-calls")
        machine.wait_for_open_port(7443)
        started_anew = "_SYSTEMD_INVOCATION_ID=$(systemctl show -p InvocationID --value puppetroid-calls)"
        machine.wait_until_succeeds(f"journalctl {started_anew} -o cat | grep -q 'the owner tells of calls'", timeout=60)
        asked = len([r for r in records() if r.get("op") == "call.dial"])
        spoken = len(machine.succeed("journalctl -u helper -o cat | grep '^voice ' || true").splitlines())
        machine.succeed(
            "systemd-run --collect --unit=dialers -p DynamicUser=yes -p StandardOutput=file:/run/dialers.txt"
            " -E CALLS_URL=http://127.0.0.1:7443 -E 'FIRST=${token}' -E 'SECOND=${secondToken}' -E 'NUMBER=15550666' ${dialers}"
        )
        machine.wait_until_succeeds("grep -q became /run/dialers.txt || ! systemctl is-active dialers", timeout=120)
        if kept:
            machine.wait_until_succeeds("grep -q closed /run/dialers.txt || ! systemctl is-active dialers", timeout=120)
            assert telecom_calls() == ["ACTIVE"] and call_state() == off_hook, telecom_calls()
        machine.succeed("touch /run/dialers-end")
        machine.wait_until_succeeds("grep -q to_dialing /run/dialers.txt || ! systemctl is-active dialers", timeout=240)
        wait_for_call_state(idle)
        printed = machine.succeed("cat /run/dialers.txt")
        print(printed)
        first, became, *taken, timed = [json.loads(line) for line in printed.splitlines() if line.startswith("{\"")]
        dials = [dial for _, dial in first["dials"]]
        assert [status for status, _ in first["dials"]] == [200] * 3 and dials[0] == dials[1] == dials[2], first
        assert (dials[0]["state"], dials[0]["call"], dials[0]["number"]) == ("placed", first["dialing"]["id"], "${called}"), first
        assert (first["dialing"]["state"], first["dialing"]["held_by"], first["others"]) == ("dialing", "you", "another"), first
        sent = [r for r in records() if r.get("op") == "call.dial"][asked:]
        assert [(r["ref"], r["result"]) for r in sent] == [("client:first", "executed")] * (1 + ${toString rounds}), sent
        call = recorded(first["dialing"]["id"])
        assert (call[0]["event"], call[-1]["event"]) == ("dialed", "ended"), call
        print(f"the dialed call became {became['became']['state']} after {became['after']} s, why {became['became']['why']}")
        assert (became["became"]["state"] == "active") == kept, (became, states)
        if kept:
            hand_over, over = taken
            assert (hand_over["closed"], hand_over["end"]) == ([4005, "taken"], [409, "not_held"]), hand_over
            assert over["ended"]["why"] == "client", over
            assert [r["event"] for r in call] == ["dialed", "answered", "ended"], call
            voices = [line.split()[1] for line in machine.succeed("journalctl -u helper -o cat | grep '^voice '").splitlines()][spoken:]
            assert voices == ["1111", "2222"], voices
            lines = machine.succeed(f"journalctl -u puppetroid-calls -o cat | grep 'call {first['dialing']['id']} audio: opened'")
            print(lines)
            assert float(lines.split("the client sent ")[1].split()[0]) > 0, lines
        else:
            print("the emulator ends a call to a number with a + before it is picked up, also when no client asked for it, so no client took the dialed call")
        for unit in ("puppetroid", "puppetroid-calls"):
            assert "5550666" not in machine.succeed(f"journalctl -u {unit} -o cat"), unit
        api, owner = timed["to_dialing"], to_dialing
        for name, took in (("POST /v1/dials to the dialing event of the API", api), ("call.dial to dialing at the owner, earlier in this run", owner)):
            shown = ", ".join(f"{t:.3f}" for t in took)
            print(f"{name}: median {statistics.median(took):.3f} s of {len(took)} ({shown})")
        print(f"the API adds {statistics.median(api) - statistics.median(owner):.3f} s between the two medians")
        assert max(api) <= 2, api
        helper(100000)

    with subtest("without calls the owner takes the dialer role away, and Android takes the SMS permissions"):
        machine.succeed("/run/booted-system/specialisation/off/bin/switch-to-configuration test")
        machine.wait_until_succeeds(f"{owned} shell {holders} | grep -qx com.android.dialer", timeout=180)
        machine.wait_until_succeeds(f"jq -e '.findings == []' {status}", timeout=180)
        assert int(machine.succeed(f"{owned} shell \"{sms}\" || true")) == 0
  '';
}
