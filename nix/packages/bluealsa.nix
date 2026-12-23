{
  lib,
  bluez-alsa,
  spandsp,
}:
(bluez-alsa.override { aacSupport = false; }).overrideAttrs (old: {
  # Drop the patch once a release sets sco.rfcomm before it starts the RFCOMM thread. 5.0.0 does not.
  patches = (old.patches or [ ]) ++ [ ./bluealsa-rfcomm-thread.patch ];
  buildInputs = old.buildInputs ++ [ spandsp ];
  configureFlags = old.configureFlags ++ [ (lib.enableFeature true "msbc") ];
})
