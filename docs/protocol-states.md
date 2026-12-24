# Protocol states

For maintainers: what each figure that shisan reads means, when it stops meaning that, and what the program does then.

Three results are possible. A figure is **known**, and zero is a known figure. A part that cannot be established is **missing**: the row is partial or unavailable, the total is INCOMPLETE and the exit status is 3. A reward is **not applicable** when the position cannot earn one.

An absence counts as zero only where the protocol defines it as "nothing there". Everything else is missing. That includes every timeout, HTTP error, JSON-RPC error and answer of another shape; the test group *any single failure is visible* lets each request of each coin fail in six ways.

The tables list the states known when they were written. They cannot be shown to be complete: an upgrade that keeps the shape of an answer and changes its meaning would not be noticed.

The last column names the test, or the group in *italics*.

## Bitcoin

Read: confirmed received minus confirmed sent, from Esplora's `chain_stats`.

| State | Answer | Result | Source | Test |
|---|---|---|---|---|
| Address never used | zero sums | known zero | [Esplora API][esplora] | an address the chain has never seen is a known zero |
| Unconfirmed transactions | nonzero `mempool_stats` | not counted, with a note | [Esplora API][esplora] | unconfirmed activity is mentioned and not counted |
| Output paid to a bare public key | not attributed to the address | outside the figure, not detected | measured, see [limits](#limits-that-the-program-cannot-detect) | none possible |
| Spent more than received, or another address | contradictory answer | missing | none, a consistency check | malformed answers |

## Cosmos Hub

Read at one block: bank balance, each delegation's `balance`, each unbonding entry's `balance`, outstanding rewards, all in `uatom`.

| State | Answer | Result | Source | Test |
|---|---|---|---|---|
| Account never seen | zero balance, empty lists | known zero | [bank][sdk-bank], [staking][sdk-staking], [distribution][sdk-dist] queries | an account without anything is a known zero |
| Validator was slashed | `shares` and `initial_balance` no longer equal the amounts | `balance` is used, which follows the slash | [staking module][sdk-staking] | liquid, delegated, unbonding and rewards are counted once each |
| Fractions of a `uatom` in rewards | 18 decimals for each validator | rounded down for each validator, as a withdrawal pays | [`withdrawDelegationRewards`][sdk-withdraw] | liquid, delegated, unbonding and rewards are counted once each |
| Rewards withdrawn | balance up, rewards zero | reward zero, holding unchanged | [distribution module][sdk-dist] | withdrawn rewards move to the balance and leave the reward |
| Rewards in another denomination | further coins in the list | note, not valued | [distribution module][sdk-dist] | the reward is the outstanding uatom only |
| More than one page | `next_key` is set | all pages are read; more than 100, or a repeated key, is missing | [pagination][sdk-page] | all pages are read |
| Node behind the first answer's block | error 500 | missing | measured | *any single failure is visible* |

## Cardano

Read from Koios: `utxo` and `rewards_available` of the stake account, or the balance of an enterprise address.

| State | Answer | Result | Source | Test |
|---|---|---|---|---|
| Fresh receive address of a funded wallet | the payment address is unknown | not asked for: the stake address comes from the address itself | [CIP-19][cip19] | a base address that the chain has not seen leads to its funded account |
| Stake credential never seen | empty list | known zero | [Koios][koios], measured | a credential that was never seen is a known zero |
| Holds ADA, stake key not registered or deregistered | `not registered` with its `utxo` | known, reward zero | [Koios][koios], measured on 14 accounts | a key that holds ADA without being registered |
| Not registered, but with rewards | contradictory answer: a key can only be deregistered once its rewards are zero | missing | [ledger rule][cardano-ledger] | answers that do not fit together or are malformed |
| `total_balance` is not the sum of the two parts | the fields changed their meaning | missing | [Koios][koios] | answers that do not fit together or are malformed |
| Lifetime rewards and withdrawals, deposit, refund | nonzero fields beside the others | not used | [Koios][koios] | unspent outputs plus the reward account, each once |
| Address without a stake credential | enterprise address | own balance, reward not applicable | [CIP-19][cip19] | an enterprise address: its own balance and no reward |
| Pointer and Byron addresses | none | refused in the configuration | [CIP-19][cip19] | Cardano: pointer, Byron, test network and damaged addresses |

## Solana

Read in one call: the lamports of the wallet and of its stake accounts (up to 99; more need further calls).

| State | Answer | Result | Source | Test |
|---|---|---|---|---|
| Wallet does not exist on chain | `null` | known zero | [`getMultipleAccounts`][sol-multi] | a wallet that does not exist on chain holds nothing |
| Address belongs to a program | another owner than the system program | missing | [accounts][sol-accounts] | an address that is not a wallet |
| Activating, active, deactivating, inactive | same lamports | known; the state does not change who owns them | [stake accounts][sol-stake] | the wallet and all lamports of its stake accounts |
| Rent reserve, undelegated rest | inside the lamports | counted once, with the account | [stake accounts][sol-stake] | the wallet and all lamports of its stake accounts |
| No stake accounts | empty list | known zero; missing if a principal is set | [`getProgramAccounts`][sol-gpa] | no stake accounts: a known zero, but not beside a principal |
| Listing refused or failed | error | wallet known, stake missing, hint to `staking_address` | [`getProgramAccounts`][sol-gpa] | a refused listing leaves the wallet and suggests naming the accounts |
| Closed between the two calls | `null` | zero: its lamports are elsewhere by then | [`getMultipleAccounts`][sol-multi] | an account that closed after it was listed counts as nothing |
| Named account missing, not a stake account, or under another authority | `null`, other owner or key | missing | [stake state][sol-state] | a named account must be a stake account under this wallet |
| Lockup in force | same lamports | known; still the wallet's | [stake accounts][sol-stake] | the wallet and all lamports of its stake accounts |

## Algorand

Read at one round: the account's `amount`, the staker's box in the Réti registry, and the ledger of each listed pool.

| State | Answer | Result | Source | Test |
|---|---|---|---|---|
| Never staked through Réti | 404 `box not found` | known zero, once the registry itself was read | [registry contract][reti-registry] | never staked, or left every pool: a known zero, but not beside a principal |
| Registry application missing | the same 404 for its boxes | missing | measured | no box in a registry that does not exist proves nothing |
| Left every pool | six unused slots | known zero | [registry contract][reti-registry] | never staked, or left every pool: a known zero, but not beside a principal |
| Unused slot before a used one | zeros | skipped | [registry contract][reti-registry] | the account and its balance in each pool |
| Unused ledger entry with an old entry round | zero account | not an entry | [pool contract][reti-pool] | the account and its balance in each pool |
| Partial unstake | `balance` falls, `totalRewarded` stays | reward is the smaller of the two, marked; exact with a principal | [pool contract][reti-pool], `removeStake` | rewards withdrawn in part disappear once a principal is set |
| Listed pool without an entry | contradictory ledger | missing | [pool contract][reti-pool] | a listed pool without an entry for the account |
| Pending legacy rewards | inside `amount` | not added again | [algod API][algod] | the account and its balance in each pool |
| Reward tokens of a pool | nonzero `rewardTokenBalance` | note, not valued | [pool contract][reti-pool] | a pool's reward token is mentioned |

## Ethereum

Read at one block: the wallet's ether, its shares and their value in the staking contract, the pool list, the pool's last report, and the wallet's tickets in the exit queue.

| State | Answer | Result | Source | Test |
|---|---|---|---|---|
| No position | zeros | known zero | [integration][kiln-integration] | no position: known zeros, one block and one batch |
| No contract at the address | no bytes | missing, not zero | measured | an address without code answers nothing, which is not zero |
| Full exit | usually 1 share worth 1 wei is left | up to 1,000 wei is held but is no position | [`MultiPool20`][kiln-integration], measured on 31 of 34 exits | a remainder of up to 1,000 wei is held but is no staked position |
| Right after a deposit | value up to 3 wei below the deposit | a shortfall of up to 1,000 wei is a reward of zero | [`MultiPool20._stake`, `_balanceOfUnderlying`][kiln-integration] | a shortfall of up to 1,000 wei after a deposit is rounding |
| Exit requested | shares burnt, a ticket printed | the ticket is part of the holding, not of the reward | [`_requestExit`][kiln-integration] | the value above the principal; the exit queue is not part of it |
| Ticket not reached by a cask | `resolve` answers -3 | highest possible amount, marked | [exit queue][kiln-queue] | ether, the value of the shares, and tickets by what they pay |
| Ticket partly paid | new identifier, same index | rest counted | [exit queue][kiln-queue], `claim` | a ticket that was claimed in part has a new identifier and counts with the rest |
| Ticket paid in full | size 0, sometimes with a cap left | nothing owed | [exit queue][kiln-queue], measured | a ticket paid in full owes nothing, whatever its cap says |
| Cask filled after a loss | delivers less than the cap | the lower amount | [`_consumeTicket`][kiln-queue], measured in May 2025 | a cask that delivers less than the cap, then one that has not come |
| Ticket older than the newest 20,000 | fewer found than the queue counts | exit missing | none, the depth is a choice of this program | two tickets of which one is beyond the depth: the exit is unknown |
| Contracts paused | calls are reverted | missing; without shares the stake is still a known zero | [proxy][kiln-queue], measured in May 2025 | a paused pool: the stake is unavailable, but nothing is missing without shares |
| No report for more than 3 days | the old value stays | stake missing | [vPool][kiln-pool]; reports are 1 or 2 days apart except once in 560 days | a report that is more than three days old |
| Second pool, another pool or queue | the list or the queue differs | missing, reward unavailable | [`MultiPool`][kiln-integration] | another pool, a second pool or another queue |
| Another chain | other chain id | missing | [`eth_chainId`][eth-rpc] | another chain |

## Polkadot

Read at one finalized block of Asset Hub: free and reserved balance, holds, bond, pool membership, claimable pool reward, pending slash.

| State | Answer | Result | Source | Test |
|---|---|---|---|---|
| Account does not exist | `null` | known zero | [balances pallet][dot-balances] | no staking, and an account that does not exist: known zeros |
| Another chain, such as the Relay Chain | the same calls answer zero | missing, by the name of the runtime | measured | another chain answers with plausible zeros and is refused |
| Pool stake, bonded or unbonding | a hold inside `reserved` | counted once, with the balance | [delegated staking][dot-delegated] | free and reserved, which contains the pool stake, and the pool reward |
| `frozen` balance | overlaps the others | not used | [balances pallet][dot-balances] | free and reserved, which contains the pool stake, and the pool reward |
| Reward claimed or bonded again | pending reward zero | reward zero | [nomination pools][dot-pools] | a claim moves the reward to the balance |
| Slash applied to the pool, not yet to the member | `reserved` too high by the pending slash | subtracted exactly, with a note | [`do_apply_slash`][dot-pools] | a pending slash is subtracted to the planck and mentioned |
| Pool balance above the hold by 1 or 2 planck | rounding, no pending slash | the hold counts | measured | without a pending slash the account's own hold is what counts |
| Reward below the smallest balance | a claim would be refused | shown as reward, with a note | [`do_reward_payout`][dot-pools] | a reward that is too small to be claimed is shown and mentioned |
| Nominates directly, also with another controller or an empty ledger | an entry in `Staking.Bonded` | era rewards missing | [staking pallet][dot-staking] | direct nomination: what was read, and that era rewards are missing |
| Member or pool not migrated | no pool hold, or the runtime's flag | missing | [nomination pools][dot-pools] | forms that are not recognised |
| Hold that is unknown, or a storage deposit paid by others | another reason code | missing | [Asset Hub runtime][dot-runtime] | forms that are not recognised |

## Limits that the program cannot detect

- Bitcoin outputs that pay a public key directly are not attributed to an address by Esplora. For the address of the first block, the difference to another explorer was 50 BTC on 2026-12-24; for ordinary addresses there was none.
- A Kiln loss that has happened but is not reported yet shows only by the age of the last report.
- A Polkadot slash that is reported but not yet applied to the pool appears in no read of the account.
- A provider that serves an old state of its chain, and an upgrade that keeps the shape of an answer.

[esplora]: https://github.com/Blockstream/esplora/blob/ecb8e3fc9e3cc15bde14cfb21c392988f35fa27e/API.md
[sdk-bank]: https://docs.cosmos.network/sdk/v0.53/build/modules/bank
[sdk-staking]: https://docs.cosmos.network/sdk/v0.53/build/modules/staking
[sdk-dist]: https://docs.cosmos.network/sdk/v0.53/build/modules/distribution
[sdk-withdraw]: https://github.com/cosmos/cosmos-sdk/blob/v0.53.4/x/distribution/keeper/delegation.go
[sdk-page]: https://github.com/cosmos/cosmos-sdk/blob/v0.53.4/types/query/pagination.go
[cip19]: https://github.com/cardano-foundation/CIPs/blob/f5edbd86a704225b7782cf172bec9e90e385dd11/CIP-0019/README.md
[koios]: https://api.koios.rest/
[cardano-ledger]: https://github.com/IntersectMBO/cardano-ledger/blob/ee2f709102d1aeab90997d2fb402e2cfbcbba91b/eras/conway/impl/src/Cardano/Ledger/Conway/Rules/Deleg.hs
[sol-multi]: https://solana.com/docs/rpc/http/getmultipleaccounts
[sol-gpa]: https://solana.com/docs/rpc/http/getprogramaccounts
[sol-accounts]: https://solana.com/docs/core/accounts/account-structure
[sol-stake]: https://solana.com/docs/references/staking/stake-accounts
[sol-state]: https://github.com/solana-program/stake/blob/7a1183783748e0a10b627096444aed3e979e11b9/interface/src/state.rs
[reti-registry]: https://github.com/algorandfoundation/reti/blob/588e5348fb4b2bf6d2fbed240bb908f495a4c7ea/contracts/contracts/validatorRegistry.algo.ts
[reti-pool]: https://github.com/algorandfoundation/reti/blob/588e5348fb4b2bf6d2fbed240bb908f495a4c7ea/contracts/contracts/stakingPool.algo.ts
[algod]: https://developer.algorand.org/docs/rest-apis/algod/
[kiln-integration]: https://sourcify.dev/server/v2/contract/1/0x0843359caE1187b432eEb26E1B40c3a2B2374D7E?fields=sources
[kiln-queue]: https://sourcify.dev/server/v2/contract/1/0xC57a4B65fc95BefB4f29E81A03fF3FEb037D3B0D?fields=sources
[kiln-pool]: https://sourcify.dev/server/v2/contract/1/0xA4c04E7598c5147113B7b03F606b524c630143cE?fields=sources
[eth-rpc]: https://ethereum.org/en/developers/docs/apis/json-rpc/
[dot-balances]: https://docs.rs/pallet-balances/52.0.0/pallet_balances/
[dot-delegated]: https://docs.rs/pallet-delegated-staking/17.0.0/pallet_delegated_staking/
[dot-pools]: https://docs.rs/pallet-nomination-pools/49.0.0/pallet_nomination_pools/
[dot-staking]: https://docs.rs/pallet-staking-async/0.18.0/pallet_staking_async/
[dot-runtime]: https://github.com/polkadot-fellows/runtimes/tree/v2.7.2/system-parachains/asset-hubs/asset-hub-polkadot
