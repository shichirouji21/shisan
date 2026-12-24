{
  description = "Shisan: crypto portfolio value and current staking rewards in the terminal";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    # The pinned nixpkgs no longer supports x86_64-darwin.
    flake-utils.lib.eachSystem [ "aarch64-darwin" "x86_64-linux" "aarch64-linux" ] (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};
        shisan = import ./nix/package.nix { inherit pkgs; };
      in
      {
        packages.default = shisan.package;

        apps.default = {
          type = "app";
          program = "${shisan.package}/bin/shisan";
          meta.description = "Show crypto portfolio value and current staking rewards";
        };

        devShells.default = pkgs.mkShell {
          packages = [ shisan.developmentGhc pkgs.cabal-install ];
        };

        # The package build runs the test suite.
        checks.default = shisan.package;
      });
}
