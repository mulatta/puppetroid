{
  testers,
  android-tools,
  callPackage,
  lib,
  python3,
  runCommand,
  sbc,
  sox,
  writers,
  module,
  puppetroid,
  puppetroid-adapter,
  part,
}:
let
  btvirt = callPackage ./btvirt { };
  together = callPackage ./together.nix { };

  flakeIgnore = [
    "E203"
    "E501"
    "W503"
  ];

  fakePhone = writers.writePython3Bin "fake-phone" {
    libraries = ps: [ ps.bumble ];
    inherit flakeIgnore;
  } (builtins.readFile ./helpers/fake-phone.py);

  audioOwner = writers.writePython3Bin "audio-owner" { inherit flakeIgnore; } (
    builtins.readFile ./helpers/audio-owner.py
  );

  toneAdapter = writers.writePython3Bin "tone-adapter" {
    libraries = [ puppetroid-adapter ];
    inherit flakeIgnore;
  } (builtins.readFile ./helpers/tone-adapter.py);

  ask = writers.writePython3Bin "ask" { } (builtins.readFile ./helpers/ask.py);

  # busctl cannot leave the interface out of a call, and a rule that names one does not match such a call.
  namelessCall = writers.writePython3Bin "nameless-call" {
    libraries = [ python3.pkgs.dbus-fast ];
  } (builtins.readFile ./helpers/nameless-call.py);

  listener = writers.writePython3Bin "listener" {
    libraries = [ python3.pkgs.dbus-fast ];
    inherit flakeIgnore;
  } (builtins.readFile ./helpers/listener.py);

  bluetoothSocket = writers.writePython3Bin "bluetooth-socket" { inherit flakeIgnore; } (
    builtins.readFile ./helpers/bluetooth-socket.py
  );

  voices =
    runCommand "voices"
      {
        nativeBuildInputs = [
          sbc
          sox
        ];
      }
      ''
        mkdir $out
        sox -n -r 16000 -c 1 -b 16 -e signed wide.au synth 7.5 sine 1000 vol 0.4
        sbcenc --msbc wide.au > $out/MSBC
        sox -n -r 8000 -c 1 -b 16 -e signed -t raw $out/CVSD synth 7.5 sine 1000 vol 0.4
      '';

  phone = name: {
    after = [ "btvirt.service" ];
    environment.VOICES = "${voices}";
    serviceConfig = {
      ExecStart = "${fakePhone}/bin/fake-phone ${name} unix-client:/run/btvirt/bt-server-bredrle";
      RuntimeDirectory = name;
      StateDirectory = name;
      Restart = "on-failure";
      RestartSec = 1;
    };
  };

  imports = ''
    import json
    import time

    ${builtins.readFile ./helpers/audio-check.py}
  '';

  common = ''
    COMMANDS = {"+BRSF", "+BAC", "+CIND", "+CMER", "+VGM", "+VGS", "+XAPL", "+IPHONEACCEV", "+BCC", "+BCS"}


    def ask(socket, *op):
        reply = json.loads(host.succeed(f"ask {socket} '{json.dumps(op)}'", timeout=60))
        assert "error" not in reply, (op, reply)
        return reply["ok"]


    def phone(*op):
        return ask("/run/phone/ask.sock", *op)


    def stranger(*op):
        return ask("/run/stranger/ask.sock", *op)


    def owner(*op):
        return ask("/run/puppetroid/ask.sock", *op)


    def link():
        return owner("link") or {"state": None, "why": None, "passkey": None, "bonded": False}


    def now():
        return float(host.succeed("cut -d' ' -f1 /proc/uptime"))


    def until(what, holds, timeout=40):
        end = time.monotonic() + timeout
        while not (got := holds()):
            assert time.monotonic() < end, (f"never: {what}", host.execute("ask /run/puppetroid/ask.sock '[\"link\"]'")[1])
            time.sleep(0.05)
        return got


    def reaches(state, timeout=40):
        until(state, lambda: link()["state"] == state, timeout)


    def first(source, what, since):
        found = [e["t"] - since for e in source("events") if e["what"] == what and e["t"] > since]
        return round(found[0], 2) if found else None


    def after(source, what, since, timeout=60):
        return until(what, lambda: first(source, what, since), timeout)


    def read(path):
        host.copy_from_machine(path)
        return (host.out_dir / path.rsplit("/", 1)[-1]).read_bytes()


    def show(what, *measured):
        print("measured:", what, *measured)


    def dialog(one):
        return until("a dialog", lambda: one("screen"))


    def pair(answer="confirm", tap=True):
        until("nobody connected", lambda: not phone("state")["connected"])
        assert owner("pair", 120)
        until("the window", lambda: "Pairable: yes" in host.succeed("bluetoothctl show"))
        phone("pair", address)
        shown = dialog(phone)
        told = until("a passkey", lambda: link()["passkey"])
        owner(answer, told)
        phone("tap", tap)
        return shown == told


    def closed():
        said = host.succeed("bluetoothctl show")
        return "Pairable: no" in said and "Discoverable: no" in said


    def powered():
        return "Powered: yes" in host.succeed("bluetoothctl show")


    def link_was(state, since, timeout=40):
        def found():
            return [e["t"] - since for e in owner("events") if e["what"] == "link" and e["state"] == state and e["t"] > since]
        return round(until(f"{state} after {since}", found, timeout)[0], 2)


    def refusals():
        return int(host.execute("journalctl -u puppetroid-audio -o cat | grep -c 'a connection was refused'")[1])


    def power(on):
        host.succeed(f"busctl set-property org.bluez /org/bluez/hci0 org.bluez.Adapter1 Powered b {on}")


    def bonds():
        return len(host.succeed("bluetoothctl devices Bonded").split("Device")) - 1


    def idle():
        owner("want", "up")
        reaches("idle")


    def down():
        owner("want", "down")
        reaches("down")


    def call(codec="MSBC", seconds=2.0, cold=False):
        down() if cold else idle()
        before = now()
        owner("ring", codec)
        after(phone, "sco", before)
        reaches("carrying")
        time.sleep(seconds)
        return now()


    def dial(kind):
        kinds = {"rfcomm": ("SOCK_STREAM, 3", 1), "l2cap": ("SOCK_SEQPACKET, 0", 3)}
        socket, port = kinds[kind]
        code = f"import socket; s = socket.socket(31, socket.{socket}); s.connect((\"00:AA:01:01:00:42\", {port})); print(\"connected\")"
        return host.execute(f"setpriv --reuid other --clear-groups python3 -c '{code}' 2>&1", timeout=60)[1].strip().splitlines()[-1]


    def nobody_dials():
        said = {kind: dial(kind) for kind in ("rfcomm", "l2cap")}
        assert all("No route to host" in line for line in said.values()), said
        assert not powered()


    def sneak():
        host.execute(f"ask /run/stranger/ask.sock '[\"sneak\", \"{address}\"]'", timeout=60)


    def hang_up():
        owner("hang_up")
        until("the end of the audio", lambda: not phone("state")["sco"])


    host.wait_until_succeeds("systemctl is-active puppetroid-audio.service")
    host.wait_until_succeeds("systemctl is-active puppetroid-bluealsa.service")
    host.wait_for_unit("tone.service")
    host.wait_for_file("/run/phone/ask.sock")
    reaches("unbonded")
    address = host.succeed("bluetoothctl show | awk '/^Controller/{print $2}'").strip()
    device = "/org/bluez/hci0/dev_00_AA_01_01_00_42"
    rfcomm = "/org/bluealsa/hci0/dev_00_AA_01_01_00_42/rfcomm"
  '';

  policy = ''
    with subtest("only the helper reaches the parts that it needs"):
        def bus(user, *what):
            return host.execute(f"setpriv --reuid {user} --clear-groups busctl call {' '.join(what)} 2>&1")[1]
        objects = "org.freedesktop.DBus.ObjectManager GetManagedObjects"
        profile = "org.bluez /org/bluez org.bluez.ProfileManager1 RegisterProfile osa{sv} /x 0000111e-0000-1000-8000-00805f9b34fb 0"
        for user in ("other", "agent", "puppetroid"):
            for what in (f"org.bluez / {objects}", f"org.bluealsa /org/bluealsa {objects}", profile):
                assert "Access denied" in bus(user, what), (user, what)
        for user in ("other", "agent", "puppetroid", "puppetroid-audio", "puppetroid-bluealsa", "root"):
            assert "Access denied" in bus(user, f"org.bluealsa {rfcomm} org.bluealsa.RFCOMM1 Open"), user
            said = host.succeed(f"setpriv --reuid {user} --clear-groups nameless-call org.bluealsa {rfcomm} Open")
            assert said.startswith("org.freedesktop.DBus.Error.AccessDenied"), (user, said)
        assert "Access denied" in bus("puppetroid-audio", profile)
        for what in (f"org.bluez / {objects}", f"org.bluealsa /org/bluealsa {objects}"):
            assert "Access denied" not in bus("puppetroid-audio", what), what
        assert "Access denied" in bus("root", f"org.bluealsa /org/bluealsa {objects}")
        assert "Access denied" not in bus("root", f"org.bluez / {objects}")

    with subtest("only the helper hears both parts, and a user of the host hears none"):
        down()
        users = ("other", "agent", "puppetroid", "root", "puppetroid-bluealsa", "puppetroid-audio")
        for user in users:
            for name in ("bluez", "bluealsa"):
                host.succeed(f"systemd-run --unit hears-{user}-{name} -p User={user} listener org.{name}")
                host.wait_until_succeeds(f"journalctl -u hears-{user}-{name} -o cat | grep -x listening")
        call()
        hang_up()
        down()
        time.sleep(1)
        heard = {
            user: [int(host.execute(f"journalctl -u hears-{user}-{name} -o cat | grep -c '^org.{name} '")[1]) > 0 for name in ("bluez", "bluealsa")]
            for user in users
        }
        host.succeed("systemctl stop 'hears-*'")
        assert heard == {
            "other": [False, False],
            "agent": [False, False],
            "puppetroid": [False, False],
            "root": [True, False],
            "puppetroid-bluealsa": [True, False],
            "puppetroid-audio": [True, True],
        }, heard
        idle()
  '';

  scripts.classic = ''
    assert pair()
    reaches("down")
    assert owner("observe")
    idle()
    ${policy}
    call()
    hang_up()
  '';

  scripts.calls = ''
    with subtest("the host is hidden until the owner asks for a pairing"):
        assert closed() and not powered()
        assert "Alias: a test host" in host.succeed("bluetoothctl show")

    with subtest("passkeys that differ bond nobody"):
        host.succeed("touch /run/btvirt/man-in-the-middle")
        assert not pair("refuse")
        reaches("unbonded")
        assert link()["why"] == "the owner refused the passkey", link()
        until("a closed window", closed)
        host.succeed("rm /run/btvirt/man-in-the-middle")
        until("nobody connected", lambda: not phone("state")["connected"])
        assert first(phone, "paired", 0) is None
        assert (bonds(), phone("state")["bonds"]) == (0, 0)

    with subtest("a no on the phone bonds nobody"):
        assert pair(tap=False)
        reaches("unbonded")
        until("a closed window", closed)
        assert (bonds(), phone("state")["bonds"]) == (0, 0)

    with subtest("a yes that comes after a cancel does not bond a stranger"):
        host.succeed("systemctl start stranger")
        host.wait_for_file("/run/stranger/ask.sock")
        until("nobody connected", lambda: not phone("state")["connected"])
        owner("pair", 120)
        until("the window", lambda: "Pairable: yes" in host.succeed("bluetoothctl show"))
        phone("pair", address)
        dialog(phone)
        meant = until("a passkey", lambda: link()["passkey"])
        phone("leave")
        reaches("unbonded")
        until("a closed window", closed)
        owner("pair", 120)
        until("the window", lambda: "Pairable: yes" in host.succeed("bluetoothctl show"))
        stranger("pair", address)
        dialog(stranger)
        assert until("a passkey", lambda: link()["passkey"]) != meant
        owner("confirm", meant)
        stranger("tap", True)
        time.sleep(3)
        assert (bonds(), stranger("state")["bonds"]) == (0, 0)
        owner("refuse", link()["passkey"])
        reaches("unbonded")

    with subtest("a stranger who is bonded without a question goes, and the phone takes the same window"):
        until("nobody connected", lambda: not stranger("state")["connected"])
        until("nobody connected", lambda: not phone("state")["connected"])
        since = now()
        owner("pair", 120)
        until("the window", lambda: "Pairable: yes" in host.succeed("bluetoothctl show"))
        sneak()
        host.wait_until_succeeds("journalctl -u puppetroid-audio -o cat | grep 'a bond that the owner did not confirm is removed'", timeout=30)
        until("no bond", lambda: bonds() == 0)
        assert (link()["state"], link()["bonded"]) == ("pairing", False), link()
        assert not [e for e in owner("events") if e["what"] == "link" and e["state"] == "down" and e["t"] > since]
        stranger("leave")

    with subtest("equal passkeys and two yes make a bond, and the phone stays alone"):
        phone("pair", address)
        shown = dialog(phone)
        told = until("a passkey", lambda: link()["passkey"])
        assert shown == told
        owner("confirm", told)
        phone("tap", True)
        reaches("down")
        until("a closed window", closed)
        until("two bonds", lambda: (bonds(), phone("state")["bonds"]) == (1, 1))
        assert link()["bonded"] and not powered()
        until("nobody connected", lambda: not phone("state")["connected"])

    with subtest("a phone that connects for calls in a pairing window gets no link"):
        until("nobody connected", lambda: not phone("state")["connected"])
        since = now()
        owner("pair", 120)
        until("the window", lambda: "Pairable: yes" in host.succeed("bluetoothctl show"))
        phone("barge_in", address)
        dialog(phone)
        owner("confirm", until("a passkey", lambda: link()["passkey"]))
        phone("tap", True)
        reaches("down")
        until("nobody connected", lambda: not phone("state")["connected"])
        time.sleep(1)
        print("what the phone saw:", [e for e in phone("events") if e["t"] > since])
        assert first(phone, "barged in", since) is None
        assert (bonds(), phone("state")["bonds"]) == (1, 1)

    with subtest("nobody reaches the host while the link is not wanted"):
        for one in (phone, stranger):
            name = "phone" if one is phone else "stranger"
            assert "error" in json.loads(host.succeed(f"ask /run/{name}/ask.sock '[\"connect\", \"{address}\"]'", timeout=60))
        assert link()["state"] == "down" and link()["passkey"] is None

    with subtest("the helper refuses a phone that connects by itself, also when root turned the radio on"):
        down()
        until("the radio is off", lambda: not powered())
        until("nobody connected", lambda: not phone("state")["connected"])
        before = refusals()
        power("true")
        since = now()
        host.succeed(f"ask /run/phone/ask.sock '[\"connect\", \"{address}\"]'", timeout=60)
        until("a refusal", lambda: refusals() > before)
        time.sleep(1)
        assert link()["state"] == "down"
        assert "hfphf" not in host.succeed("busctl tree org.bluealsa --list 2>&1 || true")
        power("false")

    with subtest("the link comes up without a call and is down for as long as an app has one"):
        assert owner("observe")
        idle()
        took = []
        for _ in range(8):
            down()
            until("the radio is off", lambda: not powered())
            until("nobody connected", lambda: not phone("state")["connected"])
            since = now()
            owner("want", "up")
            took.append(link_was("idle", since))
        show("seconds from up to idle", took)
        for _ in range(20):
            owner("want", "down")
            time.sleep(0.03)
            owner("want", "up")
            time.sleep(0.03)
        reaches("idle")
        assert "NRestarts=0" in host.succeed("systemctl show -p NRestarts puppetroid-audio")

    with subtest("a stranger gets no passkey while the link is up"):
        host.execute(f"ask /run/stranger/ask.sock '[\"pair\", \"{address}\"]'")
        time.sleep(2)
        assert stranger("screen") is None and link()["passkey"] is None
        assert bonds() == 1
        host.succeed("systemctl stop stranger")

    with subtest("the adapter waits for idle and the caller can still give up"):
        down()
        phone("deaf", True)
        since = now()
        owner("ring", "MSBC")
        reaches("handshake", 8)
        owner("hang_up")
        phone("deaf", False)
        reaches("idle")
        time.sleep(1)
        assert first(owner, "answered", since) is None

    with subtest("a call that rings while the link is up is answered at once"):
        for codec in ("MSBC", "CVSD"):
            idle()
            time.sleep(1)
            since = now()
            owner("ring", codec)
            answered = after(owner, "answered", since)
            show(codec, "seconds from ringing to answer", answered, "to SCO", after(phone, "sco", since), "to the first samples", link_was("carrying", since))
            assert answered < 0.5, answered
            hang_up()

    with subtest("a call that is answered as soon as the link is idle has its audio"):
        for codec in ("MSBC", "CVSD"):
            down()
            until("nobody connected", lambda: not phone("state")["connected"])
            since = now()
            owner("ring", codec)
            ready = link_was("idle", since)
            answered = after(owner, "answered", since)
            show(codec, "seconds from ringing to idle", ready, "to answer", answered, "to SCO", after(phone, "sco", since), "to the first samples", link_was("carrying", since))
            hang_up()

    with subtest("a tone crosses in each direction with each codec"):
        for codec, rate in (("MSBC", 16000), ("CVSD", 8000)):
            host.succeed("rm -f /run/tone/quiet")
            call(codec, 3)
            host.succeed("touch /run/tone/quiet")
            time.sleep(1)
            phone("heard", f"/tmp/{codec}")
            hang_up()
            hears(read("/run/tone/heard"), rate, 1000)
            packets = json.loads(read(f"/tmp/{codec}.json"))
            if codec == "MSBC":
                stream = read("/tmp/MSBC")
                starts = msbc_frames(stream)
                (host.out_dir / "frames").write_bytes(b"".join(stream[at : at + FRAME] for at in starts))
                host.copy_from_host(str(host.out_dir / "frames"), "/tmp/frames")
                host.succeed("LIBSBC=${lib.getLib sbc}/lib/libsbc.so python3 ${./helpers/msbc-decode.py} /tmp/frames /tmp/spoken")
                said, size = read("/tmp/spoken"), 240
                times = arrivals(packets, [at + FRAME for at in starts])
            else:
                said, size = read("/tmp/CVSD"), 60
                times = arrivals(packets, [at + size for at in range(0, len(read("/tmp/CVSD")), size)])
            quiet = float(read("/run/tone/silent"))
            loud = [t for t in times if t < quiet]
            hears(said[: len(loud) * size], rate, 440)
            show(codec, "ms from the adapter's silence to the phone's", round(1000 * (last_loud(said, size, times) - quiet), 1))

    with subtest("a call takes little of the processor"):
        units = ("puppetroid-audio", "puppetroid-bluealsa")
        def used():
            return [int(host.succeed(f"systemctl show -p CPUUsageNSec --value {unit}")) / 1e9 for unit in units]
        host.succeed("rm -f /run/tone/quiet")
        call(seconds=1)
        before, since, had = used(), now(), int(host.succeed("stat -c %s /run/tone/heard"))
        time.sleep(30)
        spent, took, got = used(), now() - since, int(host.succeed("stat -c %s /run/tone/heard")) - had
        hang_up()
        show("a call of", round(took, 2), "s:", round(got / 32000, 2), "s of audio, cpu seconds", dict(zip(units, (round(b - a, 2) for a, b in zip(before, spent)))))
        assert abs(got / 32000 - took) < 0.5, (got, took)
        host.fail("journalctl -u puppetroid-bluealsa -o cat | grep Missing")
        lost = sum(int(line.split()[0]) for line in host.succeed("journalctl -u puppetroid-audio -o cat").splitlines() if "came faster than they left" in line)
        show("chunks that a busy builder made late", lost, "of about", round(took * 50))
        assert lost < took * 50 / 100, lost

    with subtest("the link that the owner does not want goes in a call and the next call has it"):
        since = call()
        owner("want", "down")
        show("seconds from down to the end of SCO", after(phone, "sco gone", since))
        reaches("down")
        until("the radio is off", lambda: not powered())
        time.sleep(3)
        assert link()["state"] == "down"
        hang_up()
        since = now()
        call()
        hang_up()
        assert first(phone, "sco", since) is not None

    ${policy}
    with subtest("the helper opens no bluetooth socket, and no other user its socket"):
        for unit, families in (("puppetroid-audio", "AF_UNIX"), ("puppetroid-bluealsa", "AF_BLUETOOTH AF_UNIX")):
            got = host.succeed(f"systemctl show -p RestrictAddressFamilies --value {unit}").split()
            assert sorted(got) == families.split(), (unit, got)
            assert host.succeed(f"systemctl show -p CapabilityBoundingSet --value {unit}").strip() == ""
            pid = host.succeed(f"systemctl show -p MainPID --value {unit}").strip()
            assert f"CapEff:\t{0:016x}" in host.succeed(f"cat /proc/{pid}/status")
        tried = host.execute(
            "systemd-run --wait --pipe -q -p User=puppetroid-audio -p RestrictAddressFamilies=AF_UNIX"
            " python3 -c 'import socket; socket.socket(31, socket.SOCK_STREAM, 3)' 2>&1"
        )[1]
        assert "Address family not supported" in tried, tried
        host.succeed("python3 -c 'import socket; socket.socket(31, socket.SOCK_STREAM, 3)'")
        for user in ("other", "agent"):
            refused = host.fail(f"setpriv --reuid {user} --clear-groups ask /run/puppetroid/audio.sock x 2>&1")
            assert "Permission denied" in refused, refused

    with subtest("the sandbox of an adapter opens no bluetooth socket, through io_uring either"):
        def opened(*properties):
            unit = " ".join(f"-p {p}" for p in properties)
            return json.loads(host.succeed(f"systemd-run --wait --pipe -q -p User=other {unit} bluetooth-socket"))
        assert opened("RestrictAddressFamilies=AF_UNIX") == {"socket": "Address family not supported by protocol", "io_uring": "opened"}
        assert opened("PrivateNetwork=yes") == dict.fromkeys(("socket", "io_uring"), "Address family not supported by protocol")
        host.succeed("systemctl start sandboxed")
        tried = json.loads(host.succeed("journalctl -u sandboxed -o cat | grep '^{'"))
        assert tried == {"socket": "Address family not supported by protocol", "io_uring": "Operation not permitted"}, tried

    with subtest("a local user reaches the phone below BlueZ only while the link is up"):
        down()
        until("the radio is off", lambda: not powered())
        nobody_dials()
        idle()
        show("a local user who dials while the link is up:", {kind: dial(kind) for kind in ("rfcomm", "l2cap")})

    with subtest("a second helper is turned away and changes nothing"):
        idle()
        started = host.succeed("systemctl show -p MainPID --value puppetroid-audio")
        said = host.fail("setpriv --reuid puppetroid-audio --clear-groups ask /run/puppetroid/audio.sock x 2>&1")
        assert "Connection reset by peer" in said, said
        assert started == host.succeed("systemctl show -p MainPID --value puppetroid-audio")
        call()
        hang_up()

    with subtest("without the wideband codec a call has 8000 samples a second"):
        host.succeed("/run/current-system/specialisation/narrow/bin/switch-to-configuration test")
        idle()
        said = "\n".join(phone("said")).rpartition("AT+BRSF")[2]
        assert "AT+BAC" not in said, said
        call("CVSD")
        hang_up()

    with subtest("the phone heard no command but those of the handshake"):
        said = phone("said")
        print("the phone heard", sorted(set(said)))
        assert {line.removeprefix("AT").split("=")[0].rstrip("?") for line in said} <= COMMANDS, said

    with subtest("no address and no passkey is in the journal of a part"):
        host.fail("journalctl -u puppetroid -u puppetroid-audio -u puppetroid-bluealsa -o cat | grep -v '^{' | grep -iE '([0-9a-f]{2}[:_]){5}|[0-9]{6}'")
  '';

  bonded = ''
    PARTS = ("puppetroid-audio", "puppetroid-bluealsa", "bluetooth")

    def unit(what, *units):
        return host.succeed(f"systemctl show -p {what} --value {' '.join(units)}").split()

    def no_setting_was_refused():
        said = host.succeed("journalctl -b -u puppetroid-audio -o cat").splitlines()
        refused = [line for line in said if "refused Set" in line or "BlueZ does not let" in line]
        assert not refused, refused

    assert pair()
    reaches("down")
    assert owner("observe")
  '';

  searches = ''
    def forgetful_phone():
        host.succeed("systemctl stop phone && rm -r /var/lib/phone && systemctl start phone")
        host.wait_for_file("/run/phone/ask.sock")

    def fresh_bond():
        owner("want", "down")
        forgetful_phone()
        assert pair()
        reaches("down")
        until("the radio is off", lambda: not powered())
        until("nobody connected", lambda: not phone("state")["connected"])

    def lose_the_phone_in_a_search(of_a_wish=False):
        fresh_bond()
        phone("lag", 3)
        if of_a_wish:
            owner("want", "up")
        else:
            power("true")
            host.execute(f"ask /run/phone/ask.sock '[\"connect\", \"{address}\"]' >/dev/null 2>&1 &")
        until("a connection", lambda: phone("state")["connected"])
        time.sleep(1)
        host.succeed("systemctl kill -s STOP bluetooth")
        phone("leave")
        owner("want", "down")
        time.sleep(0.2)
        host.succeed("hciconfig hci0 down", "systemctl kill -s CONT bluetooth")
        reaches("down")
        until("the radio is off", lambda: not powered())
        phone("lag", 0)

    def wish():
        bluez, since = unit("MainPID", "bluetooth"), now()
        owner("want", "up")
        took = link_was("idle", since)
        return took, bluez != unit("MainPID", "bluetooth")
  '';

  parts.faults.endings = ''
    ${bonded}

    def back(what, since):
        owner("want", "up")
        reaches("idle", 90)
        show(what, "| SCO closed after", first(phone, "sco gone", since), "| the call ended after", first(owner, "ended by the owner", since), "| the profile was back after", first(phone, "profile", since))

    with subtest("the link drops in a call"):
        since = call()
        phone("leave")
        after(owner, "ended by the owner", since)
        back("a dropped link", since)

    for part in ("puppetroid-audio", "puppetroid-bluealsa", "bluetooth"):
        for signal in ("KILL", "STOP"):
            with subtest(f"{part} gets {signal} in a call"):
                since = call()
                host.succeed(f"systemctl kill -s {signal} {part}")
                after(owner, "ended by the owner", since)
                back(f"{part} {signal}", since)
                call()
                hang_up()

    with subtest("BlueALSA takes no samples in a call"):
        since = call()
        pid = host.succeed("systemctl show -p MainPID --value puppetroid-bluealsa").strip()
        host.succeed(f"systemd-run --unit freeze python3 ${./helpers/freeze-thread.py} {pid} ba-sco-enc")
        after(owner, "ended by the owner", since)
        host.succeed("journalctl -u puppetroid-audio -o cat | grep 'BlueALSA takes no samples'")
        back("a stuck encoder", since)
        call()
        hang_up()

    with subtest("the owner restarts"):
        since = now()
        host.succeed("systemctl restart puppetroid")
        host.succeed("systemctl restart tone")
        show("an owner that starts again: seconds to idle", link_was("idle", since))
        call()
        hang_up()

    with subtest("the radio goes off with the owner, and nobody dials"):
        idle()
        since = now()
        host.succeed("systemctl stop puppetroid")
        until("the radio is off", lambda: not powered(), 5)
        show("seconds from the end of the owner to the end of the connection", after(phone, "disconnected", since))
        for _ in range(5):
            nobody_dials()
            time.sleep(5)

    with subtest("a helper turns the radio off before it waits for the owner"):
        host.succeed("systemctl stop puppetroid-audio")
        power("true")
        host.succeed("systemctl start --no-block puppetroid-audio")
        until("the radio is off", lambda: not powered(), 5)
        nobody_dials()
        host.succeed("systemctl start puppetroid")
        reaches("idle")
        host.succeed("systemctl restart tone")

    with subtest("the radio goes off with a helper that is killed"):
        idle()
        host.succeed("systemctl kill -s STOP puppetroid-audio")
        owner("want", "down")
        assert powered()
        host.succeed("systemctl kill -s KILL puppetroid-audio")
        until("the radio is off", lambda: not powered(), 5)
        nobody_dials()
        reaches("down")
        nobody_dials()

    with subtest("the radio goes off with a helper that is stopped"):
        idle()
        host.succeed("systemctl stop puppetroid-audio")
        nobody_dials()
        host.succeed("systemctl start puppetroid-audio")

    for ends in ("kill -s STOP bluetooth", "kill -s KILL bluetooth", "stop bluetooth"):
        with subtest(f"the helper stops and the radio goes off after systemctl {ends}"):
            idle()
            host.succeed(f"systemctl {ends}")
            since = now()
            host.succeed("systemctl stop puppetroid-audio")
            show("seconds that the stop of the helper took", round(now() - since, 2))
            assert now() - since < 7
            if ends == "stop bluetooth":
                host.succeed("systemctl start bluetooth")
            until("BlueZ", lambda: host.execute("timeout 1 bluetoothctl show | grep Powered")[0] == 0)
            nobody_dials()
            host.succeed("systemctl start puppetroid-audio")

    no_setting_was_refused()
  '';

  parts.faults.searches = ''
    ${bonded}
    ${searches}
    for codec in ("CVSD", "MSBC"):
        with subtest(f"the owner hangs in a call with {codec}"):
            since = call(codec)
            host.succeed("systemctl kill -s STOP puppetroid")
            time.sleep(10)
            closed_after = first(phone, "sco gone", since)
            on = powered()
            host.succeed("systemctl kill -s CONT puppetroid")
            show(codec, "seconds from an owner that hangs to the end of SCO", closed_after)
            assert closed_after is not None and closed_after < 10.5 and not on, (closed_after, on)
            host.fail("journalctl -u puppetroid-audio -o cat | grep Traceback")
            reaches("idle")
            host.succeed("systemctl restart puppetroid")
            reaches("idle")
            host.succeed("systemctl restart tone")

    with subtest("a window closes with the helper"):
        assert owner("pair", 120)
        until("the window", lambda: "Discoverable: yes" in host.succeed("bluetoothctl show"))
        host.succeed("systemctl stop puppetroid-audio")
        assert closed()
        nobody_dials()
        host.succeed("systemctl start puppetroid-audio")

    with subtest("a helper that starts again closes the window at once"):
        reaches("unbonded")
        owner("pair", 120)
        until("the window", lambda: "Discoverable: yes" in host.succeed("bluetoothctl show"))
        host.succeed("systemctl kill -s KILL puppetroid-audio")
        until("a closed window", closed, 20)
        reaches("unbonded")

    with subtest("a host that lost its bond has none, and a new pairing makes one"):
        owner("want", "down")
        forgetful_phone()
        assert pair()
        reaches("down")
        host.succeed("systemctl stop puppetroid-audio bluetooth && rm -r /var/lib/bluetooth && systemctl start bluetooth puppetroid-audio")
        reaches("unbonded")
        assert not link()["bonded"] and not powered()
        forgetful_phone()
        assert pair()
        reaches("down")

    for ends, returns in (
        ("stop bluetooth", "start bluetooth"),
        ("stop phone btvirt", "start btvirt phone"),
    ):
        with subtest(f"systemctl {ends} takes the controller and no bond"):
            since = now()
            host.succeed(f"systemctl {ends}")
            host.wait_until_succeeds("journalctl -u puppetroid-audio -o cat --since=-10s | grep -E 'controller (went away|was turned off)|BlueZ went away'", timeout=10)
            time.sleep(3)
            host.succeed(f"systemctl {returns}")
            host.wait_for_file("/run/phone/ask.sock")
            link_was("down", since)
            said = [e["state"] for e in owner("events") if e["what"] == "link" and e["t"] > since]
            print("states", said)
            assert "unbonded" not in said and link()["bonded"], (said, link())
            call()
            hang_up()
            down()

    with subtest("BlueZ searches nothing by itself, so a phone that leaves early blocks no later link"):
        for _ in range(3):
            lose_the_phone_in_a_search()
            took, restarted = wish()
            show("a phone that left early: seconds from up to idle", took)
            assert took < 3 and not restarted, (took, restarted)

    with subtest("a call that rings while BlueZ is stuck is answered once BlueZ is back"):
        lose_the_phone_in_a_search(of_a_wish=True)
        bluez = unit("MainPID", "bluetooth")
        call(cold=True)
        assert bluez != unit("MainPID", "bluetooth")
        hang_up()

    with subtest("BlueZ searches nothing on a phone whose link came up, so no link that ends early cuts a search"):
        fresh_bond()
        for _ in range(2):
            idle()
            time.sleep(1)
            seen = [e["what"] for e in phone("events")]
            up = len(seen) - seen[::-1].index("profile")
            assert "searched" in seen[:up] and "searched" not in seen[up:], seen
            down()
            until("nobody connected", lambda: not phone("state")["connected"])

    with subtest("a BlueZ that got stuck in a link that was taken back is started again before an answer has waited too long"):
        for _ in range(3):
            lose_the_phone_in_a_search(of_a_wish=True)
            took, restarted = wish()
            show("BlueZ stuck in a wish: seconds from up to idle", took)
            assert restarted and took < 10, (took, restarted)
        call()
        hang_up()

    no_setting_was_refused()
  '';

  parts.faults.controller = ''
    ${bonded}
    ${searches}
    with subtest("a BlueZ that got stuck by itself is started again before an answer has waited too long"):
        host.succeed("/run/current-system/specialisation/searching/bin/switch-to-configuration test")
        lose_the_phone_in_a_search()
        took, restarted = wish()
        show("BlueZ stuck by itself: seconds from up to idle", took)
        assert restarted and took < 10, (took, restarted)
        call()
        hang_up()
        host.succeed("/run/booted-system/bin/switch-to-configuration test")
        reaches("idle")

    with subtest("a phone out of reach restarts nothing when apps call meanwhile"):
        host.succeed("systemctl stop phone")
        reaches("away")
        before = unit("MainPID", "puppetroid-audio", "puppetroid-bluealsa", "bluetooth")
        for _ in range(20):
            owner("want", "down")
            time.sleep(0.05)
            owner("want", "up")
            time.sleep(0.3)
        time.sleep(10)
        assert link()["state"] == "away" and before == unit("MainPID", "puppetroid-audio", "puppetroid-bluealsa", "bluetooth")
        host.succeed("systemctl start phone")
        host.wait_for_file("/run/phone/ask.sock")
        reaches("idle")

    with subtest("without a controller the helper waits, and BlueZ ends well"):
        down()
        def leave():
            since = now()
            host.succeed("systemctl stop phone btvirt")
            until("a helper that waits", lambda: "waits for a bluetooth controller" in host.succeed("journalctl -u puppetroid-audio -o cat -n 3"))
            host.wait_until_succeeds("systemctl is-active puppetroid-bluealsa.service")
            time.sleep(1)
            return since
        def returns():
            host.succeed("systemctl start btvirt phone")
            host.wait_for_file("/run/phone/ask.sock")
            reaches("down")
            call()
            hang_up()
            down()
        leave()
        before = unit("MainPID", "puppetroid-audio")
        time.sleep(10)
        assert before == unit("MainPID", "puppetroid-audio")
        returns()
        since = leave()
        host.succeed("systemctl stop bluetooth")
        said = host.succeed(f"journalctl -b -o short-monotonic -u bluetooth -u puppetroid-audio | awk -F'[][]' '$2 > {since}'")
        print(said)
        assert "bluetooth.service: Failed" not in said, said
        returns()

    with subtest("the radio goes off with BlueZ when its controller is not the first one"):
        down()
        host.succeed("systemctl stop puppetroid-audio phone btvirt")
        host.succeed("systemd-run --unit first ${btvirt}/bin/btvirt -l1")
        host.wait_until_succeeds("hciconfig hci0", timeout=10)
        host.succeed("systemctl start btvirt")
        host.wait_until_succeeds("busctl tree org.bluez --list | grep -x /org/bluez/hci1", timeout=10)
        host.succeed("systemctl stop first")
        host.succeed("busctl set-property org.bluez /org/bluez/hci1 org.bluez.Adapter1 Powered b true")
        assert "UP RUNNING" in host.succeed("hciconfig hci1")
        host.succeed("systemctl kill -s KILL bluetooth")
        until("the radio is off", lambda: "DOWN" in host.succeed("hciconfig hci1"), 5)
        host.succeed("systemctl stop btvirt")
        host.succeed("systemctl start btvirt phone puppetroid-audio")
        host.wait_for_file("/run/phone/ask.sock")
        until("a helper", lambda: link()["state"] == "down")

    with subtest("a part that crashes in a call leaves none of its memory on the disk"):
        for part in ("puppetroid-audio", "puppetroid-bluealsa"):
            call()
            pid = unit("MainPID", part)[0]
            host.succeed(f"systemctl kill -s ABRT {part}")
            host.wait_until_succeeds(f"coredumpctl --no-legend list {pid} | grep -w none", timeout=20)
            idle()
            hang_up()

    with subtest("the bond and the link outlive a restart of the host"):
        no_setting_was_refused()
        host.succeed("sync")
        host.shutdown()
        host.start()
        host.wait_until_succeeds("systemctl is-active puppetroid-bluealsa.service")
        host.wait_for_unit("tone.service")
        host.wait_for_file("/run/phone/ask.sock")
        until("the bond", lambda: link()["bonded"])
        assert owner("observe")
        call()
        hang_up()
        restarts = unit("NRestarts", *PARTS)
        assert restarts == ["0", "0", "0"], restarts
        no_setting_was_refused()
  '';

  measures = ''
    def lines(since):
        said = host.succeed(f"journalctl -b -o short-monotonic -u {' -u '.join(PARTS)} -u puppetroid | awk -F'[][]' '$2 > {since}'")
        return [line for line in said.splitlines() if "puppetroid-audit" not in line and '{"' not in line]

    def spent():
        return {part: int(host.succeed(f"systemctl show -p CPUUsageNSec --value {part}")) / 1e9 for part in PARTS}

    def sleep_until(moment):
        while (left := moment - now()) > 0:
            time.sleep(left)

  '';

  parts.waits.handshake = ''
    ${bonded}
    ${measures}
    with subtest("a phone that answers late in the handshake is kept"):
        down()
        phone("deaf", True)
        since = now()
        owner("want", "up")
        began = link_was("handshake", since)
        sleep_until(since + began + 20)
        phone("deaf", False)
        reaches("idle", 5)
        silent = round(link_was("idle", since) - began, 2)
        show("a phone that answers late: seconds from the handshake to idle", silent)
        assert silent >= 20 and first(phone, "disconnected", since) is None, silent

    with subtest("a phone that does not answer in the handshake is let go and taken again, less and less often"):
        down()
        phone("deaf", True)
        before, since = unit("MainPID", *PARTS), now()
        owner("want", "up")

        def tried():
            return [round(e["t"] - since, 2) for e in phone("events") if e["what"] == "profile" and e["t"] > since]

        sleep_until(since + 100)
        show("a deaf phone: seconds from up to the end of the connection", after(phone, "disconnected", since))
        third = until("a third try", lambda: tried()[2:], 20)[0]
        sleep_until(since + third + 10)
        tries, said = tried(), lines(since)
        gaps = [round(b - a, 2) for a, b in itertools.pairwise(tries)]
        show("a phone that is deaf for 100 seconds: tries after", tries, "seconds and", len(said), "lines")
        assert len(tries) == 3 and len(said) < 40, (tries, said)
        assert tries[0] < 10 and 25 <= gaps[0] < 40 and 55 <= gaps[1] < 70, tries
        assert before == unit("MainPID", *PARTS)
        phone("deaf", False)
        reaches("idle", 10)

    no_setting_was_refused()
  '';

  parts.waits.links = ''
    ${bonded}
    ${measures}
    with subtest("a phone that connects and never opens a channel is let go and taken again"):
        down()
        until("nobody connected", lambda: not phone("state")["connected"])
        phone("lag", 1000)
        before, since = unit("MainPID", *PARTS), now()
        owner("want", "up")
        sleep_until(since + 20)
        phone("lag", 0)
        joined, gone = first(phone, "connected", since), after(phone, "disconnected", since)
        state = [e["state"] for e in owner("events") if e["what"] == "link" and e["t"] <= since + 20][-1]
        show("a phone without a channel: seconds from up to the end of the connection", gone)
        assert joined is not None and joined < 20 < gone and state == "away", (joined, gone, state)
        reaches("idle", 10)
        show("a phone that opens channels again: seconds from up to idle", link_was("idle", since))
        assert before == unit("MainPID", *PARTS)

    with subtest("a link that carried nothing in a call starts afresh, and not again for the next such call"):
        idle()
        phone("sco", False)
        before, since = unit("MainPID", *PARTS), now()
        owner("ring", "MSBC")
        ended = after(owner, "ended by the owner", since)
        gone = after(phone, "disconnected", since)
        away = link_was("away", since)
        ready = round(away + link_was("idle", since + away), 2)
        show("a link that carried nothing: seconds from ringing to the end of the call", ended, "to the end of the connection", gone, "to idle again", ready)
        assert ended > 9.5, ended
        host.succeed("journalctl -b -u puppetroid -o cat | grep 'audio link is away: a call heard nothing over the link, so the radio goes off'")
        since = now()
        owner("ring", "MSBC")
        after(owner, "ended by the owner", since)
        time.sleep(3)
        assert first(phone, "disconnected", since) is None and link()["state"] == "idle", link()
        host.succeed("journalctl -b -u puppetroid-audio -o cat | grep 'a call heard nothing again'")
        phone("sco", True)
        call()
        hang_up()
        assert before == unit("MainPID", *PARTS)

    with subtest("a call has its audio when the phone opens the profile before the host does"):
        phone("eager", True)
        for _ in range(3):
            since = now()
            call(cold=True)
            ready = [e["t"] - since for e in owner("events") if e["what"] == "link" and e["state"] in ("idle", "carrying") and e["t"] > since]
            show("an eager phone: seconds from ringing to idle", round(ready[0], 2))
            hang_up()
        phone("eager", False)
        idle()

    with subtest("a phone that leaves as soon as the profile is open crashes no part"):
        before, began = unit("MainPID", *PARTS), now()
        phone("flees", True)
        for _ in range(100):
            down()
            until("the radio is off", lambda: not powered())
            until("nobody connected", lambda: not phone("state")["connected"])
            since = now()
            owner("want", "up")
            after(phone, "profile", since)
            after(phone, "disconnected", since)
        phone("flees", False)
        show("a phone that left 100 times: seconds", round(now() - began))
        assert before == unit("MainPID", *PARTS)
        call()
        hang_up()

    no_setting_was_refused()
  '';

  parts.waits.away = ''
    ${bonded}
    ${measures}
    with subtest("a phone that was away for two minutes has the link again by itself, and nothing restarts for it"):
        idle()
        before = unit("MainPID", *PARTS)
        phone("leave")
        host.succeed("systemctl stop phone")
        reaches("away")
        time.sleep(5)
        since, used = now(), spent()
        host.succeed("systemd-run --unit=monitor -p StandardOutput=file:/run/monitor btmon")
        sleep_until(now() + 120)
        host.succeed("systemctl stop monitor")
        said = lines(since)
        trace = host.succeed("cat /run/monitor").splitlines()
        opened = float(next(line for line in trace if "= Note: " in line).split()[-1])
        reached = [round(float(line.split()[-1]) - opened, 2) for line in trace if "HCI Command: Create Connection (" in line]
        count = len([at for at in reached if at <= 120])
        turns = len([line for line in trace if "Powered: " in line])
        show("a phone that is away for 120 seconds:", count, "tries,", turns, "changes of the radio,", len(said), "lines, cpu seconds", {part: round(after - used[part], 2) for part, after in spent().items()})
        show("the tries began after", reached)
        print("\n".join(said[:20]))
        assert 15 <= count <= 21 and turns == 0, (count, turns)
        assert len(said) < 10, said
        assert link()["state"] == "away" and before == unit("MainPID", *PARTS)
        since = now()
        host.succeed("systemctl start phone")
        show("a phone that came back: seconds to idle", link_was("idle", since))

    with subtest("BlueZ refused no setting of the helper"):
        no_setting_was_refused()
  '';
