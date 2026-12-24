# The Shisan package, built from the Haskell package set of the given
# nixpkgs. No import-from-derivation: the Haskell derivation is written out
# here, and the version is read from the cabal file, its only home.
{ pkgs }:
let
  lib = pkgs.lib;
  hp = pkgs.haskellPackages;
  root = ../.;

  cabalFile = builtins.readFile ../shisan.cabal;
  version = builtins.head (builtins.match ".*\nversion:[ ]*([0-9.]+)\n.*" cabalFile);

  # Only what the package needs, so that a change to the documentation site
  # or the CI workflow does not rebuild it.
  files = [ "shisan.cabal" "LICENSE" "config.example.toml" ];
  directories = [ "app" "cbits" "src" "test" ];
  src = lib.cleanSourceWith {
    src = root;
    filter = path: _type:
      let rel = lib.removePrefix (toString root + "/") (toString path);
      in builtins.elem rel (files ++ directories)
        || lib.any (dir: lib.hasPrefix (dir + "/") rel) directories;
  };

  # Haskell dependencies, shared with the development shell.
  libraryDeps = p: with p; [ aeson bytestring case-insensitive containers crypton crypton-connection crypton-x509-store http-client http-client-tls http-types memory scientific text time tls toml-parser transformers ];
  testDeps = p: with p; [ crypton-x509 directory filepath hourglass network process tasty tasty-hunit tasty-quickcheck temporary ];

  # The library, the executable and the test suite. The test suite runs in
  # this build; the executable is linked without Haskell shared libraries,
  # so neither GHC nor its libraries are in the runtime closure.
  package = pkgs.haskell.lib.justStaticExecutables (hp.callPackage ({ mkDerivation }: mkDerivation {
    pname = "shisan";
    inherit version src;
    isLibrary = true;
    isExecutable = true;
    libraryHaskellDepends = [ hp.base ] ++ libraryDeps hp;
    executableHaskellDepends = [ hp.base ];
    testHaskellDepends = [ hp.base ] ++ libraryDeps hp ++ testDeps hp;
    doCheck = true;
    # Executable-level tests start the program built in this derivation.
    preCheck = ''
      export SHISAN_EXE="$PWD/dist/build/shisan/shisan"
      export TERM=dumb
    '';
    testFlags = [ "--color=never" ];
    description = "Crypto portfolio value and current staking rewards in the terminal";
    homepage = "https://github.com/shichirouji21/shisan";
    license = lib.licenses.mit;
    mainProgram = "shisan";
  }) { });
in
{
  inherit package version;
  developmentGhc = hp.ghcWithPackages (p: libraryDeps p ++ testDeps p);
}
