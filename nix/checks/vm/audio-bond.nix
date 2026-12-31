{
  testers,
  callPackage,
  writers,
  module,
  companion-test,
  puppetroid-adapter,
}:
let
  emulator = callPackage ./emulator.nix { };

  callsAdapter = writers.writePython3Bin "calls-adapter" { libraries = [ puppetroid-adapter ]; } (
    builtins.readFile ./helpers/calls-adapter.py
  );

  radio = writers.writePython3Bin "audio-radio" {
    libraries = ps: [ ps.bumble ];
  } (builtins.readFile ./helpers/audio-radio.py);
in
testers.runNixOSTest {
  name = "puppetroid-audio-bond";

  nodes.machine =
    { lib, pkgs, ... }:
    {
      imports = [
        emulator.phone
        emulator.owner
        emulator.signing.node
        module
      ];

      # BlueZ and BlueALSA answer nobody while they sync their files, and a busy builder can hold a sync for seconds.
      virtualisation.fileSystems = lib.genAttrs [ "/var/lib/bluetooth" "/var/lib/bluealsa" ] (_: {
        fsType = "tmpfs";
        options = [ "mode=700" ];
      });
      boot.kernelModules = [ "hci_vhci" ];

      puppetroid = {
        interval = 5;
        audit.hashKeyFile = "/etc/puppetroid-test/audit-key";
        adapters.agent = {
          device = "phone";
          user = "calls-adapter";
          claims = [ "calls" ];
        };
        devices.phone = {
          serialFile = "/etc/puppetroid-test/serial-phone";
          calls = true;
          audioLink.enable = true;
        };
      };

      users.users.calls-adapter = {
        isSystemUser = true;
        group = "calls-adapter";
      };
      users.groups.calls-adapter = { };

      systemd.services.puppetroid-audio.wantedBy = lib.mkForce [ ];
      systemd.services.radio = {
        environment.XDG_RUNTIME_DIR = "/run/emulator";
        serviceConfig.ExecStart = lib.getExe radio;
      };

      environment.etc."puppetroid-test/audit-key".text = "a test hash key";

      environment.systemPackages = [
        pkgs.android-tools
        pkgs.jq
        pkgs.bluez
        callsAdapter
      ];

      systemd.services.emulator = {
        environment = {
          XDG_RUNTIME_DIR = "/run/emulator";
          HOME = "/var/lib/emulator";
        };
        serviceConfig.RuntimeDirectory = "emulator";
        script = lib.mkBefore ": > $HOME/.emulator_console_auth_token";
      };
    };

  testScript = ''
    import json
    import shlex

    adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
    status = "/var/lib/puppetroid/phone/status.json"
    ledger = "/var/lib/puppetroid/audit/metadata-*.jsonl"

    def check_phone_bond():
        rows = machine.succeed(
            f"{adb} shell dumpsys bluetooth_manager | sed -n '/Bonded devices:/,/^$/p; /^Metadata:/,/^$/p'"
        )
        devices, metadata = rows.split("Metadata:")
        assert [row.split()[0] for row in devices.strip().splitlines()[1:]] == [host], devices
        assert "[BR/EDR]" in devices, devices
        masked = "XX:XX:XX:XX" + host[-6:]
        policy, = [row for row in metadata.splitlines() if row.strip().startswith(masked + " ")]
        assert "|PBAP=-1|" in policy and "|MAP=-1|" in policy, policy

    def ready():
        machine.wait_until_succeeds(
            f"""jq -se 'map(select(.kind == "audio_link" and (.event | IN("ready", "lost", "down")))) | last | .event == "ready"' {ledger}""",
            timeout=30,
        )

    def bonded(count):
        paired = ["started", ["up", None], "bonded"]
        expected = paired + [["down", "no bond"], *paired] * (count - 1)
        history = machine.wait_until_succeeds(
            f"""jq -sce --argjson expected '{json.dumps(expected)}' '[.[] |
                if .kind == "pairing" then .outcome
                elif .kind == "audio_link" and (.event | IN("up", "down")) then [.event, .why]
                else empty end] | select(. == $expected or . != $expected[:length])' {ledger}""",
            timeout=180,
        )
        assert json.loads(history) == expected, history
        ready()
        machine.wait_until_succeeds(f"jq -e '.findings == []' {status}", timeout=60)
        check_phone_bond()
        peers = machine.succeed("bluetoothctl devices Bonded")
        assert [row.split()[1] for row in peers.splitlines()] == [phone], peers
        controller = machine.succeed("bluetoothctl show")
        assert "Pairable: no" in controller and "Discoverable: no" in controller, controller

    machine.wait_for_unit("multi-user.target")
    ${emulator.boot}
    machine.succeed("systemctl start radio.service")
    machine.wait_until_succeeds("bluetoothctl show | grep '^Controller '", timeout=30)
    host = machine.succeed("bluetoothctl show").split()[1]
    ${emulator.signing.script}
    machine.succeed("systemctl start puppetroid puppetroid-audio")
    machine.wait_until_succeeds(f"{adb} shell svc power stayon true")
    machine.succeed(f"{adb} shell wm dismiss-keyguard")
    phone = machine.succeed(f"{adb} shell settings get secure bluetooth_address").strip()

    with subtest("the owner pairs only the host beside a similarly named device"):
        bonded(1)

    with subtest("the owner pairs again in Korean when only the host loses its bond"):
        machine.succeed(f"{adb} shell cmd locale set-app-locales com.android.settings --user 0 --locales ko-KR")
        locales = machine.succeed(f"{adb} shell cmd locale get-app-locales com.android.settings --user 0")
        assert "[ko-KR]" in locales, locales
        machine.succeed(f"bluetoothctl remove {phone}")
        check_phone_bond()
        bonded(2)

    telecom = f"{adb} shell dumpsys telecom"
    ring = f"{adb} emu gsm call 5550111"
    app = f"{adb} shell am start -n puppetroid.testapp/.Voip --es do"

    def route(expected):
        machine.wait_until_succeeds(
            f"{telecom} | grep -E 'Call id=TC@[0-9]+, state=ACTIVE' && "
            f"{telecom} | grep 'Current state: Active{expected}Route'",
            timeout=30,
        )

    def records():
        rows = machine.succeed(f"jq -c 'select(.kind == \"call\" or .kind == \"audio_link\")' {ledger}")
        return [json.loads(row) for row in rows.splitlines()]

    with subtest("both links are up while nobody calls"):
        machine.sleep(15)
        ready()
        links = machine.succeed(f"jq -c 'select(.kind == \"link\") | .event' {ledger}").split()
        assert links == ['"up"'], links

    with subtest("a call that no adapter placed is told without a request and ends after 10 s, and the link stays up"):
        steps = [["expect", "dialing"], ["expect", "dialedactive"], ["expect", "dialedended"]]
        machine.succeed(
            "systemd-run --unit=unplaced -p User=calls-adapter -p StandardOutput=file:/run/unplaced"
            f" calls-adapter {shlex.quote(json.dumps(steps))}"
        )
        machine.wait_until_succeeds("grep -q call.subscribe /run/unplaced", timeout=30)
        before = len(records())
        machine.succeed(f"{adb} shell am start -a android.intent.action.CALL -d tel:5550333")
        machine.wait_until_succeeds(f"{telecom} | grep -E 'Call id=TC@[0-9]+, state=ACTIVE'", timeout=30)
        machine.wait_until_succeeds(f"jq -se 'map(select(.kind == \"call\")) | last | .event == \"ended\"' {ledger}", timeout=30)
        machine.succeed("bluetoothctl show | grep 'Powered: yes'")
        new = records()[before:]
        for one in new:
            print("measured:", {key: one[key] for key in ("time", "kind", "event", "why", "ms", "audio_in") if key in one})
        assert not [one for one in new if one["event"] in ("lost", "down")], new
        began, picked_up, over = [one for one in new if one["kind"] == "call"]
        assert (began["event"], picked_up["event"], over["event"], over["why"]) == ("dialed", "answered", "ended", "unattended"), new
        assert not [one for one in (began, picked_up, over) if "peer" in one], new
        assert 9000 <= over["ms"] <= 20000 and over.get("audio_in", 0) == 0, over
        machine.wait_until_succeeds("grep -q dialedended /run/unplaced", timeout=30)
        told = [json.loads(line) for line in machine.succeed("grep '\"event\"' /run/unplaced").splitlines()]
        assert [one["request"] for one in told] == [None] * 3 and told[-1]["why"] == "unattended", told
        machine.wait_until_succeeds(f"{telecom} | grep 'Current state: Quiescent'", timeout=30)
        ready()

    with subtest("an adapter answers five calls through the link that is up"):
        steps = [["expect", "ringing"], ["answer"], ["expect", "active"], ["end"], ["expect", "ended"]] * 5
        machine.succeed(
            "systemd-run --unit=answers -p User=calls-adapter -p StandardOutput=file:/run/answers"
            f" calls-adapter {shlex.quote(json.dumps(steps))}"
        )
        machine.wait_until_succeeds("grep -q call.subscribe /run/answers", timeout=30)
        for count in range(1, 6):
            machine.succeed(ring)
            machine.wait_until_succeeds(f"[ $(grep -c '\"event\": \"ended\"' /run/answers) = {count} ]", timeout=60)
            machine.wait_until_succeeds(f"{telecom} | grep 'Current state: Quiescent'", timeout=30)
            machine.sleep(2)
        answers = [json.loads(line) for line in machine.succeed("grep call.answer /run/answers").splitlines()]
        assert [one["outcome"] for one in answers] == ["executed"] * 5, answers
        print("measured: seconds from call.answer to executed", [round(one["time"] - one["sent"], 2) for one in answers])

    with subtest("the adapter answers through the bonded host"):
        machine.succeed(f"{adb} install ${companion-test}")
        steps = [["expect", "ringing"], ["answer"], ["expect", "active"], ["listen"], ["expect", "ended"]]
        machine.succeed(
            "systemd-run --unit=agent -p User=calls-adapter -p StandardOutput=file:/run/calls"
            f" calls-adapter {shlex.quote(json.dumps(steps))}"
        )
        machine.wait_until_succeeds("grep -q call.subscribe /run/calls", timeout=30)
        machine.succeed(ring)
        machine.wait_until_succeeds("grep -q executed /run/calls", timeout=40)
        machine.wait_until_succeeds("grep -q call.audio /run/calls", timeout=30)
        route("Bluetooth")

    with subtest("the call is on hold during an app call, and has its audio on the host again after it"):
        machine.succeed(f"{app} ring")
        machine.wait_until_succeeds(f"{telecom} | grep 'TC@.*state=RINGING'", timeout=30)
        machine.succeed(f"{app} answer")
        machine.wait_until_succeeds(
            f"{adb} shell dumpsys audio | grep 'Actual mode = MODE_IN_COMMUNICATION'", timeout=30
        )
        machine.wait_until_succeeds(f"{telecom} | grep 'TC@.*state=ON_HOLD'", timeout=30)
        route("Speaker")
        machine.succeed(f"{app} end")
        route("Bluetooth")
        machine.succeed(f"{adb} emu gsm cancel 5550111")
        ended = machine.wait_until_succeeds("jq -ce 'select(.event == \"ended\")' /run/calls", timeout=30)
        assert json.loads(ended)["why"] == "remote", ended
  '';
}
