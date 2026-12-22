{
  pkgs,
  formatter,
}:
pkgs.mkShellNoCC {
  packages = [
    formatter
    pkgs.android-tools
    pkgs.scrcpy
    (pkgs.python3.withPackages (ps: [ ps.aiohttp ]))
    pkgs.ruff
    pkgs.ty
  ];
}
