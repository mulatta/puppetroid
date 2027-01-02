{ lib }:
{
  at,
  who,
  prefix ? "",
}:
rights:
let
  beyond = lib.optionals (lib.isList rights.apps && lib.isList rights.capture) (
    lib.subtractLists rights.apps rights.capture
  );
in
[
  {
    assertion = rights.apps != null;
    message = "${at}.${prefix}apps is not set. List the packages that the ${who} may use, such as [ \"com.example.shop\" ], or write \"all\" to give it every app of the phone, the settings and each messenger included.";
  }
  {
    assertion = beyond == [ ];
    message = "${at}.${prefix}capture: ${lib.concatStringsSep ", " beyond} is not in ${prefix}apps, so the ${who} may not use it. Add it there, or remove it here.";
  }
]
