{
  lib,
  testers,
  runCommand,
  android-tools,
  androidenv,
  python3,
  writers,
  writeShellApplication,
  module,
  companion-test,
  puppetroid-adapter,
}:
let
  testPackage = "puppetroid.testapp";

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

  sources = lib.fileset.toSource {
    root = ../../../tests/adapter/chat;
    fileset = lib.fileset.unions [
      ../../../tests/adapter/chat/adapter.py
      ../../../tests/adapter/chat/invented.py
      ../../../tests/adapter/chat/invented.toml
      ../../../tests/adapter/chat/photo_owner.py
    ];
  };

  python = "${python3.withPackages (_: [ puppetroid-adapter ])}/bin/python3";

  invented = writeShellApplication {
    name = "puppetroid-invented";
    text = ''
      exec ${python} ${sources}/adapter.py "$@"
    '';
  };

  mcpClient = writers.writePython3Bin "mcp-client" {
    libraries = ps: [ ps.mcp ];
    doCheck = false;
  } (builtins.readFile ./helpers/mcp-client.py);

  tokens = {
    first = "invented-token";
    second = "invented-second-token";
    third = "invented-third-token";
  };
in
testers.runNixOSTest {
  name = "puppetroid-chat";

  nodes.machine =
    { pkgs, ... }:
    {
      imports = [ module ];
      environment.systemPackages = [
        mcpClient
        pkgs.android-tools
        pkgs.curl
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
        devices.phone1.serialFile = "/etc/puppetroid-test/serial-phone";
        adapters.invented = {
          device = "phone1";
          package = invented;
          claims = [ "notifications/${testPackage}" ];
          requires.apps.${testPackage} = {
            state = "installed";
            apk = companion-test;
            permissions."android.permission.POST_NOTIFICATIONS" = "grant";
          };
          chat = {
            enable = true;
            clients = lib.mapAttrs (name: token: {
              tokenHash = "sha256:${builtins.hashString "sha256" token}";
              send = name != "third";
            }) tokens;
          };
        };
      };

      # adb scans emulator ports only when its server starts.
      systemd.services.puppetroid.wantedBy = lib.mkForce [ ];
      systemd.services.puppetroid-invented.wantedBy = lib.mkForce [ ];

      environment.etc = {
        "puppetroid-test/adbkey".source = "${adbkey}/adbkey";
        "puppetroid-test/serial-phone".text = "emulator-5554";
      };

      systemd.services.emulator = {
        environment = {
          ANDROID_SDK_ROOT = "${sdk}/libexec/android-sdk";
          ANDROID_USER_HOME = "/var/lib/emulator";
          ANDROID_AVD_HOME = "/var/lib/emulator/avd";
        };
        serviceConfig.StateDirectory = "emulator";
        script = ''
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
    import shlex

    machine.wait_for_unit("multi-user.target")
    machine.succeed("systemctl start emulator.service")
    machine.wait_for_console_text("Boot completed", timeout=900)
    machine.succeed("install -m 0400 ${../../../android/companion/test.keystore} /run/companion.keystore")
    machine.succeed("printf android | install -m 0400 /dev/stdin /run/companion.password")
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

    with subtest("an agent lists the chats, reads a message of the test app and answers it once"):
        adb = "ADB_SERVER_SOCKET=localfilesystem:/run/puppetroid/adb/adb.sock adb -s emulator-5554"
        first, third = "${tokens.first}", "${tokens.third}"

        def write(message):
            machine.succeed(f"{adb} shell am broadcast --include-stopped-packages -n ${testPackage}/.Invented --es chat 2003 --el message {message} >&2")

        machine.wait_until_succeeds("journalctl -u puppetroid | grep -q 'phone1: companion link up'", timeout=300)
        machine.succeed("puppetroid-invented chats allow 2003 --client first --reader third")
        write(1)
        machine.wait_until_succeeds("puppetroid-invented messages --chat 2003 | grep -q .", timeout=60)

        listed, chats, page = agent(first, ["list", {}], ["chats", {}], ["messages", {"chat": "2003"}])
        assert set(listed["tools"]) == {"chats", "messages", "file", "send", "sent"}, listed
        assert [(c["chat_id"], c["name"], c["can_reply"]) for c in read(chats)["chats"]] == [("2003", "친구", True)], chats
        page = read(page)
        assert [(m["sender"], m["text"]) for m in page["messages"]] == [("친구", "답장해 주세요")], page

        answered = {"chat": "2003", "text": "invented by an agent", "after": page["position"]}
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

        machine.sleep(5)
        replies = machine.succeed(f"{adb} logcat -d -s PuppetroidTestApp:I -v raw | grep '^reply: '").splitlines()
        assert replies == ["reply: invented by an agent"], replies
        machine.succeed("puppetroid-invented chats deny 2003")

    with subtest("a client reads a photo by the ID that its message lists"):
        socket = "/run/puppetroid/owner.sock"
        api = "curl -sf -H 'Authorization: Bearer ${tokens.first}' http://127.0.0.1:7441/v1"
        machine.succeed("puppetroid-invented chats allow 2002 --client first --reader second --reader third")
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

    def call(token, path, options=""):
        said = machine.succeed(
            f"curl -s -w '\n%{{http_code}}' -H 'Authorization: Bearer {token}' {options} http://127.0.0.1:7441/v1/{path}"
        )
        body, status = said.rsplit("\n", 1)
        return int(status), json.loads(body)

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
        machine.fail("puppetroid-invented chats allow 2002 --client third")
        machine.succeed("puppetroid-invented chats allow 2002 --client second")
        row = machine.succeed("puppetroid-invented chats list").rstrip("\n").split("\t")
        assert row[4:6] == ["second", "first,third"], row
        assert answer(tokens["first"], "key-2") == refused
        assert answer(tokens["second"], "key-2")[0] == 202
        machine.succeed("puppetroid-invented chats deny 2002 --client first")
        assert call(tokens["first"], "messages")[1]["messages"] == []
        assert len(call(tokens["third"], "messages")[1]["messages"]) == 2
  '';
}
