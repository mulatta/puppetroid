{ bluez }:
bluez.overrideAttrs (old: {
  pname = "btvirt";
  outputs = [ "out" ];
  # Unpatched, btvirt shows the passkey 0 in every pairing and mixes up a second phone with one that left.
  # It also tells nobody that a peer was killed or that a page to one that is gone failed, where a real controller reports a timeout.
  patches = (old.patches or [ ]) ++ [
    ./pairing.patch
    ./lost-peer.patch
  ];
  # Linux turns SCO flow control on for virtual controllers alone, and loses its only credit when a call ends.
  postPatch = (old.postPatch or "") + ''
    substituteInPlace emulator/btdev.c --replace-fail 'btdev->commands[10] |= BIT(4);' ""
  '';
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
