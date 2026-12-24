<div align="center">

# Shisan

[![Version 1.0.0](https://img.shields.io/badge/version-1.0.0-blue)](CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**What your crypto is worth now, and what your staking has earned.**

Shisan (資産, "assets") is a read-only command-line program for people who keep their coins in their own wallets. It reads public addresses, never keys.

</div>

## ✨ Why Shisan?

- **One command, one table.** `shisan` fetches holdings and prices and prints the total in US dollars or another currency.
- **Staking included.** Bitcoin, Ethereum, Solana, Cardano, Polkadot, Cosmos Hub and Algorand are read from the chain, with stake and rewards that are not yet withdrawn. Any other coin can be entered by hand.
- **Honest about gaps.** A figure that could not be read is shown as unavailable, never as zero, and the total is marked INCOMPLETE.
- **No accounts, no API keys.** All sources are public. Nothing is signed, sent to a chain or stored.
- **Exact arithmetic.** Amounts, prices and values are never rounded before they are printed.

The figures in this example are made up:

```text
╭──────┬──────────────┬───────────┬─────────────┬─────────╮
│ coin │       amount │ price USD │   value USD │  reward │
├──────┼──────────────┼───────────┼─────────────┼─────────┤
│ BTC  │        1.25  │ 50,000.00 │  62,500.00  │    n/a  │
│ ETH  │       10.65‡ │  3,000.00 │  31,950.00‡ │    0.1* │
│ SOL  │ 17.00362748  │    200.00 │   3,400.73  │ 0.0005* │
│ ADA  │        5.25  │      2.00 │      10.50  │   0.25  │
│ DOT  │        21.3  │      5.00 │     106.50  │    0.3  │
│ ATOM │      16.967  │      4.00 │      67.87  │  0.078  │
│ ALGO │         601  │      3.00 │   1,803.00  │    120† │
│ AVAX │         100  │     20.00 │   2,000.00  │      1  │
├──────┴──────────────┴───────────┼─────────────┼─────────┤
│ total                           │ 101,838.59‡ │         │
╰─────────────────────────────────┴─────────────┴─────────╯
```

The signs after some figures are explained below the table in every run.

## ⚙️ Tech Stack

- **Language:** Haskell
- **Toolchain:** GHC · Cabal
- **Build & packaging:** Nix

## 🔗 Dependencies

- **Internet access** to the [public data sources](docs/data-sources-and-privacy.md).
- **A CA bundle** in one of the usual system places, or named by `SSL_CERT_FILE`.

The Nix package brings everything else.

## 🖥️ Supported Platforms

- **macOS:** Apple Silicon (ARM64), built and tested.
- **Linux:** x86-64, built and tested. The flake also offers ARM64, which has not been tested yet.

Intel Macs are not covered, because the pinned nixpkgs no longer supports them. There are no prebuilt binaries yet; they are planned.

## 📦 Install

### Without installing (Nix)

```sh
nix run github:shichirouji21/shisan -- --help
```

### Declarative (Nix)

Add the flake as an input and its package to your NixOS or nix-darwin configuration:

```nix
{
  inputs.shisan.url = "github:shichirouji21/shisan";

  # in a module that receives `inputs` and `pkgs`:
  environment.systemPackages = [
    inputs.shisan.packages.${pkgs.stdenv.hostPlatform.system}.default
  ];
}
```

## 🛠️ Build from Source

```sh
git clone https://github.com/shichirouji21/shisan.git
cd shisan
nix build
./result/bin/shisan --version
```

## ⌨️ Usage

Create `~/.config/shisan/config.toml` with one table for each coin. [`config.example.toml`](config.example.toml) shows every kind of table.

```toml
[BTC]
address = "bc1qzyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3h8ffkz"

[ETH]
address = "0x2222222222222222222222222222222222222222"
staked_principal = "1.00"

[AVAX]
manual_amount = "100"
```

```sh
shisan                           # the portfolio in US dollars
shisan --rewards                 # only the current staking rewards
shisan --currency DKK            # in another currency
shisan --rewards --currency JPY  # both
```

Before you rely on the figures:

- **One address for each coin.** Bitcoin wallets in particular use many addresses. Shisan cannot see the others.
- **`staked_principal` is your own figure.** Ethereum and Solana keep no record of rewards, so shisan subtracts what you say you staked. If that is wrong, the reward is wrong.
- **INCOMPLETE means what it says.** Something could not be read, and the lines below the table say what. The exit status is then 3.
- **Never enter a private key or a seed phrase.** Shisan does not need one and has no place for it.

Prices come from CoinPaprika's free plan, which is for personal use only.

## 📚 Documentation

- [Configuration](docs/configuration.md): the file, every key, and how to fix an error.
- [Usage](docs/usage.md): options, how to read the table, exit statuses.
- [Coins and staking](docs/coins-and-staking.md): what is counted for each coin, and what is not.
- [Rewards and principal](docs/rewards-and-principal.md): what counts as a current reward, and how to keep `staked_principal` right.
- [Data sources and privacy](docs/data-sources-and-privacy.md): who is asked, what they learn, their terms.
- [Maintainer guide](docs/maintainer.md): structure, tests, live checks.
- [Protocol states](docs/protocol-states.md): when a figure stops meaning what it normally means.

## ⚖️ License

[MIT](LICENSE)
