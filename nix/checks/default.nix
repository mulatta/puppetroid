{
  lib,
  pkgs,
  androidPkgs,
  packages,
  nixosModules,
  devshell,
  formatting,
}:
let
  adapterLibrary = packages.puppetroid-adapter.overridePythonAttrs (old: {
    src = old.passthru.librarySrc;
    pythonImportsCheck = [
      "puppetroid.adapter"
      "puppetroid.adapter.testing"
    ];
  });
in
{
  inherit formatting;
  inherit (packages)
    puppetroid
    puppetroid-adapter
    puppetroid-sms
    puppetroid-kakaotalk
    puppetroid-calls
    puppetroid-client
    puppetroid-sms-hermes
    puppetroid-kakaotalk-hermes
    puppetroid-audio
    ;
  devshell-default = devshell;
  hermes-unit = packages.puppetroid-sms-hermes.overrideAttrs { doCheck = true; };
  client-unit = pkgs.callPackage ./client-unit.nix {
    inherit (packages) puppetroid-adapter puppetroid-client;
  };
  calls-unit = pkgs.callPackage ./calls-unit.nix {
    name = "calls-unit";
    arguments = "-m unittest discover -s tests/adapter/call_service";
  };
  calls-breakages = pkgs.callPackage ./calls-unit.nix {
    name = "calls-breakages";
    arguments = "tests/adapter/call_service/breakages.py";
  };
  calls-line-breakages = pkgs.callPackage ./calls-unit.nix {
    name = "calls-line-breakages";
    arguments = "tests/adapter/call_service/line_breakages.py";
  };
  voice-bench = pkgs.callPackage ./voice-bench.nix { };
  calls-replay = pkgs.callPackage ./calls-replay.nix {
    inherit (packages) quint;
  };
  unit = packages.puppetroid.overridePythonAttrs (old: {
    src = old.passthru.checkSrc;
    doCheck = true;
  });
  audio-unit = packages.puppetroid-audio.overridePythonAttrs (old: {
    src = old.passthru.checkSrc;
    doCheck = true;
  });
  adapter-unit = packages.puppetroid-adapter.overridePythonAttrs (old: {
    src = old.passthru.checkSrc;
    doCheck = true;
  });
  kakaotalk-unit = packages.puppetroid-adapter.overridePythonAttrs (old: {
    src = old.passthru.checkSrc;
    doCheck = true;
    unittestFlags = [
      "-s"
      "tests/adapter/kakaotalk"
    ];
  });
  performance = packages.puppetroid-adapter.overridePythonAttrs (old: {
    src = old.passthru.checkSrc;
    doCheck = true;
    unittestFlags = old.unittestFlags ++ [
      "-p"
      "*performance.py"
    ];
  });
  docs-linkcheck = pkgs.callPackage ./docs-linkcheck.nix { };
  access-point-privileges = pkgs.callPackage ./access-point-privileges.nix {
    inherit (lib) nixosSystem;
    module = nixosModules.default;
  };
  # nixbot evaluates the checks in the order of their names and stops handing them out while one takes gigabytes.
  z-module-eval = pkgs.callPackage ./module-eval.nix {
    inherit (lib) nixosSystem;
    module = nixosModules.default;
    kakaotalkModule = nixosModules.kakaotalk;
  };
  spec = pkgs.callPackage ./spec.nix {
    inherit (packages) quint;
  };
  reference = pkgs.callPackage ./reference.nix {
    inherit (packages.reference) pages;
  };
  reference-unit = pkgs.callPackage ./reference-unit.nix { };
  readme = pkgs.callPackage ./readme.nix {
    inherit (lib) nixosSystem;
    module = nixosModules.default;
  };
}
// lib.optionalAttrs pkgs.stdenv.hostPlatform.isLinux rec {
  inherit (packages) pipecat-ai puppetroid-voice;
  voice-unit = packages.puppetroid-voice.overridePythonAttrs (old: {
    src = old.passthru.checkSrc;
    doCheck = true;
    dependencies = [ ];
    dontCheckRuntimeDeps = true;
    pythonImportsCheck = old.passthru.domain;
  });
  voice-session = pkgs.callPackage ./voice-session.nix {
    inherit (packages) pipecat-ai;
    voice-bench = pkgs.callPackage ./voice-bench.nix { };
    name = "voice-session";
    arguments = "-m unittest";
  };
  voice-session-breakages = voice-session.override {
    name = "voice-session-breakages";
    arguments = "breakages.py";
  };
  voice-api-breakages = voice-session.override {
    name = "voice-api-breakages";
    arguments = "api_breakages.py";
  };
}
// lib.optionalAttrs (pkgs.stdenv.hostPlatform.system == "x86_64-linux") {
  audio-bond = androidPkgs.callPackage ./vm/audio-bond.nix {
    module = nixosModules.default;
    inherit (packages) companion-test;
    puppetroid-adapter = adapterLibrary;
  };
  audio-link = pkgs.callPackage ./vm/audio-link.nix {
    module = nixosModules.default;
    inherit (packages) puppetroid;
    puppetroid-adapter = adapterLibrary;
    part = "calls";
  };
  audio-link-classic-bus = pkgs.callPackage ./vm/audio-link.nix {
    module = nixosModules.default;
    inherit (packages) puppetroid;
    puppetroid-adapter = adapterLibrary;
    part = "classic";
  };
  audio-link-faults = pkgs.callPackage ./vm/audio-link.nix {
    module = nixosModules.default;
    inherit (packages) puppetroid;
    puppetroid-adapter = adapterLibrary;
    part = "faults";
  };
  audio-link-waits = pkgs.callPackage ./vm/audio-link.nix {
    module = nixosModules.default;
    inherit (packages) puppetroid;
    puppetroid-adapter = adapterLibrary;
    part = "waits";
  };
  serve = androidPkgs.callPackage ./vm/serve.nix {
    module = nixosModules.default;
  };
  companion = androidPkgs.callPackage ./vm/companion.nix {
    module = nixosModules.default;
    inherit (packages) companion-test;
  };
  companion-calls = androidPkgs.callPackage ./vm/companion.nix {
    module = nixosModules.default;
    inherit (packages) companion-test;
    part = "calls";
  };
  companion-dials = androidPkgs.callPackage ./vm/companion.nix {
    module = nixosModules.default;
    inherit (packages) companion-test;
    part = "dials";
  };
  notifications = androidPkgs.callPackage ./vm/notifications.nix {
    module = nixosModules.default;
    inherit (packages) companion-test;
    puppetroid-adapter = adapterLibrary;
  };
  sms = androidPkgs.callPackage ./vm/sms.nix {
    module = nixosModules.default;
    smsModule = nixosModules.sms;
    inherit (packages) puppetroid-adapter;
  };
  kakaotalk = pkgs.callPackage ./vm/kakaotalk.nix {
    module = nixosModules.default;
    kakaotalkModule = nixosModules.kakaotalk;
  };
  calls = androidPkgs.callPackage ./vm/calls.nix {
    module = nixosModules.default;
    callsModule = nixosModules.calls;
    inherit (packages) companion-test;
    puppetroid-adapter = adapterLibrary;
    part = "owner";
  };
  calls-service = androidPkgs.callPackage ./vm/calls.nix {
    module = nixosModules.default;
    callsModule = nixosModules.calls;
    inherit (packages) companion-test;
    puppetroid-adapter = adapterLibrary;
    part = "service";
  };
  lock = androidPkgs.callPackage ./vm/lock.nix {
    module = nixosModules.default;
    inherit (packages) companion-test;
    puppetroid-adapter = adapterLibrary;
  };
  uiautomator = androidPkgs.callPackage ./vm/uiautomator.nix {
    inherit (packages) companion-test uiautomator;
  };
  companion-unit = packages.companion.overrideAttrs { doCheck = true; };
  uiautomator-unit = packages.uiautomator.overrideAttrs { doCheck = true; };
  uiautomator-contract = androidPkgs.callPackage ./uiautomator-contract.nix {
    inherit (packages) uiautomator;
  };
  access-point = pkgs.callPackage ./vm/access-point.nix {
    module = nixosModules.default;
  };
  chat = androidPkgs.callPackage ./vm/chat.nix {
    module = nixosModules.default;
    inherit (packages) companion-test puppetroid-adapter;
  };
  operators = androidPkgs.callPackage ./vm/operators.nix {
    module = nixosModules.default;
    inherit (packages) companion-test puppetroid-adapter;
  };
  mcp = androidPkgs.callPackage ./vm/mcp.nix {
    module = nixosModules.default;
    inherit (packages) companion-test;
    puppetroid-adapter = adapterLibrary;
  };
  share = androidPkgs.callPackage ./vm/share.nix {
    module = nixosModules.default;
    inherit (packages) companion-test;
    puppetroid-adapter = adapterLibrary;
  };
  lease = androidPkgs.callPackage ./vm/lease.nix {
    module = nixosModules.default;
    inherit (packages) companion-test puppetroid;
    puppetroid-adapter = adapterLibrary;
  };
}
