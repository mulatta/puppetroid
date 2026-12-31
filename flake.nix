{
  description = "Puppetroid";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs =
    {
      self,
      nixpkgs,
    }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];

      inherit (nixpkgs) lib;

      eachSystem = lib.genAttrs systems;

      pkgsFor = eachSystem (system: import nixpkgs { inherit system; });

      androidPkgsFor =
        system:
        import nixpkgs {
          inherit system;
          config = {
            allowUnfree = true;
            android_sdk.accept_license = true;
          };
        };

      apkSystems = [
        "x86_64-linux"
        "aarch64-darwin"
      ];

      formatter = eachSystem (system: pkgsFor.${system}.treefmt.withConfig ./nix/treefmt.nix);

      packages = eachSystem (
        system:
        rec {
          puppetroid = pkgsFor.${system}.callPackage ./nix/packages/puppetroid.nix { };
          default = puppetroid;
          puppetroid-adapter = pkgsFor.${system}.callPackage ./nix/packages/adapter.nix { };
          puppetroid-sms = pkgsFor.${system}.callPackage ./nix/packages/sms.nix {
            inherit puppetroid-adapter;
          };
          puppetroid-kakaotalk = pkgsFor.${system}.callPackage ./nix/packages/kakaotalk.nix {
            inherit puppetroid-adapter;
          };
          puppetroid-client = pkgsFor.${system}.callPackage ./nix/packages/client.nix { };
          puppetroid-calls = pkgsFor.${system}.callPackage ./nix/packages/calls.nix { };
          puppetroid-sms-hermes = pkgsFor.${system}.callPackage ./nix/packages/hermes-chat.nix {
            inherit puppetroid-adapter;
            channel = "puppetroid-sms";
            manifest = ./hermes/puppetroid-sms/plugin.yaml;
          };
          puppetroid-kakaotalk-hermes = pkgsFor.${system}.callPackage ./nix/packages/hermes-chat.nix {
            inherit puppetroid-adapter;
            channel = "puppetroid-kakaotalk";
            manifest = ./hermes/puppetroid-kakaotalk/plugin.yaml;
          };
          puppetroid-audio = pkgsFor.${system}.callPackage ./nix/packages/audio.nix { };
          quint = pkgsFor.${system}.callPackage ./nix/packages/quint.nix { };
          reference = pkgsFor.${system}.callPackage ./nix/packages/reference {
            inherit (lib) nixosSystem;
            module = self.nixosModules.default;
          };
        }
        // lib.optionalAttrs (lib.hasSuffix "-linux" system) rec {
          bluealsa = pkgsFor.${system}.callPackage ./nix/packages/bluealsa.nix { };
          pipecat-ai = pkgsFor.${system}.python3Packages.callPackage ./nix/packages/pipecat-ai.nix { };
          puppetroid-voice = pkgsFor.${system}.callPackage ./nix/packages/voice.nix {
            inherit pipecat-ai;
          };
        }
        // lib.optionalAttrs (lib.elem system apkSystems) {
          companion = (androidPkgsFor system).callPackage ./nix/packages/companion.nix { };
          companion-test = (androidPkgsFor system).callPackage ./nix/packages/companion.nix {
            pname = "puppetroid-companion-test";
            app = ./android/companion/testapp;
            testKeystore = ./android/companion/test.keystore;
          };
          uiautomator = (androidPkgsFor system).callPackage ./nix/packages/uiautomator/default.nix { };
        }
      );

      breakages = eachSystem (
        system:
        import ./nix/checks/breakages.nix {
          inherit lib;
          pkgs = pkgsFor.${system};
          packages = packages.${system};
        }
      );

      devShells = eachSystem (system: {
        default = import ./nix/devshell.nix {
          inherit (pkgsFor.${system}) pkgs;
          formatter = formatter.${system};
        };
      });
    in
    {
      inherit packages devShells formatter;
      legacyPackages = breakages;

      herculesCI.onSchedule.breakages = {
        when.hour = 18;
        # nixbot builds the inputs of an mkDerivation effect on each pull request, and only evaluates a plain derivation.
        outputs.effects = lib.mapAttrs (
          name: breakage:
          derivation {
            inherit name breakage;
            system = "x86_64-linux";
            builder = pkgsFor.x86_64-linux.runtimeShell;
            args = [
              "-c"
              "echo each breakage was noticed"
            ];
            outputs = [ "out" ];
            isEffect = true;
          }
        ) breakages.x86_64-linux;
      };

      nixosModules.default =
        { pkgs, ... }:
        {
          imports = [ ./nix/modules/default.nix ];
          puppetroid.package = lib.mkDefault packages.${pkgs.stdenv.hostPlatform.system}.puppetroid;
          puppetroid.audioHelper.package =
            lib.mkDefault
              packages.${pkgs.stdenv.hostPlatform.system}.puppetroid-audio;
          puppetroid.companion.apk = lib.mkDefault packages.x86_64-linux.companion;
          puppetroid.uiautomator.apk = lib.mkDefault packages.x86_64-linux.uiautomator;
        };

      nixosModules.sms =
        { pkgs, ... }:
        {
          puppetroid.adapters.sms = {
            package = lib.mkDefault packages.${pkgs.stdenv.hostPlatform.system}.puppetroid-sms;
            claims = [ "sms" ];
          };
        };

      nixosModules.kakaotalk =
        { config, pkgs, ... }:
        {
          puppetroid.adapters.kakaotalk = {
            package = lib.mkDefault packages.${pkgs.stdenv.hostPlatform.system}.puppetroid-kakaotalk;
            claims = [ "notifications/com.kakao.talk" ];
            grants = lib.mkIf config.puppetroid.adapters.kakaotalk.chat.sendFiles {
              share.app = "com.kakao.talk";
            };
            requires.apps."com.kakao.talk" = {
              state = "installed";
              permissions."android.permission.POST_NOTIFICATIONS" = "grant";
            };
          };
        };

      nixosModules.calls =
        { pkgs, ... }:
        {
          puppetroid.adapters.calls = {
            package = lib.mkDefault packages.${pkgs.stdenv.hostPlatform.system}.puppetroid-calls;
            claims = [ "calls" ];
          };
        };

      checks = eachSystem (
        system:
        import ./nix/checks {
          inherit lib;
          inherit (self) nixosModules;
          pkgs = pkgsFor.${system};
          androidPkgs = androidPkgsFor system;
          packages = packages.${system};
          devshell = devShells.${system}.default;
          formatting = formatter.${system}.check self;
        }
      );
    };
}
