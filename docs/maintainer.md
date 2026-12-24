# Maintainer guide

How shisan is built, tested and checked against the real networks.

## Structure

The program observes, decides and prints, in that order.

| Part | Modules under `src/Shisan` |
|---|---|
| Actions: network, clock, files, terminal | `Http`, `Gather`, and `World` in `App` |
| Requests and answers as data | `Fetch` |
| One adapter for each chain | `Chain/*` |
| Prices and exchange rates | `Market` |
| Accounting: parts, rewards, totals, gaps | `Report` |
| Configuration and command line | `Config`, `Cli`, `Address` |
| Output | `Render`, `Decimal` |
| Formats and hashes | `Base58`, `Bech32`, `Bytes`, `Abi`, `XxHash` |

The code follows these rules:

- An adapter gets the function that performs a request as an argument and works in any monad. It can do nothing but ask, and the tests run it on constructed answers.
- An adapter returns parts that do not overlap. A part it could not establish is `Missing`, with a reason. There are no default values in the decoders.
- Reasons are written in this program. Text from a provider never reaches the output.
- Quantities are integers in base units or rationals. No module uses `Double` or `Float`, and a test checks that.
- The time limit waits for results, not for threads, so a name lookup that hangs cannot hold up the run.

What each figure means, and when it stops meaning that, is listed in [Protocol states](protocol-states.md). Keep that page in step with the adapters: each row has a source and a test.

## Build and test

```sh
nix flake check -L
nix build -L
```

Building the package runs the test suite. For development, use the shell of the flake, which has GHC, Cabal and all libraries:

```sh
nix develop -c cabal test all --offline
```

`cabal.project` turns package repositories off, so nothing is downloaded from Hackage. The tests need no network. They use servers on the loopback interface with certificates made for the run, and they start the built program without a usable CA bundle, so that it cannot contact anyone.

Expected tables are in `test/golden`. After an intended change, write them anew and check the difference by hand:

```sh
SHISAN_GOLDEN=write nix develop -c cabal test all --offline
git diff test/golden
```

Test data keeps the structure of real answers, with made-up amounts and addresses of repeated bytes. Every field that an adapter must not use is nonzero and different from the ones it must use. Do not commit captured answers or real addresses.

Two workflows run on every pull request:

- **CI** runs the commands above on Linux x86-64, Linux ARM64 and macOS ARM64. It asks no provider.
- **The release workflow** builds the release archives for the same three systems and checks them. Its last check is live: on each system the packaged program asks all nine providers, with the synthetic addresses of `config.example.toml`. This shows that they are reached with verified certificates, and not that figures are right. A run can fail because a provider does. [The packaging notes](../.github/scripts/release/README.md#what-is-checked) say how to tell that from a defect.

A provider that blocks the runners or objects to these requests is a reason to change that check, not to repeat it.

## Live checks

Constructed answers cannot show that a provider still answers as expected. Before a release, and when a provider or a protocol changes:

1. Write a configuration outside the repository with public addresses that are nobody's private ones, such as those of foundations, exchanges or validators.
2. Run the built program with it:

   ```sh
   XDG_CONFIG_HOME=/path/to/checks ./result/bin/shisan
   ```

3. Compare each coin with an independent view of the same address: a block explorer with its own index, or what the chain paid in a withdrawal that you can look up. A second node with the same raw answer shows nothing new.
4. Leave a second between requests if you query a provider yourself. If it answers 429 or 403, stop.

Keep addresses and results out of the repository, out of issues and out of CI logs.

Useful comparisons: another explorer for BTC, ADA and DOT; for ATOM a withdrawal and the outstanding reward one block before it; for SOL the inflation rewards of a stake account since its first deposit; for ALGO the pool's own `staked` total; for ETH the amount that a claim paid.

## Releases

The version is in `shisan.cabal` and nowhere else in the code. The README, the changelog, [Installation](installation.md) and three tests repeat it, and the release workflow compares them.

[Releasing](releasing.md) has the steps from an accepted commit to a verified release. [The packaging notes](../.github/scripts/release/README.md) say how the archives are built, whose code is in them, and how to change an input. The release build has its own set of packages in `.github/scripts/release/packages.lock.tsv`, at the versions of the pinned nixpkgs. When `flake.lock` changes, change that lock as well.
