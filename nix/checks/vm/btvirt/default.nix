{ bluez }:
bluez.overrideAttrs (old: {
  pname = "btvirt";
  outputs = [ "out" ];
  # Unpatched, btvirt shows the passkey 0 in every pairing.
  patches = (old.patches or [ ]) ++ [ ./passkey.patch ];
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
  buildPhase = ''
    runHook preBuild
    make -j$NIX_BUILD_CORES lib/libbluetooth-internal.la src/libshared-mainloop.la emulator/btvirt
    runHook postBuild
  '';
  doCheck = false;
  doInstallCheck = false;
  installPhase = ''
    runHook preInstall
    install -Dm755 emulator/btvirt $out/bin/btvirt
    runHook postInstall
  '';
  postInstall = "";
  installFlags = [ ];
})
