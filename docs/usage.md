# Usage

The options, how to read the output, and what the exit status means.

```text
shisan [--rewards] [--currency CODE]
shisan --version
shisan --help
```

| Option | Effect |
|---|---|
| none | the portfolio, in US dollars |
| `--rewards` | only the current staking rewards and their value |
| `--currency CODE` | another currency, such as `DKK` or `JPY`; upper or lower case |
| `--version` | print the version |
| `--help`, `-h` | print a short help |

`--currency` offers the currencies of the European Central Bank's reference rates. A code that is not among them prints the list.

## Reading the table

In the portfolio, **amount** is everything you hold of a coin, stake and claimable rewards included. **reward** says how much staking reward has accumulated and is not yet withdrawn. It is a remark on the amount and is not added to it again.

`--rewards` has a row for each coin that can have a reward. The total is money; amounts of different coins are never added up.

A cell without a plain figure says one of these:

| Cell | Meaning |
|---|---|
| `0` | read, and there is nothing |
| `unavailable` | not known; a line below the table says why |
| `n/a` | this position earns no staking reward |
| `12.5 partial` | the sum of what could be read; something is missing |
| `<0.01` | more than zero, but less than the last digit shown |

Some figures carry a sign, and so does a total that contains them:

| Sign | Meaning |
|---|---|
| `*` | computed from your `staked_principal` |
| `†` | counts a partial unstake from an Algorand pool as principal first |
| `‡` | includes a pending Ethereum exit at its highest possible amount |
| `~` | the price quote is more than an hour old |

Below the table, a line that starts with `!` names a gap in the total. A line that starts with `-` is information. Then come the signs in use, the time of the price quotes, and the exchange rate with its date. The rate is a daily one, so it is usually older than the prices, and older still after a weekend or a holiday.

## Incomplete totals

If a figure that the total depends on is unknown, the total is marked `INCOMPLETE`. It then adds up only what is known, including the known part of a `partial` row. The real total is usually higher.

The portfolio depends on every amount, every price and the exchange rate. The rewards view depends on every reward in it, its price and the exchange rate.

An Ethereum or Solana stake without `staked_principal` has a known amount and an unknown reward. The portfolio is then complete and exits with 0, although the reward cell says `unavailable`. `shisan --rewards` with the same file is INCOMPLETE and exits with 3. Set `staked_principal` to fill the cell.

## Exit status

| Status | Meaning |
|---|---|
| 0 | the total is complete, or no coin can have a reward |
| 1 | wrong option, or a currency that is not offered |
| 2 | a problem with the configuration; nothing was fetched |
| 3 | the table was printed, and the total is INCOMPLETE |
| 4 | internal error |

## How numbers are written

Everything is computed exactly and rounded once, when it is printed: to the nearest digit, halves up. The total is rounded by itself, so it can differ in the last digit from the sum of the rounded rows.

- Amounts have up to eight decimals.
- Prices have at least two decimals, and as many as five significant digits need, up to twelve.
- Values have two decimals, or none in JPY, KRW and ISK.

## Terminals and pipes

If the table is wider than the terminal, each coin gets a block of its own instead. In a pipe or a file the table is always used, without colours. Colours are also off when `NO_COLOR` is set or `TERM` is `dumb`. The output is UTF-8, whatever the locale says.

## How long a run takes

Usually one to ten seconds. Fetching stops after 30 seconds at the latest; starting and printing add about a tenth of a second. What has not arrived by then is unavailable.

One request may take 14 seconds. If it times out or the connection breaks, it is tried once more. An answer is not asked for again, even if it is an error.

With `--currency`, the exchange rate is fetched first and gets six of the 30 seconds at most. If its source does not answer in that time, the amounts are still read, and only the prices and values are unavailable.

Prices are fetched one after another. If one of them hangs, the prices after it can run out of time, so several unavailable prices may have a single cause.
