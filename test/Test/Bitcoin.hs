module Test.Bitcoin (tests) where

import Data.ByteString (ByteString)
import qualified Data.Text.Encoding as TE
import Data.List.NonEmpty (NonEmpty (..))
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (testCase, (@?=))

import Shisan.Address (parseBtc)
import Shisan.Chain.Bitcoin
import Shisan.Fetch
import Shisan.Report
import Test.Support
import Test.Synthetic (btcSegwit)

tests :: TestTree
tests =
  testGroup
    "Bitcoin"
    [ testCase "confirmed received minus confirmed sent, no reward" $
        fst (reading ordinary) @?= Position (counted 125_000_000 :| []) NotApplicable []
    , testCase "one request" $ length (snd (reading ordinary)) @?= 1
    , testCase "unconfirmed activity is mentioned and not counted" $ do
        let p = fst (reading (body' (address "100" "40" "7" "0")))
        parts' p @?= [counted 60]
        length (notes p) @?= 1
        length (notes (fst (reading (body' (address "100" "40" "0" "7"))))) @?= 1
    , testCase "an address the chain has never seen is a known zero" $
        parts' (fst (reading (body' (address "0" "0" "0" "0")))) @?= [counted 0]
    , testCase "malformed answers" $
        mapM_
          (\b -> parts' (fst (reading (body' b))) @?= [Missing (Failed Mempool Malformed)])
          [ address "40" "100" "0" "0"
          , address "1.5" "0" "0" "0"
          , address "-1" "0" "0" "0"
          , address "1e999999999" "0" "0" "0"
          , address "\"100\"" "0" "0" "0"
          , address "null" "0" "0" "0"
          , "{\"address\":\"another\",\"chain_stats\":{\"funded_txo_sum\":1,\"spent_txo_sum\":0},\"mempool_stats\":{\"funded_txo_sum\":0,\"spent_txo_sum\":0}}"
          , "{}"
          , "Invalid Bitcoin address"
          , ""
          ]
    ]
  where
    reading network = case parseBtc btcSegwit of
      Right a -> recorded network (`readBitcoin` a)
      Left _ -> error "synthetic address refused"
    body' b = const (answer 200 b) :: Network
    address :: ByteString -> ByteString -> ByteString -> ByteString -> ByteString
    address f s pf ps =
      "{\"address\":\"" <> TE.encodeUtf8 btcSegwit <> "\",\"chain_stats\":" <> stats f s <> ",\"mempool_stats\":" <> stats pf ps <> "}"
    stats f s = "{\"funded_txo_count\":9,\"funded_txo_sum\":" <> f <> ",\"spent_txo_count\":8,\"spent_txo_sum\":" <> s <> ",\"tx_count\":7}"
