module Test.Cosmos (tests) where

import Data.Aeson (Value, object, (.=))
import Data.Text (Text)
import Data.List.NonEmpty (NonEmpty (..))
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (testCase, (@?=))

import Shisan.Address (parseAtom)
import Shisan.Chain.Cosmos
import Shisan.Fetch
import Shisan.Report
import Test.Support
import Test.Synthetic (atom)

tests :: TestTree
tests =
  testGroup
    "Cosmos Hub"
    [ testCase "liquid, delegated, unbonding and rewards are counted once each" $
        -- shares, initial_balance and the foreign reward would all give
        -- other figures; rewards are rounded down for each validator
        parts' (fst (reading ordinary)) @?= map counted [1_500_000, 11_990_000, 3_399_000, 78_000]
    , testCase "the reward is the outstanding uatom only" $ do
        let p = fst (reading ordinary)
        reward p @?= rewarded 78_000
        length (notes p) @?= 1
    , testCase "withdrawn rewards move to the balance and leave the reward" $ do
        let p = fst (reading (instead ordinary [(balance, coinOf "uatom" "1578000"), (rewards, noRewards)]))
        reward p @?= rewarded 0
        sum [a | Counted _ a <- parts' p] @?= 1_578_000 + 11_990_000 + 3_399_000
        notes p @?= []
    , testCase "an account without anything is a known zero" $
        fst (reading (instead ordinary [(balance, coinOf "uatom" "0"), (delegations, page "delegation_responses" [] Nothing), (unbondings, page "unbonding_responses" [] Nothing), (rewards, noRewards)]))
          @?= Position (counted 0 :| map counted [0, 0, 0]) (rewarded 0) []
    , testCase "every read after the first is pinned to the first one's block" $
        map headers (snd (reading ordinary)) @?= ([] : replicate 3 [("x-cosmos-block-height", "34000001")])
    , testCase "all pages are read" $ do
        let network =
              instead
                ordinary
                [ (\r -> delegations r && lookup "pagination.key" (query r) == Just "a+/=", page "delegation_responses" [one "5"] Nothing)
                , (delegations, page "delegation_responses" [one "7"] (Just "a+/="))
                ]
        take 1 (drop 1 (parts' (fst (reading network)))) @?= [counted 12]
    , testCase "pages without end are malformed" $
        refused [(delegations, page "delegation_responses" [one "7"] (Just "same"))]
    , testCase "malformed answers" $
        mapM_
          (refused . pure)
          [ (balance, coinOf "ibc/0123" "5")
          , (balance, coinOf "uatom" "5.5")
          , (balance, coinOf "uatom" "-5")
          , (balance, Right (Response 200 [] "{\"balance\":{\"denom\":\"uatom\",\"amount\":\"5\"}}"))
          , (delegations, page "delegation_responses" [object ["delegation" .= object ["shares" .= ("7.0" :: Text)]]] Nothing)
          , (delegations, ok (object ["delegation_responses" .= ([] :: [Value])]))
          , (unbondings, page "unbonding_responses" [object ["entries" .= [object ["initial_balance" .= ("7" :: Text)]]]] Nothing)
          , (rewards, ok (object ["total" .= ([] :: [Value])]))
          , (rewards, ok (object ["rewards" .= [object ["reward" .= [object ["denom" .= ("uatom" :: Text), "amount" .= ("NaN" :: Text)]]]]]))
          , (rewards, answer 200 "{}")
          ]
    ]
  where
    reading network = case parseAtom atom of
      Right a -> recorded network (`readCosmos` a)
      Left _ -> error "synthetic address refused"
    refused changes = fst (reading (instead ordinary changes)) @?= unread (Failed CosmosHub Malformed)
    balance = at CosmosHub ["by_denom"]
    delegations = at CosmosHub ["delegations", atom]
    unbondings = at CosmosHub ["unbonding_delegations"]
    rewards = at CosmosHub ["rewards"]
    coinOf d a = ok (object ["balance" .= object ["denom" .= (d :: Text), "amount" .= (a :: Text)]])
    noRewards = ok (object ["rewards" .= ([] :: [Value]), "total" .= ([] :: [Value])])
    one a = object ["balance" .= object ["denom" .= ("uatom" :: Text), "amount" .= (a :: Text)]]
    page :: Text -> [Value] -> Maybe Text -> Either Failure Response
    page field items next = ok (object ["delegation_responses" .= items, "unbonding_responses" .= items, "field" .= field, "pagination" .= object ["next_key" .= next, "total" .= ("0" :: Text)]])
