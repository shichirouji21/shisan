-- | Addresses made from repeated bytes (0x11, 0x22, ...) by a separate
-- implementation of each format. None was taken from a chain.
module Test.Synthetic where

import Data.Text (Text)

btcSegwit, btcTaproot, btcP2pkh, btcP2sh, btcTestnet :: Text
btcSegwit = "bc1qzyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3h8ffkz"
btcTaproot = "bc1pzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfpyysjzgfqhrtnva"
btcP2pkh = "12jrgxy72FRkN3nQoWLQfiV1u5TMxetsjq"
btcP2sh = "33RscWTYa9k8TDUqvc116Lqx3bk5XxfZkQ"
btcTestnet = "mhFoz245qGs19AG2X5JnVdhLm544rGHWhE"

eth :: Text
eth = "0x2222222222222222222222222222222222222222"

sol, solStake1, solStake2 :: Text
sol = "4Ss5JMkXAD9Z7cktFEdrqeMuT6jGMF1pVozTyPHZ6zT4"
solStake1 = "4WnNSfDXkWSnFi1PgXxn8X8fhFwU2Jhe4Df82mL9rKmm"
solStake2 = "4ahfaxgYLok1PoFu7qHhRPuRwR9fhNPTcdKn69Nkbf6U"

adaBase, adaStake, adaBaseScript, adaStakeScript, adaEnterprise, adaPointer, adaByron, adaTestnet :: Text
adaBase = "addr1q9zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3z9g4z52329g4z52329g4z52329g4z52329g4z52329g4zsfn7etv"
adaStake = "stake1u9z52329g4z52329g4z52329g4z52329g4z52329g4z523gr64kme"
adaBaseScript = "addr1y9zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3z9g4z52329g4z52329g4z52329g4z52329g4z52329g4zshd9x7d"
adaStakeScript = "stake179z52329g4z52329g4z52329g4z52329g4z52329g4z523g2jfkve"
adaEnterprise = "addr1v9zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3q09h6pt"
adaPointer = "addr1g9zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3qpqgpsdpan5n"
adaByron = "Ae2tdPwUPEZ3pTZWDXvzajMvx1jTo8vqZUGBn5i7KdT5SnwCPdkUDT1DUMz"
adaTestnet = "addr_test1qpzyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3z9g4z52329g4z52329g4z52329g4z52329g4z52329g4zs29re8n"

dot, dotGeneric, dotKusama :: Text
dot = "12vtRLBU8RxaPMU9yBJ1TdkotAP6gjDB4eX3YEDS9xCVmDyj"
dotGeneric = "5DzbGzvQGeh6wpTe1YF1KUvf2YPSzRf2z9nZNwE5bsAyakax"
dotKusama = "EWCwKGGu1i2hUH5nF44DSHfB8fgo6UDSXdJmbW35fPUKgnU"

atom, atomValidator, atomValidator1, osmosis :: Text
atom = "cosmos1venxvenxvenxvenxvenxvenxvenxvenx7jla5p"
atomValidator = "cosmosvaloper1venxvenxvenxvenxvenxvenxvenxvenxmxtgcj"
atomValidator1 = "cosmosvaloper1vankwem8vankwem8vankwem8vankwem86k2fjn"
osmosis = "osmo1venxvenxvenxvenxvenxvenxvenxvenxkfvdzn"

algo :: Text
algo = "O53XO53XO53XO53XO53XO53XO53XO53XO53XO53XO53XO53XO533UQZUII"

-- | Every address above: none may ever appear in the program's output.
everyAddress :: [Text]
everyAddress =
  [ btcSegwit, btcTaproot, btcP2pkh, btcP2sh, btcTestnet, eth, sol, solStake1, solStake2
  , adaBase, adaStake, adaBaseScript, adaStakeScript, adaEnterprise, adaPointer, adaByron, adaTestnet
  , dot, dotGeneric, dotKusama, atom, atomValidator, atomValidator1, osmosis, algo
  ]
