{ lib }:
at: clients: [
  {
    assertion = clients != { };
    message = "${at}.clients is empty, so the adapter would not start.";
  }
  {
    assertion = lib.all (client: builtins.match "[a-z][a-z0-9-]{0,31}" client != null) (
      lib.attrNames clients
    );
    message = "A name in ${at}.clients does not start with a lower-case letter and go on with up to 31 lower-case letters, digits and hyphens.";
  }
  {
    assertion = lib.allUnique (lib.mapAttrsToList (_: c: c.tokenHash) clients);
    message = "Two clients in ${at}.clients have the same tokenHash, so a token would not name one client.";
  }
]
