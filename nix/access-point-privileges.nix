{
  lib,
  nixosSystem,
  runCommand,
  module,
}:
let
  host =
    enable:
    (nixosSystem {
      system = "x86_64-linux";
      modules = [
        module
        {
          boot.loader.grub.enable = false;
          fileSystems."/" = {
            device = "none";
            fsType = "tmpfs";
          };
          system.stateVersion = "26.05";
          networking.nftables.enable = true;
          puppetroid = {
            enable = true;
            adbKeyFile = "/run/secrets/adbkey";
            devices.phone1.serialFile = "/run/secrets/phone1-serial";
            accessPoint = {
              inherit enable;
              device = "phone1";
              interface = "wlan0";
              uplink = "eth0";
              countryCode = "US";
              channel = 36;
              ssidFile = "/run/secrets/ap/ssid";
              passphraseFile = "/run/secrets/ap/passphrase";
            };
          };
        }
      ];
    }).config;

  on = host true;
  off = host false;

  unitLines = config: lib.splitString "\n" config.systemd.units."puppetroid.service".text;

  owner = config: {
    unit = lib.filter (
      line: !lib.hasPrefix "LoadCredential=" line && !lib.hasPrefix "X-Reload-Triggers=" line
    ) (unitLines config);
    inherit (config.users.users.puppetroid) group extraGroups;
    groups = lib.attrNames (
      lib.filterAttrs (_: g: lib.elem "puppetroid" g.members) config.users.groups
    );
    privileges = lib.filterAttrs (
      name: _:
      lib.elem name [
        "User"
        "Group"
        "SupplementaryGroups"
        "CapabilityBoundingSet"
        "AmbientCapabilities"
      ]
    ) config.systemd.services.puppetroid.serviceConfig;
  };

  credentials = config: lib.filter (lib.hasPrefix "LoadCredential=") (unitLines config);

  expect =
    what: actual: expected:
    lib.assertMsg (
      actual == expected
    ) "${what}: ${builtins.toJSON actual} is not ${builtins.toJSON expected}";
in
assert expect "the owner with and without the access point" (owner on) (owner off);
assert expect "the owner's credentials" (credentials on) [
  "LoadCredential=adb-key:/run/secrets/adbkey"
  "LoadCredential=serial-phone1:/run/secrets/phone1-serial"
  "LoadCredential=wifi-phone1-access_point-ssid:/run/secrets/ap/ssid"
  "LoadCredential=wifi-phone1-access_point-psk:/run/secrets/ap/passphrase"
];
assert expect "the owner's credentials without the access point" (credentials off) [
  "LoadCredential=adb-key:/run/secrets/adbkey"
  "LoadCredential=serial-phone1:/run/secrets/phone1-serial"
];
assert expect "the wifi of phone1" on.puppetroid.devices.phone1.wifi {
  access_point = {
    security = "wpa2";
    ssidFile = "/run/secrets/ap/ssid";
    passphraseFile = "/run/secrets/ap/passphrase";
  };
};
assert expect "the wifi of phone1 without the access point" off.puppetroid.devices.phone1.wifi { };
assert expect "access point units without the access point" (lib.filter (
  u:
  lib.elem u [
    "hostapd.service"
    "dnsmasq.service"
  ]
) (lib.attrNames off.systemd.units)) [ ];
assert expect "access point tables without the access point" (
  off.networking.nftables.tables ? puppetroid-access-point
) false;
assert expect "forwarding without the access point" (
  off.boot.kernel.sysctl ? "net.ipv4.ip_forward"
) false;
runCommand "puppetroid-access-point-privileges" { } "touch $out"
