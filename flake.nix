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

      formatter = eachSystem (system: pkgsFor.${system}.treefmt.withConfig ./nix/treefmt.nix);

      packages = eachSystem (system: rec {
        puppetroid = pkgsFor.${system}.callPackage ./nix/package.nix { };
        default = puppetroid;
        quint = pkgsFor.${system}.callPackage ./nix/quint.nix { };
      });

      devShells = eachSystem (system: {
        default = import ./nix/devshell.nix {
          inherit (pkgsFor.${system}) pkgs;
          formatter = formatter.${system};
        };
      });
    in
    {
      inherit packages devShells formatter;

      checks = eachSystem (system: {
        devshell-default = devShells.${system}.default;
        puppetroid = packages.${system}.puppetroid;
        formatting = formatter.${system}.check self;
        spec = pkgsFor.${system}.callPackage ./nix/spec.nix {
          inherit (packages.${system}) quint;
        };
      });
    };
}
