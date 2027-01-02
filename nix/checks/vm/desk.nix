{
  lib,
  writeShellApplication,
  puppetroid-client,
}:
let
  token = "a-desk-token-made-for-this-test";
in
{
  node = {
    puppetroid = {
      gateway.enable = true;
      clients.desk = {
        device = "phone";
        apps = "all";
        shell = true;
        configure = true;
        audit = true;
        services = true;
        tokenHash = "sha256:${builtins.hashString "sha256" token}";
      };
    };
    environment.etc."puppetroid-desk/token" = {
      text = token;
      mode = "0600";
    };
    environment.etc."puppetroid-desk/puppetroid/services.json".text = builtins.toJSON {
      services.phone = {
        kind = "screen";
        url = "http://127.0.0.1:7442";
        token.file = "/etc/puppetroid-desk/token";
      };
    };
    environment.systemPackages = [
      (writeShellApplication {
        name = "desk";
        text = ''
          export XDG_CONFIG_HOME=/etc/puppetroid-desk
          exec ${lib.getExe puppetroid-client} "$@"
        '';
      })
    ];
  };
}
