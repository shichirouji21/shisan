# Rewards and principal

What shisan calls a reward, and how to keep `staked_principal` right.

## What counts as a reward

A current reward is staking income that has accumulated and that you have not withdrawn. Once you withdraw it, it is gone from `--rewards`, although the coins are still part of your holdings. Shisan shows no history, no yearly rate and nothing for tax purposes.

A reward is always part of the amount. 10 ATOM with a reward of 0.1 are 10 ATOM, not 10.1.

| Coin | Reward |
|---|---|
| ADA | the balance of the reward account |
| ATOM | outstanding rewards of all delegations |
| DOT | what a claim from the nomination pool would pay now |
| ALGO | what the pools have credited since you joined them, or the difference to `staked_principal` |
| ETH, SOL | the value of the stake minus `staked_principal` |
| entered by hand | `manual_rewards` |

Rewards paid in another coin or token are mentioned below the table. They are not valued, and they do not make a total INCOMPLETE.

## Why some coins need a principal

Ethereum pools and Solana stake accounts add rewards to the stake itself and keep no record of how much was added. The chain knows what the stake is worth now, and only you know what you put in.

`staked_principal` is that figure: **everything you moved into the stake and have not taken out again.** Shisan subtracts it from the current value and marks the result with `*`.

```toml
[SOL]
address = "4Ss5JMkXAD9Z7cktFEdrqeMuT6jGMF1pVozTyPHZ6zT4"
staked_principal = "25.0008446"
```

For Solana the figure includes the rent reserve of each stake account, because you paid it in as well. Here 25 SOL were delegated and 0.0008446 SOL went into the reserve of one account. Your wallet or a block explorer shows the exact amount in the transaction that created the account.

For Ethereum it is the ether you sent to the pool, without the network fee. For Algorand it is the ALGO you added to the pools.

## Keeping it right

Shisan cannot know when the figure is out of date. Change it whenever you change the stake:

| What you did | What to do |
|---|---|
| Staked more | add the amount |
| Took out rewards only | leave it as it is |
| Took out principal | subtract the principal that you took out |
| Took out both at once | subtract only the part that was principal |
| Moved everything out | remove the key |
| Solana: opened or closed a stake account, or changed `staking_address` | make it match the accounts that are read now |

An example: you staked 10 ETH, and it is worth 10.5 ETH. The reward is 0.5. If you exit 0.5 ETH and leave the principal at 10, the reward is 0 again. If you exit 3.5 ETH, set the principal to 7.

## When it does not fit

- **Too high:** the stake is worth less than the principal. The reward is unavailable, and the message names the likely reasons: a withdrawal that you did not subtract, an exit in progress, a loss, or stake held somewhere else. Shisan does not turn a negative difference into zero. The one exception is an Ethereum shortfall of up to 1,000 wei, which is only rounding.
- **Too low:** the reward is too high, and nobody can tell. This happens when you stake more and forget to add it. Only for Algorand is there a check: the reward cannot be more than the pools have ever credited.
- **No stake at all:** if the key is set and no stake is found, the amount is partial and the total INCOMPLETE. The stake is either somewhere shisan does not look, or gone. See [Coins and staking](coins-and-staking.md).

Without the key, the portfolio is still complete, but `shisan --rewards` is not. See [Incomplete totals](usage.md#incomplete-totals).
