# The declaration

A host declares its phones under `puppetroid.devices` and the host's own
settings under `puppetroid`.
[Set up a host and a phone](../guide/host-and-phone.md) shows a whole
declaration and the secrets that it names.

## Device options

[The options reference](../reference/options.md) lists each option of
`puppetroid.devices.<name>` with its type, its default and its rule.

Setting values are strings because adb's `settings` stores every value as a
string. Typed options for common settings can come later. Each typed option
lowers to a string setting, the way typed NixOS options sit on top of
`boot.kernel.sysctl`.

A device name matches `[a-z][a-z0-9_]*`. The name is part of the names of the
device's credentials, so it has no hyphen. See
[Secrets and credentials](../guide/host-and-phone.md#secrets-and-credentials).

## Host options

[The options reference](../reference/options.md) lists each option of
`puppetroid` with its type, its default and its rule.

A machine declares only the phones that are plugged into it, so a device has
no host field. The owner and the adapters of a phone run on the machine that
holds its USB cable. Consumers can run anywhere, because they reach only the
adapter's API. Which machine holds which phone is a decision of the
configuration that deploys puppetroid. puppetroid has no fleet layer.

The module writes the device and adapter options to
`/etc/puppetroid/config.json` with `pkgs.formats.json`. The JSON keeps the
shape that reconcile reads: `apps.<pkg>` holds `state` and `apk` alone, and
each app's permissions, app ops, and notifications go to the device's
`permissions.<pkg>`, `appops.<pkg>`, and `notifications` list. An app without
a `state` is `{}` under `apps`. The check `z-module-eval` holds this lowering.
An adapter with grants has `grants.<macro>`, with `app`, `tap` and `text` as
the option names them, and an adapter without grants has no such key. The
owner puts `<app>:id/` in front of each ID when it parses the config, and Nix
leaves the IDs as they are. The file has `"version": 1` at its top level, and
puppetroid refuses a version it does not know.
