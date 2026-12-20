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
          puppetroid = pkgsFor.${system}.callPackage ./nix/package.nix { };
          default = puppetroid;
          puppetroid-adapter = pkgsFor.${system}.callPackage ./nix/adapter.nix { };
          quint = pkgsFor.${system}.callPackage ./nix/quint.nix { };
        }
        // lib.optionalAttrs (lib.elem system apkSystems) {
          companion = (androidPkgsFor system).callPackage ./nix/companion.nix { };
          companion-test = (androidPkgsFor system).callPackage ./nix/companion.nix {
            pname = "puppetroid-companion-test";
            app = ./companion/testapp;
            testKeystore = ./companion/test.keystore;
          };
          uiautomator = (androidPkgsFor system).callPackage ./nix/uiautomator.nix { };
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
          imports = [ ./nix/module.nix ];
          puppetroid.package = lib.mkDefault packages.${pkgs.stdenv.hostPlatform.system}.puppetroid;
          puppetroid.companion.apk = lib.mkDefault packages.x86_64-linux.companion;
          puppetroid.uiautomator.apk = lib.mkDefault packages.x86_64-linux.uiautomator;
        };

      checks = eachSystem (
        system:
        {
          devshell-default = devShells.${system}.default;
          puppetroid = packages.${system}.puppetroid;
          puppetroid-adapter = packages.${system}.puppetroid-adapter;
          formatting = formatter.${system}.check self;
          access-point-privileges = pkgsFor.${system}.callPackage ./nix/access-point-privileges.nix {
            inherit (lib) nixosSystem;
            module = self.nixosModules.default;
          };
          module-eval = pkgsFor.${system}.callPackage ./nix/module-eval.nix {
            inherit (lib) nixosSystem;
            module = self.nixosModules.default;
          };
          spec = pkgsFor.${system}.callPackage ./nix/spec.nix {
            inherit (packages.${system}) quint;
          };
        }
        // lib.optionalAttrs (system == "x86_64-linux") {
          serve = (androidPkgsFor system).callPackage ./nix/test.nix {
            module = self.nixosModules.default;
          };
          companion = (androidPkgsFor system).callPackage ./nix/companion-check.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test;
          };
          notifications = (androidPkgsFor system).callPackage ./nix/notifications-test.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test puppetroid-adapter;
          };
          sms = (androidPkgsFor system).callPackage ./nix/sms-test.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) puppetroid-adapter;
          };
          lock = (androidPkgsFor system).callPackage ./nix/lock-test.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test puppetroid-adapter;
          };
          uiautomator = (androidPkgsFor system).callPackage ./nix/uiautomator-test.nix {
            inherit (packages.${system}) companion-test uiautomator;
          };
          uiautomator-wire = (androidPkgsFor system).callPackage ./nix/uiautomator-wire.nix {
            inherit (packages.${system}) uiautomator;
          };
          access-point = pkgsFor.${system}.callPackage ./nix/access-point-test.nix {
            module = self.nixosModules.default;
          };
          chat = pkgsFor.${system}.callPackage ./nix/chat-test.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) puppetroid-adapter;
          };
          operators = (androidPkgsFor system).callPackage ./nix/operators-test.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test puppetroid-adapter;
          };
          lease = (androidPkgsFor system).callPackage ./nix/lease-test.nix {
            module = self.nixosModules.default;
            inherit (packages.${system}) companion-test puppetroid puppetroid-adapter;
          };
        }
      );
    };
}
