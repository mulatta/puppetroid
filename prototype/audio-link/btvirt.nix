{ pkgs }:
pkgs.bluez.overrideAttrs (old: {
  pname = "btvirt";
  outputs = [ "out" ];
  patches = (old.patches or [ ]) ++ [ ./btvirt-passkey.patch ];
  configureFlags = [
    "--enable-testing"
    "--disable-udev"
    "--disable-cups"
    "--disable-systemd"
    "--disable-obex"
    "--disable-manpages"
    "--with-dbusconfdir=/tmp"
    "--with-dbussystembusdir=/tmp"
    "--with-dbussessionbusdir=/tmp"
  ];
  buildPhase = "make -j$NIX_BUILD_CORES lib/libbluetooth-internal.la src/libshared-mainloop.la emulator/btvirt";
  doCheck = false;
  doInstallCheck = false;
  installPhase = "install -Dm755 emulator/btvirt $out/bin/btvirt";
  postInstall = "";
  installFlags = [ ];
})
