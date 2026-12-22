{
  pkgs,
  formatter,
}:
pkgs.mkShellNoCC {
  packages = [
    (pkgs.python3.withPackages (ps: [
      ps.aiohttp
      ps.dbus-fast
    ]))
    formatter
    pkgs.android-tools
    pkgs.scrcpy
    pkgs.ruff
    pkgs.ty
  ];
}