in
testers.runNixOSTest {
  name = "puppetroid-audio-link-${part}";
  globalTimeout = 1200;

  nodes.host =
    { pkgs, ... }:
    {
      imports = [ module ];

      virtualisation = {
        memorySize = 2048;
        cores = 4;
        # The machines of one check would share an address on a network between machines.
        vlans = [ ];
      };
      boot.kernelModules = [ "hci_vhci" ];

      puppetroid = {
        enable = true;
        devices.phone = {
          serialFile = "/etc/puppetroid-test/serial-phone";
          calls = true;
          audioLink = {
            enable = true;
            name = "a test host";
          };
        };
        adapters.agent = {
          device = "phone";
          user = "agent";
          claims = [ "calls" ];
        };
      };
      services.dbus.implementation = lib.mkIf (part == "classic") "dbus";
      specialisation.narrow.configuration.puppetroid.devices.phone.audioLink.wideband = false;
      specialisation.searching.configuration.hardware.bluetooth.settings.General.ReverseServiceDiscovery =
        lib.mkForce true;

      environment.etc."puppetroid-test/serial-phone".text = "a-fake-phone";
      environment.systemPackages = [
        ask
        namelessCall
        listener
        bluetoothSocket
        pkgs.python3
      ];

      users.users = lib.genAttrs [ "agent" "other" ] (name: {
        isSystemUser = true;
        group = name;
      });
      users.groups = lib.genAttrs [ "agent" "other" ] (_: { });

      systemd.services = {
        btvirt = {
          wantedBy = [ "multi-user.target" ];
          before = [ "bluetooth.service" ];
          serviceConfig = {
            ExecStart = "${btvirt}/bin/btvirt -l1 -s/run/btvirt";
            RuntimeDirectory = "btvirt";
          };
        };
        phone = phone "phone" // {
          wantedBy = [ "multi-user.target" ];
        };
        stranger = phone "stranger";
        sandboxed.serviceConfig = import ../../modules/sandbox.nix // {
          Type = "oneshot";
          User = "other";
          ExecStart = lib.getExe bluetoothSocket;
        };
        # The owner is the product's, and this program stands in for the phone at the far end of adb.
        puppetroid = {
          path = [ android-tools ];
          environment.PYTHONPATH = "${puppetroid}/${python3.sitePackages}";
          serviceConfig.ExecStart = lib.mkForce "${audioOwner}/bin/audio-owner";
        };
        tone = {
          wantedBy = [ "multi-user.target" ];
          after = [ "puppetroid.service" ];
          serviceConfig = {
            ExecStart = "${toneAdapter}/bin/tone-adapter";
            User = "agent";
            RuntimeDirectory = "tone";
            Restart = "always";
          };
        };
      };
    };

  testScript =
    imports
    + (
      if parts ? ${part} then
        together {
          node = "host";
          inherit common;
          parts = parts.${part};
        }
      else
        common + scripts.${part}
    );
}
