{
  pkgs,
  formatter,
}:
pkgs.mkShellNoCC {
  packages = [
    (pkgs.python3.withPackages (ps: [
      ps.aiohttp
      ps.dbus-fast
      ps.httpx
    ]))
    formatter
    pkgs.android-tools
    pkgs.flac
    pkgs.scrcpy
    pkgs.ruff
    pkgs.ty
  ];
}
