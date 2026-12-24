module Test.Cardano (tests) where

import Data.Aeson (Value, object, (.=))
import Data.List.NonEmpty (NonEmpty (..))
import Data.Text (Text)
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (testCase, (@?=))

import Shisan.Address (parseAda)
import Shisan.Chain.Cardano
import Shisan.Fetch
import Shisan.Report
import Test.Fake.Cardano
import Test.Support
import Test.Synthetic

tests :: TestTree
tests =
  testGroup
    "Cardano"
    [ testCase "unspent outputs plus the reward account, each once" $
        -- lifetime rewards, withdrawals, deposit and refund are nonzero too
        fst (reading adaBase (network staking)) @?= Position (counted 5_000_000 :| [counted 250_000]) (rewarded 250_000) []
    , testCase "a base address that the chain has not seen leads to its funded account" $ do
        -- only the stake address is asked for, never the payment address
        let (p, requests) = reading adaBase (network staking)
        (sum [a | Counted _ a <- parts' p], map path requests) @?= (5_250_000, [["api", "v1", "account_info"]])
        fst (reading adaStake (network staking)) @?= p
    , testCase "a withdrawal moves the reward to the outputs" $
        fst (reading adaBase (network (Just (Account "registered" "5080000" "5080000" "0")))) @?= Position (counted 5_080_000 :| [counted 0]) (rewarded 0) []
    , testCase "a credential that was never seen is a known zero" $
        fst (reading adaBase (network Nothing)) @?= Position (counted 0 :| []) (rewarded 0) []
    , testCase "a key that holds ADA without being registered" $
        fst (reading adaBase (network (Just (Account "not registered" "70" "70" "0")))) @?= Position (counted 70 :| [counted 0]) (rewarded 0) []
    , testCase "an enterprise address: its own balance and no reward" $ do
        fst (reading adaEnterprise (network staking)) @?= Position (counted 5_000_000 :| []) NotApplicable []
        fst (reading adaEnterprise (network Nothing)) @?= Position (counted 0 :| []) NotApplicable []
    , testCase "only the needed columns are asked for" $
        map query (snd (reading adaBase (network staking))) @?= [[("select", "stake_address,status,total_balance,utxo,rewards_available")]]
    , testCase "answers that do not fit together or are malformed" $
        mapM_
          (\r -> fst (reading adaBase (const r)) @?= unread (Failed Koios Malformed))
          [ ok [account (Account "registered" "5250001" "5000000" "250000")]
          , ok [account (Account "not registered" "5250000" "5000000" "250000")]
          , ok [account (Account "retired" "5000000" "5000000" "0")]
          , ok [account (Account "registered" "5" "5.0" "0")]
          , ok [account (Account "registered" "-5" "-5" "0")]
          , ok (replicate 2 (account (Account "registered" "5" "5" "0")))
          , ok [object ["stake_address" .= adaStakeScript, "status" .= ("registered" :: Text), "total_balance" .= ("0" :: Text), "utxo" .= ("0" :: Text), "rewards_available" .= ("0" :: Text)]]
          , ok [object ["stake_address" .= adaStake]]
          , ok (object [] :: Value)
          ]
    ]
  where
    reading a n = case parseAda a of
      Right address -> recorded n (`readCardano` address)
      Left _ -> error "synthetic address refused"
