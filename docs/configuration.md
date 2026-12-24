# Configuration

How to tell shisan what you hold. The file is read on every run and is never changed.

## Where the file is

`$XDG_CONFIG_HOME/shisan/config.toml` if that variable holds an absolute path, otherwise `~/.config/shisan/config.toml`.

To start from the example in the repository:

```sh
mkdir -p ~/.config/shisan
cp config.example.toml ~/.config/shisan/config.toml
```

The addresses in the example are made of repeated bytes and belong to nobody. Replace them, and delete the tables you do not need. Used as it is, the example gives an INCOMPLETE total, because no stake is behind its `staked_principal` values.

## Tables

The file is [TOML](https://toml.io/) with one table for each coin, named by its ticker. The table on the screen has the same order. Upper and lower case make no difference, so `[btc]` and `[BTC]` are the same coin and cannot both appear.

A table has either an `address` or a `manual_amount`.

| Key | Where | Meaning |
|---|---|---|
| `address` | BTC, ETH, SOL, ADA, DOT, ATOM, ALGO | your public address |
| `staked_principal` | ETH, SOL, ALGO, beside `address` | what you have staked and not taken out again; see [Rewards and principal](rewards-and-principal.md) |
| `staking_address` | SOL, beside `address` | the stake accounts to read, instead of searching for them: one string or a list |
| `manual_amount` | any coin, without `address` | everything you hold, rewards included |
| `manual_rewards` | beside `manual_amount` | how much of it is reward; never added to it |
| `price_id` | beside `manual_amount` | the CoinPaprika identifier that prices the coin |

A key that is unknown, or that would have no effect in its table, is an error. That way a misspelt key cannot be ignored silently.

## Addresses

Only mainnet addresses are accepted. Where the format has a checksum, it is verified.

| Coin | Accepted |
|---|---|
| BTC | `1...`, `3...`, `bc1...`; no extended public keys |
| ETH | `0x` and 40 hexadecimal digits; in mixed case the checksum must be right |
| SOL | base58 of 32 bytes; use the wallet's address, since the address of a stake or token account is only noticed when it is read |
| ADA | `addr1...` or `stake1...`; no Byron and no pointer addresses |
| DOT | the Polkadot format, starting with `1` |
| ATOM | `cosmos1...`, not a validator address |
| ALGO | 58 characters |

## Amounts

Put amounts in quotes: `"1.25"`. Whole numbers may stand without them. A number such as `1.25` without quotes is refused, because TOML would turn it into a binary fraction before shisan could read it exactly.

Amounts cannot be negative. `staked_principal` must be above zero; if you have nothing staked, remove the key. It cannot have more decimals than the coin has.

## Coins entered by hand

```toml
[AVAX]
manual_amount = "100"
manual_rewards = "1"
price_id = "avax-avalanche"
```

This is 100 AVAX in all, of which 1 is reward. Shisan does not check either figure against a chain. The seven supported coins can be entered by hand as well.

Without `price_id`, shisan looks for active coins on CoinPaprika with exactly this ticker:

- If there is one, it is used. The output names its identifier and shows the line to add if you want to keep it.
- If there are several, none is chosen. The price is unavailable, and the message lists up to three identifiers. Set `price_id` to the right one.
- If there is none, the price is unavailable.

Check the identifier once. If CoinPaprika does not list your token, another coin with the same ticker can be the only match.

## Errors

Shisan checks the whole file before it asks anyone anything, and reports every problem it finds with its line:

```text
shisan: ~/.config/shisan/config.toml:2: [BTC] address: expected a Bitcoin mainnet address (1..., 3... or bc1...)
shisan: ~/.config/shisan/config.toml:3: [ETH] needs an address or a manual_amount
```

The messages never repeat a value from the file, so they can be shared. The exit status is 2.
