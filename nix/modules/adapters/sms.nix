{ config, lib, ... }:
let
  inherit (lib) mkOption types;
  cfg = config.puppetroid;
  adapters = lib.filterAttrs (_: a: a.chat.enable && a.sms.country != null) cfg.adapters;
in
{
  options.puppetroid.adapters = mkOption {
    type = types.attrsOf (
      types.submodule (
        { config, ... }:
        {
          options.sms.country = mkOption {
            type = types.nullOr (types.strMatching "\\+[1-9][0-9]{0,3}");
            default = null;
            example = "+82";
            description = ''
              The calling code of the country whose numbers the phone's SMS store
              holds in the national form, with a single leading `0`. The
              [SMS adapter](../design/chat.md) puts it in place of that `0`,
              so both forms of a number are one chat. It does so for the
              [102 calling codes](../guide/call-service.md#numbers) whose
              numbers drop the `0`. With any other code, such as `+39`, and
              with `null`, the two forms are two chats. Only the adapter of
              `nixosModules.sms` reads it, and evaluation warns when it is set
              without {option}`chat.enable`. A change gives the later messages of
              such a number another chat ID.
            '';
          };

          config.warnings = lib.optional (
            config.sms.country != null && !config.chat.enable
          ) "sms.country has no effect without chat.enable.";
        }
      )
    );
  };

  config = lib.mkIf cfg.enable {
    systemd.services = lib.mapAttrs' (
      name: a:
      lib.nameValuePair "puppetroid-${name}" {
        environment.PUPPETROID_SMS_NATIONAL = a.sms.country;
      }
    ) adapters;
  };
}
