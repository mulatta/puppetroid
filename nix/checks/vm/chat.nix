{
  lib,
  testers,
  python3,
  writeShellApplication,
  module,
  puppetroid-adapter,
}:
let
  sources = lib.fileset.toSource {
    root = ../../../tests/adapter/chat;
    fileset = lib.fileset.unions [
      ../../../tests/adapter/chat/adapter.py
      ../../../tests/adapter/chat/fakeowner.py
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
      environment.systemPackages = [ pkgs.curl ];

      puppetroid = {
        enable = true;
        devices.phone1 = { };
        adapters.invented = {
          device = "phone1";
          package = invented;
          chat = {
            enable = true;
            clients = lib.mapAttrs (name: token: {
              tokenHash = "sha256:${builtins.hashString "sha256" token}";
              send = name != "third";
            }) tokens;
          };
        };
      };
    };

  testScript = ''
    import json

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
