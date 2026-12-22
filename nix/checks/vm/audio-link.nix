{
  testers,
  bluealsa,
  callPackage,
  runCommand,
  sbc,
  sox,
  writers,
}:
let
  btvirt = callPackage ./btvirt { };

  fakePhone = writers.writePython3Bin "fake-phone" {
    libraries = ps: [ ps.bumble ];
    flakeIgnore = [
      "E203"
      "E501"
      "W503"
    ];
  } (builtins.readFile ./helpers/fake-phone.py);

  ask = writers.writePython3Bin "ask" { } (builtins.readFile ./helpers/ask.py);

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
in
testers.runNixOSTest {
  name = "puppetroid-audio-link";
  globalTimeout = 900;

  nodes.host =
    { lib, pkgs, ... }:
    {
      virtualisation = {
        memorySize = 2048;
        cores = 4;
      };
      boot.kernelModules = [ "hci_vhci" ];

      hardware.bluetooth = {
        enable = true;
        powerOnBoot = false;
      };
      services.dbus.packages = [ bluealsa ];
      users.users.bluealsa = {
        isSystemUser = true;
        group = "bluealsa";
      };
      users.groups.bluealsa = { };

      environment.systemPackages = [
        ask
        (bluealsa.overrideAttrs (old: {
          configureFlags = old.configureFlags ++ [ (lib.enableFeature true "cli") ];
        }))
        pkgs.sbc
      ];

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
        bluealsa = {
          wantedBy = [ "multi-user.target" ];
          after = [ "bluetooth.service" ];
          serviceConfig = {
            Type = "dbus";
            BusName = "org.bluealsa";
            User = "bluealsa";
            StateDirectory = "bluealsa";
            ExecStart = "${bluealsa}/bin/bluealsa -p hfp-hf";
          };
        };
      };
    };

  testScript = ''
    import json
    import time

    ${builtins.readFile ./helpers/audio-check.py}


    def ask(socket, *op):
        reply = json.loads(host.succeed(f"ask {socket} '{json.dumps(op)}'", timeout=60))
        assert "error" not in reply, (op, reply)
        return reply["ok"]


    def phone(*op):
        return ask("/run/phone/ask.sock", *op)


    def until(what, holds, timeout=40):
        end = time.monotonic() + timeout
        while not (got := holds()):
            assert time.monotonic() < end, f"never: {what}"
            time.sleep(0.1)
        return got


    def seen(what, since):
        return [e for e in phone("events") if e["what"] == what and e["t"] > since]


    def read(path):
        host.copy_from_machine(path)
        return (host.out_dir / path.rsplit("/", 1)[-1]).read_bytes()


    host.wait_for_unit("bluealsa.service")
    host.wait_for_file("/run/phone/ask.sock")

    with subtest("the fake phone pairs when both sides show one passkey"):
        host.succeed(
            "mkfifo /tmp/keys",
            "systemd-run --unit=pairing -E PATH=$PATH sh -c 'sleep infinity > /tmp/keys & exec bluetoothctl --agent DisplayYesNo < /tmp/keys > /tmp/said'",
        )
        for line in ("power on", "pairable on", "discoverable on"):
            time.sleep(1)
            host.succeed(f"timeout 5 sh -c 'echo {line} > /tmp/keys'")
        time.sleep(1)
        address = host.succeed("bluetoothctl show | awk '/^Controller/{print $2}'").strip()
        phone("pair", address)
        shown = until("a passkey on the phone", lambda: phone("screen"))
        until("a passkey on the host", lambda: host.execute(f"grep -q 'Confirm passkey {shown}' /tmp/said")[0] == 0)
        host.succeed("echo yes > /tmp/keys")
        phone("tap", True)
        until("a bond", lambda: phone("state")["bonds"])
        device = until("the device", lambda: host.succeed("bluetoothctl devices Bonded").split())[1]
        host.succeed(f"echo trust {device} > /tmp/keys")

    with subtest("a tone of the phone comes out of BlueALSA"):
        host.succeed(f"bluetoothctl connect {device}")
        until("a codec", lambda: seen("codec", 0))
        pcm = until("a PCM", lambda: [p for p in host.succeed("runuser -u bluealsa -- bluealsa-cli list-pcms").split() if p.endswith("source")])[0]
        for codec, rate in (("MSBC", 16000), ("CVSD", 8000)):
            phone("call", codec)
            host.succeed(f"timeout 3 runuser -u bluealsa -- bluealsa-cli open {pcm} > /tmp/{codec} || true")
            phone("hang_up")
            hears(read(f"/tmp/{codec}"), rate, 1000)
            until("the end of the call", lambda: not phone("state")["sco"])
            time.sleep(1)
  '';
}
