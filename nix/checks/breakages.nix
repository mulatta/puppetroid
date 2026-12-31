{
  lib,
  pkgs,
  packages,
}:
{
  calls-breakages = pkgs.callPackage ./calls-unit.nix {
    name = "calls-breakages";
    arguments = "tests/adapter/call_service/breakages.py";
  };
  calls-line-breakages = pkgs.callPackage ./calls-unit.nix {
    name = "calls-line-breakages";
    arguments = "tests/adapter/call_service/line_breakages.py";
  };
}
// lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux {
  voice-session-breakages = pkgs.callPackage ./voice-session.nix {
    inherit (packages) pipecat-ai;
    voice-bench = pkgs.callPackage ./voice-bench.nix { };
    name = "voice-session-breakages";
    arguments = "breakages.py";
  };
  voice-api-breakages = pkgs.callPackage ./voice-session.nix {
    inherit (packages) pipecat-ai;
    voice-bench = pkgs.callPackage ./voice-bench.nix { };
    name = "voice-api-breakages";
    arguments = "api_breakages.py";
  };
}
