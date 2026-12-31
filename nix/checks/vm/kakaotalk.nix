{
  testers,
  module,
  kakaotalkModule,
}:
let
  token = "token-of-the-vm-test";
  otherToken = "another-token-of-the-vm-test";
in
testers.runNixOSTest {
  name = "puppetroid-kakaotalk";

  nodes.machine =
    { pkgs, ... }:
    {
      imports = [
        module
        kakaotalkModule
      ];

      puppetroid = {
        enable = true;
        devices.phone = { };
        # The APK's build needs an i686-linux builder, and this test has no phone to install it on.
        uiautomator.apk = pkgs.emptyFile;
        adapters.kakaotalk = {
          device = "phone";
          chat = {
            enable = true;
            clients = {
              first = {
                tokenHash = "sha256:${builtins.hashString "sha256" token}";
                send = "listed";
              };
              second = {
                tokenHash = "sha256:${builtins.hashString "sha256" otherToken}";
                send = "none";
              };
            };
          };
        };
      };

      environment.systemPackages = [ pkgs.curl ];
    };

  testScript = ''
    import json

    api = "http://127.0.0.1:7441"
    authorized = "-H 'Authorization: Bearer ${token}'"
    other = "-H 'Authorization: Bearer ${otherToken}'"
    status = "curl -s -o /dev/null -w '%{http_code}'"
    state = "/var/lib/puppetroid-kakaotalk"


    def serves():
        machine.wait_for_unit("puppetroid.service")
        machine.wait_for_unit("puppetroid-kakaotalk.service")
        machine.wait_for_open_port(7441)
        machine.succeed(f"{status} {api}/v1/chats/100 | grep -x 401")
        machine.succeed(f"{status} -H 'Authorization: Bearer another' {api}/v1/chats/100 | grep -x 401")
        machine.wait_until_succeeds(
            "journalctl -b -u puppetroid-kakaotalk -o cat | grep -F 'connected to the owner, device phone'"
        )
        machine.succeed(f"{status} {api}/healthz | grep -x 200")
        machine.succeed(f"{status} {other} {api}/v1/health | grep -x 200")
        health = json.loads(machine.succeed(f"curl -sf {authorized} {api}/v1/health"))
        assert health["files"] == {"kept": 0, "bytes": 0, "failed": {}}, health
        machine.succeed(
            "systemctl show -P ExecStart puppetroid-kakaotalk"
            " | grep -F -- '--max-file-bytes 20971520 --max-total-bytes 104857600'"
        )
        pid = machine.succeed("systemctl show -P MainPID puppetroid-kakaotalk").strip()
        machine.succeed(f"ps -o user:32= -p {pid} | grep -x puppetroid-kakaotalk")


    with subtest("the service runs as its user, reaches the owner, and refuses a request without the token"):
        serves()
        machine.succeed(f"{status} {authorized} {api}/v1/chats/100 | grep -x 404")

    with subtest("the chats command runs as the adapter's user, and the service still writes afterwards"):
        machine.succeed("puppetroid-kakaotalk chats allow 100")
        machine.succeed("puppetroid-kakaotalk chats list | grep -P '^100\tallowed\tunknown\t-\t-\t-\t-\t$'")
        body = json.dumps({"chat_id": "100", "text": "hello", "client_key": "first"})
        machine.succeed(f"{status} {authorized} -d '{body}' {api}/v1/outbox | grep -x 403")
        undeclared = machine.fail("puppetroid-kakaotalk chats allow 100 --send third 2>&1")
        assert "first, second" in undeclared, undeclared
        reader = machine.fail("puppetroid-kakaotalk chats allow 100 --send second 2>&1")
        assert "lets second only read" in reader, reader
        machine.succeed("puppetroid-kakaotalk chats allow 100 --send first --read second")
        machine.succeed("puppetroid-kakaotalk chats list | grep -P '^100\tallowed\tunknown\t-\tfirst\tsecond\t-\t$'")
        machine.succeed(f"{status} {other} -d '{body}' {api}/v1/outbox | grep -x 403")
        machine.succeed(f"test -z \"$(find {state} ! -user puppetroid-kakaotalk)\"")
        refused = machine.fail(
            "setpriv --reuid nobody --regid nogroup --clear-groups puppetroid-kakaotalk chats list 2>&1"
        )
        assert "run this as root" in refused, refused
        item = json.loads(
            machine.succeed(f"curl -sf {authorized} -d '{body}' {api}/v1/outbox")
        )
        assert item["state"] == "queued", item
        machine.succeed(f"{status} {authorized} -d '{body}' {api}/v1/outbox | grep -x 202")
        machine.succeed(f"{status} {other} {api}/v1/outbox/{item['id']} | grep -x 404")

    with subtest("a host that says nothing of files has an adapter that takes none and may not share"):
        file = f"'{api}/v1/outbox/files?chat_id=100&client_key=file&name=a.png'"
        machine.succeed(f"curl -s {authorized} -d invented {file} | grep -F no_files")
        machine.succeed("puppetroid access | grep '^kakaotalk on phone: '")
        machine.fail("puppetroid access | grep -F macro")

    with subtest("the service comes back after a reboot with its state"):
        machine.shutdown()
        machine.start()
        serves()
        machine.succeed("puppetroid-kakaotalk chats list | grep -P '^100\tallowed\tunknown\t-\tfirst\tsecond\t-\t$'")
        again = json.loads(
            machine.succeed(f"curl -sf {authorized} {api}/v1/outbox/{item['id']}")
        )
        assert again["client_key"] == "first", again
        machine.succeed(f"test -z \"$(find {state} ! -user puppetroid-kakaotalk)\"")

    with subtest("account reset is refused while the service runs and empties the store once it is stopped"):
        refused = machine.fail("puppetroid-kakaotalk account reset 2>&1")
        assert "Stop it" in refused, refused
        machine.succeed("puppetroid-kakaotalk chats list | grep -P '^100\tallowed\tunknown\t-\tfirst\tsecond\t-\t$'")
        machine.succeed("systemctl stop puppetroid-kakaotalk")
        machine.succeed("puppetroid-kakaotalk account reset | grep -x 100")
        machine.succeed("test -z \"$(puppetroid-kakaotalk chats list)\"")
        machine.succeed("systemctl start puppetroid-kakaotalk")
        serves()
        machine.succeed(f"{status} {authorized} {api}/v1/outbox/{item['id']} | grep -x 404")
        machine.succeed(f"test -z \"$(find {state} ! -user puppetroid-kakaotalk)\"")
  '';
}
