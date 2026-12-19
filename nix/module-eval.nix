{
  lib,
  nixosSystem,
  runCommand,
  module,
}:
let
  machine =
    settings:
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
          puppetroid = lib.mkMerge [
            {
              enable = true;
              devices.phone1.apps = {
                "com.example.listed" = { };
                "com.example.contacts".permissions."android.permission.READ_CONTACTS" = "grant";
                "com.example.messenger" = {
                  state = "installed";
                  permissions."android.permission.POST_NOTIFICATIONS" = "grant";
                  appops.package.RUN_IN_BACKGROUND = "allow";
                  notifications = true;
                };
              };
            }
            settings
          ];
        }
      ];
    }).config;

  json = config: config.environment.etc."puppetroid/config.json".source.value;

  fails = config: !(builtins.tryEval (builtins.deepSeq (json config).devices true)).success;

  failed = config: map (a: a.message) (lib.filter (a: !a.assertion) config.assertions);

  expect =
    what: actual: expected:
    lib.assertMsg (
      actual == expected
    ) "${what}: ${builtins.toJSON actual} is not ${builtins.toJSON expected}";

  plain = machine { };

  required = machine {
    adapters.messenger = {
      device = "phone1";
      user = "puppetroid-messenger";
      requires.apps."com.example.contacts" = {
        state = "installed";
        notifications = true;
      };
    };
  };
in
assert expect "the apps of a device"
  (lib.getAttrs [
    "apps"
    "permissions"
    "appops"
    "notifications"
  ] (json plain).devices.phone1)
  {
    apps = {
      "com.example.listed" = { };
      "com.example.contacts" = { };
      "com.example.messenger".state = "installed";
    };
    permissions = {
      "com.example.contacts"."android.permission.READ_CONTACTS" = "grant";
      "com.example.messenger"."android.permission.POST_NOTIFICATIONS" = "grant";
    };
    appops."com.example.messenger" = {
      uid = { };
      package.RUN_IN_BACKGROUND = "allow";
    };
    notifications = [ "com.example.messenger" ];
  };
assert expect "an app that an adapter requires"
  (json required).devices.phone1.apps."com.example.contacts"
  { state = "installed"; };
assert expect "the notifications of a device with an adapter"
  (json required).devices.phone1.notifications
  [
    "com.example.contacts"
    "com.example.messenger"
  ];
assert expect "an adapter's requires"
  (lib.getAttrs [
    "apps"
    "notifications"
  ] (json required).adapters.messenger.requires)
  {
    apps."com.example.contacts".state = "installed";
    notifications = [ "com.example.contacts" ];
  };
assert lib.assertMsg (fails (machine {
  devices.phone1.apps."com.example.messenger".state = "disabled";
})) "two states for one app pass evaluation";
assert lib.assertMsg (fails (machine {
  devices.phone1.apps."com.example.listed".notifications = false;
  adapters.messenger = {
    device = "phone1";
    user = "puppetroid-messenger";
    requires.apps."com.example.listed".notifications = true;
  };
})) "two values for the notifications of one app pass evaluation";
assert expect "an APK without a state" (failed (machine {
  devices.phone1.apps."com.example.listed".apk = ./module-eval.nix;
})) [ "puppetroid.devices.phone1.apps.com.example.listed.apk: an APK needs a state." ];
runCommand "puppetroid-module-eval" { } "touch $out"
