# What the nixpkgs of flake.lock has of the packages in packages.lock.tsv, for `lock.py compare`:
#   nix eval --json --impure --file nixpkgs.nix | python3 -m json.tool --sort-keys > nixpkgs.json
let
  locked = (builtins.fromJSON (builtins.readFile ../../../flake.lock)).nodes.nixpkgs.locked;
  pkgs = import (builtins.fetchTree locked) { config = { }; overlays = [ ]; };
  haskell = pkgs.haskellPackages;
  lines = builtins.filter (l: builtins.isString l && builtins.match "[^#].*" l != null) (builtins.split "\n" (builtins.readFile ./packages.lock.tsv));
  names = map (l: builtins.head (builtins.split "\t" l)) lines;
  hex = hash: builtins.convertHash { inherit hash; hashAlgo = "sha256"; toHashFormat = "base16"; };
  describe = name:
    let p = haskell.${name}; written = p.override { mkDerivation = a: a; };
    in { version = p.version; source = hex p.src.outputHash; revision = pkgs.lib.toInt (written.revision or "0"); };
in {
  rev = locked.rev;
  packages = pkgs.lib.genAttrs (builtins.filter (n: (haskell.${n} or null) != null) names) describe;
  # What the Nix package takes from outside the Haskell packages.
  ghc = haskell.ghc.version;
  zlib = pkgs.zlib.version;
  gmp = pkgs.gmp.version;
}
