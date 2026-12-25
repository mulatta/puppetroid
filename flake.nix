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
          puppetroid-calls = pkgsFor.${system}.callPackage ./nix/packages/calls.nix { };
          puppetroid-sms-hermes = pkgsFor.${system}.callPackage ./nix/packages/hermes-chat.nix {
            inherit puppetroid-adapter;
            channel = "puppetroid-sms";
            manifest = ./hermes/puppetroid-sms/plugin.yaml;
          };
          puppetroid-audio = pkgsFor.${system}.callPackage ./nix/packages/audio.nix { };
          quint = pkgsFor.${system}.callPackage ./nix/packages/quint.nix { };
          reference = pkgsFor.${system}.callPackage ./nix/packages/reference {
            inherit (lib) nixosSystem;
            module = self.nixosModules.default;
          };
        }
        // lib.optionalAttrs (lib.hasSuffix "-linux" system) {
          bluealsa = pkgsFor.${system}.callPackage ./nix/packages/bluealsa.nix { };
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

      devShells = eachSystem (system: {
        default = import ./nix/devshell.nix {
          inherit (pkgsFor.${system}) pkgs;
          formatter = formatter.${system};
        };
      });
    in
    {
      inherit packages devShells formatter;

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
        {
          devshell-default = devShells.${system}.default;
          puppetroid = packages.${system}.puppetroid;
          puppetroid-adapter = packages.${system}.puppetroid-adapter;
          puppetroid-sms = packages.${system}.puppetroid-sms;
          puppetroid-calls = packages.${system}.puppetroid-calls;
          puppetroid-sms-hermes = packages.${system}.puppetroid-sms-hermes;
          hermes-unit = packages.${system}.puppetroid-sms-hermes.overrideAttrs { doCheck = true; };
          calls-unit = pkgsFor.${system}.callPackage ./nix/checks/calls-unit.nix { };
          puppetroid-audio = packages.${system}.puppetroid-audio;
          unit = packages.${system}.puppetroid.overridePythonAttrs (old: {
            src = old.passthru.checkSrc;
            doCheck = true;
          });
          audio-unit = packages.${system}.puppetroid-audio.overridePythonAttrs (old: {
            src = old.passthru.checkSrc;
            doCheck = true;
          });
          adapter-unit = packages.${system}.puppetroid-adapter.overridePythonAttrs (old: {
            src = old.passthru.checkSrc;
            doCheck = true;
          });
          performance = packages.${system}.puppetroid-adapter.overridePythonAttrs (old: {
            src = old.passthru.checkSrc;
            doCheck = true;
            unittestFlags = old.unittestFlags ++ [
              "-p"
              "*performance.py"
            ];
          });
          formatting = formatter.${system}.check self;
          docs-linkcheck = pkgsFor.${system}.callPackage ./nix/checks/docs-linkcheck.nix { };
          access-point-privileges = pkgsFor.${system}.callPackage ./nix/checks/access-point-privileges.nix {
            inherit (lib) nixosSystem;
            module = self.nixosModules.default;
          };
          module-eval = pkgsFor.${system}.callPackage ./nix/checks/module-eval.nix {
            inherit (lib) nixosSystem;
            module = self.nixosModules.default;
          };
          spec = pkgsFor.${system}.callPackage ./nix/checks/spec.nix {
            inherit (packages.${system}) quint;
          };
          reference = pkgsFor.${system}.callPackage ./nix/checks/reference.nix {
            inherit (packages.${system}.reference) pages;
          };
          reference-unit = pkgsFor.${system}.callPackage ./nix/checks/reference-unit.nix { };
        }
        // lib.optionalAttrs (system == "x86_64-linux") {
          audio-bond = (androidPkgsFor system).callPackage ./nix/checks/vm/audio-bond.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test puppetroid-adapter;
          };
          audio-link = pkgsFor.${system}.callPackage ./nix/checks/vm/audio-link.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) puppetroid puppetroid-adapter;
            part = "calls";
          };
          audio-link-classic-bus = pkgsFor.${system}.callPackage ./nix/checks/vm/audio-link.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) puppetroid puppetroid-adapter;
            part = "classic";
          };
          audio-link-faults = pkgsFor.${system}.callPackage ./nix/checks/vm/audio-link.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) puppetroid puppetroid-adapter;
            part = "faults";
          };
          audio-link-waits = pkgsFor.${system}.callPackage ./nix/checks/vm/audio-link.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) puppetroid puppetroid-adapter;
            part = "waits";
          };
          serve = (androidPkgsFor system).callPackage ./nix/checks/vm/serve.nix {
            module = self.nixosModules.default;
          };
          companion = (androidPkgsFor system).callPackage ./nix/checks/vm/companion.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test;
          };
          notifications = (androidPkgsFor system).callPackage ./nix/checks/vm/notifications.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test puppetroid-adapter;
          };
          sms = (androidPkgsFor system).callPackage ./nix/checks/vm/sms.nix {
            module = self.nixosModules.default;
            smsModule = self.nixosModules.sms;
            inherit (packages.${system}) puppetroid-adapter;
          };
          calls = (androidPkgsFor system).callPackage ./nix/checks/vm/calls.nix {
            module = self.nixosModules.default;
            callsModule = self.nixosModules.calls;
            inherit (packages.${system}) companion-test puppetroid-adapter;
          };
          lock = (androidPkgsFor system).callPackage ./nix/checks/vm/lock.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test puppetroid-adapter;
          };
          uiautomator = (androidPkgsFor system).callPackage ./nix/checks/vm/uiautomator.nix {
            inherit (packages.${system}) companion-test uiautomator;
          };
          uiautomator-unit = packages.${system}.uiautomator.overrideAttrs { doCheck = true; };
          uiautomator-contract = (androidPkgsFor system).callPackage ./nix/checks/uiautomator-contract.nix {
            inherit (packages.${system}) uiautomator;
          };
          access-point = pkgsFor.${system}.callPackage ./nix/checks/vm/access-point.nix {
            module = self.nixosModules.default;
          };
          chat = (androidPkgsFor system).callPackage ./nix/checks/vm/chat.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test puppetroid-adapter;
          };
          operators = (androidPkgsFor system).callPackage ./nix/checks/vm/operators.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test puppetroid-adapter;
          };
          mcp = (androidPkgsFor system).callPackage ./nix/checks/vm/mcp.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test puppetroid-adapter;
          };
          lease = (androidPkgsFor system).callPackage ./nix/checks/vm/lease.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test puppetroid puppetroid-adapter;
          };
        }
      );
    };
}
