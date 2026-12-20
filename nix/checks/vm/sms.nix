{
  testers,
  runCommand,
  android-tools,
  androidenv,
  writers,
  module,
  puppetroid-adapter,
}:
let
  sender = "5550100";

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
in
testers.runNixOSTest {
  name = "puppetroid-sms";

  nodes.machine =
    { lib, pkgs, ... }:
    {
      imports = [ module ];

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
      };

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
        pkgs.jq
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
    import json

    adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
    events = "/var/lib/sms-adapter/events.jsonl"
    status = "/var/lib/puppetroid/phone/status.json"

    def row(kind, body):
        found = f"map(select(.type == \"{kind}\" and .body == \"{body}\")) | first"
        return json.loads(machine.wait_until_succeeds(f"jq -sce '{found}' {events}", timeout=60))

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

    with subtest("an adapter that requires sms sends an SMS and reads it back as sent"):
        machine.succeed("systemctl start sms-adapter.service")
        sent = json.loads(machine.wait_until_succeeds(f"jq -sce 'map(select(.sent)) | first | .sent' {events}", timeout=120))
        assert sent == {"outcome": "Executed"}, sent
        mine = row("sent", "puppetroid sent")
        assert (mine["table"], mine["address"], mine["media"]) == ("sms", "${sender}", []), mine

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
  '';
}
