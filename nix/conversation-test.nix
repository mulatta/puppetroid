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
    root = ../tests/adapter/conversation;
    fileset = lib.fileset.unions [
      ../tests/adapter/conversation/adapter.py
      ../tests/adapter/conversation/fakeowner.py
    ];
  };

  invented = writeShellApplication {
    name = "puppetroid-invented";
    text = ''
      exec ${python3.withPackages (_: [ puppetroid-adapter ])}/bin/python3 ${sources}/adapter.py "$@"
    '';
  };
in
testers.runNixOSTest {
  name = "puppetroid-conversation";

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
          conversation = {
            enable = true;
            clients.first.tokenHash = "sha256:${lib.strings.replicate 64 "0"}";
          };
        };
      };
    };

  testScript = ''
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
  '';
}
