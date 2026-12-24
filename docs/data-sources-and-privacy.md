# Data sources and privacy

Whom shisan asks, what they learn, and which terms apply to you.

## Sources

Each coin has one fixed source. None needs an account or a key. There is no second source to fall back on: if one is down, its coin is unavailable for that run.

| Source | Used for | Asked about | Requests in a run |
|---|---|---|---|
| mempool.space | Bitcoin | your address | 1 |
| PublicNode, `ethereum-rpc.publicnode.com` | Ethereum | your address | 2, and more with an exit in progress |
| Solana's public RPC, `api.mainnet.solana.com` | Solana | your address and stake accounts | 2, or 1 with `staking_address` |
| Koios | Cardano | your stake address, or the enterprise address | 1 |
| Dwellir, `asset-hub-polkadot-rpc.n.dwellir.com` | Polkadot | your address | 2 |
| PublicNode, `cosmos-rest.publicnode.com` | Cosmos Hub | your address | 4 |
| Nodely, `mainnet-api.4160.nodely.dev` | Algorand | your address | 3, and 1 for each pool |
| CoinPaprika | prices | the coins you hold | 1 for each coin, 2 without `price_id` |
| Frankfurter | exchange rates of the ECB | nothing about you | 1, only with `--currency` |

`shisan --rewards` asks only about coins that can have a reward.

## Terms

Checked on the providers' own pages on 2026-12-24. They can change at any time.

- **CoinPaprika:** the free plan is for [personal use only](https://coinpaprika.com/api/pricing/), allows 20,000 calls a month for each IP address, covers the 2,000 largest assets and asks for the line "Powered by CoinPaprika", which shisan prints.
- **Solana:** the public endpoint is [not intended for production](https://solana.com/docs/references/clusters) and limits requests. If it refuses the search for stake accounts, wait a few minutes or [name them](coins-and-staking.md#solana).
- **Koios:** [5,000 requests a day](https://koios.rest/tiers.html) without registration. Answers sometimes take longer than ten seconds.
- **Nodely:** [256,000 units a day](https://nodely.io/docs/free/policy); one run uses a few.
- **PublicNode:** [allows automated access](https://www.publicnode.com/terms) with limits it does not publish.
- **Dwellir:** offers its [public endpoints](https://www.dwellir.com/public-rpc-endpoints) for testing and light use.
- **Frankfurter:** has [no quota](https://frankfurter.dev/).
- **mempool.space:** limits requests and does not say in numbers how.

If a source answers that you ask too often, shisan reports it and does not ask again in that run.

## How current the figures are

- **Chain data** is read when you run the command. Everything about one coin is read at one block, slot or round where that is possible; for Solana see [there](coins-and-staking.md#solana).
- **Prices** carry CoinPaprika's own time, which the output shows. A quote that is more than an hour old is marked `~`.
- **Exchange rates** are the ECB's daily reference rates, with their date.

Shisan cannot tell when a source serves an old state of its chain or a new timestamp on an old price. It also cannot tell when a protocol changes what a value means without changing its form.

## Privacy

**What the sources learn.** A block explorer in the browser would learn the same: your IP address and the address you ask about. PublicNode serves two coins and can connect the two addresses. CoinPaprika sees which coins you hold, not how much. The requests carry the name and version of shisan and nothing else about you.

**What shisan keeps.** Nothing. It writes no file, no log and no cache.

**What it prints.** Your amounts and values, but never an address. Error messages name the coin, the source and the kind of failure. They contain neither your addresses nor text from a source, so you can share an error message. Look at the table before you share that: it shows what you own.

**Keys.** Shisan asks for no private key and no seed phrase, connects to no wallet, and can neither sign nor send a transaction.

## Connections

All sources are reached over HTTPS, and certificates are always verified. The CA bundle is the file that `SSL_CERT_FILE` names or, if it is not set, the first of these that has certificates:

- `/etc/ssl/cert.pem`
- `/etc/ssl/certs/ca-certificates.crt`
- `/etc/pki/tls/certs/ca-bundle.crt`

Redirects are not followed, so no source can pass your address on to another host. Proxy settings in the environment are ignored.
