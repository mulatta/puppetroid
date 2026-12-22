{
  lib,
  bluez-alsa,
  spandsp,
}:
(bluez-alsa.override { aacSupport = false; }).overrideAttrs (old: {
  buildInputs = old.buildInputs ++ [ spandsp ];
  configureFlags = old.configureFlags ++ [ (lib.enableFeature true "msbc") ];
})
