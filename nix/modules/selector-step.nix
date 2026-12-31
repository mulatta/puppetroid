{ lib }:
let
  inherit (lib) mkOption types;
in
types.submodule {
  options =
    lib.genAttrs [ "text" "desc" "res_id" "class" ] (
      field:
      mkOption {
        type = types.nullOr types.nonEmptyStr;
        default = null;
        description = "The node's `${field}`, as `screen.read` names it.";
      }
    )
    // {
      index = mkOption {
        type = types.nullOr types.ints.unsigned;
        default = null;
        description = "Which match in document order, from 0.";
      };
    };
}
