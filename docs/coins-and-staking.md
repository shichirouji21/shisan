# Coins and staking

What shisan counts for each coin, and what it does not. Only the native coin on its mainnet is read. Tokens, including liquid-staking tokens, are never counted.

| Coin | Staking that is read | Reward |
|---|---|---|
| BTC | none | n/a |
| ETH | Trust Wallet's "Trust Nodes" pool (Kiln) | needs `staked_principal` |
| SOL | native stake accounts | needs `staked_principal` |
| ADA | delegation to a stake pool | read from the chain |
| DOT | nomination pools | read from the chain |
| ATOM | delegations | read from the chain |
| ALGO | Réti pools, as Pera Wallet offers them | read from the chain; exact with `staked_principal` |

If you stake in another way, the staked part is missing from the total without a warning, unless this page says otherwise. Setting `staked_principal` helps for ETH, SOL and ALGO: if no stake is found, shisan then reports it.

## Bitcoin

**Counted:** the confirmed balance of one address.

**Not counted:**

- Your other addresses. Most wallets use a new address for each payment and send change to yet another one, so one address is usually less than the wallet. Shisan cannot detect this.
- Unconfirmed transactions. A note says when there are any.
- Outputs that pay a public key directly, a form from Bitcoin's first years. The data source does not attribute them to an address.

## Ethereum

**Counted:** the ether in the wallet, the current value of your share in the Trust Nodes pool, and ether in the pool's exit queue.

The value of the share is net of commission and moves about once a day, when the pool reports. If the last report is more than three days old, the staked part is unavailable: a loss could be waiting to be reported.

To check that your stake is in this pool, open your staking transaction in a block explorer. It must have gone to `0x2401c39d7ba9e283668a53fcc7b8f5fd9e716fdf`.

**After you request an exit,** the ether leaves the staked position at once and waits in the exit queue as a ticket. Shisan counts it as part of the amount, not of the reward, even if some of it was earned.

- The part that is ready to claim is exact.
- The part still waiting is counted at the most it can pay, marked `‡`. It can turn out lower if the pool makes a loss.
- The search covers the newest 20,000 tickets, more than a year at the recent rate. If one of yours is older, the row is partial. Claiming an old ticket that is ready completes the row.
- A search through the whole depth takes 21 requests and about ten seconds, and an old unclaimed ticket causes one on every run.
- The queue belongs to the Kiln pool. If you also left another Kiln product that uses the same pool, those tickets are counted as well, since their ether is yours too.

A remainder of up to 1,000 wei, as a full exit usually leaves behind, is counted but not treated as a stake.

**Not counted:** other Kiln products, other staking services, your own validators, and ether on other networks.

## Solana

**Counted:** the lamports of the wallet and of its stake accounts. A stake account contains the delegated stake with its rewards, the rent reserve and anything that is not delegated, whether it is active or not.

Shisan looks for all stake accounts whose *withdraw authority* is your wallet. If the public endpoint refuses that search, the row is partial. You can name the accounts instead:

```toml
[SOL]
address = "4Ss5JMkXAD9Z7cktFEdrqeMuT6jGMF1pVozTyPHZ6zT4"
staking_address = ["4WnNSfDXkWSnFi1PgXxn8X8fhFwU2Jhe4Df82mL9rKmm"]
```

Each named account must have your wallet as its withdraw authority; otherwise the staked part is unavailable. Shisan then reads exactly these accounts and does not look for others. A note says so on every run, and the total still counts as complete.

**Not counted:** accounts for which your wallet is only the stake authority, and stake-pool or liquid-staking tokens.

The search and the balances are two requests. A stake account that you create between them is missing from that run.

## Cardano

**Counted:** all ADA under the stake key of your address, and the rewards in the reward account. This covers every address of the wallet that shares the key, not only the one you entered.

An address without a stake key (an enterprise address) counts for itself and has no reward.

**Not counted:** rewards of the latest epochs, which the chain has calculated but not yet paid into the reward account, and the refundable deposit for the stake key.

## Polkadot

**Counted:** the whole balance on Polkadot's Asset Hub, where balances and staking have been since November 2025, and the claimable reward of a nomination pool. Stake in a pool, bonded or unbonding, is part of the balance.

- **Direct nomination is not supported.** Its unpaid rewards are not computed. The row shows the balance as partial, the reward as unavailable, and both views are INCOMPLETE.
- If the pool was slashed and the slash is not yet taken from your account, shisan subtracts it and says so. A slash that is reported but not yet applied to the pool is not visible.
- The reward is what a claim would pay now. Payouts that validators still owe the pool are not in it.
- A reward can be too small to claim: the chain refuses a claim that would leave less than 0.01 DOT in the account. Such a reward is still shown, with a note.

**Not counted:** DOT on the Relay Chain, on other chains, in contracts or in crowdloans; the commission a pool operator has not claimed; the deposit of a pool's founder.

## Cosmos Hub

**Counted:** ATOM in the account, delegated, unbonding, and outstanding as reward.

Rewards are rounded down to a millionth of an ATOM for each validator, as a withdrawal pays them.

**Not counted:** rewards in other denominations, which are mentioned in a note, and tokenised or liquid-staked ATOM.

## Algorand

**Counted:** the account, and your balance in up to six Réti pools, the most the registry allows.

- A pool adds rewards to your balance when it pays out, at the end of an epoch that its operator chooses. What it has earned since is not counted.
- Without `staked_principal`, the reward is what the pools have credited since you joined them, marked `†`. If you take out part of your stake, shisan assumes that you took principal. Rewards that you withdrew in this way therefore still show. Set `staked_principal` to correct that.
- Reward tokens of a pool are mentioned, not valued.

**Not counted:** other staking products, such as liquid staking. Rewards for running your own node arrive in the account and are part of the amount, but the chain keeps no record that would show them as reward.

## Coins entered by hand

Shisan takes the amounts from the configuration as they are and only looks up the price.
