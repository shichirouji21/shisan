module Test.Market (tests) where

import Data.Aeson (Value, object, (.=))
import Data.ByteString (ByteString)
import Data.Functor.Identity (Identity (..))
import Data.Ratio ((%))
import Data.Text (Text)
import qualified Data.Text as T
import Data.Time (UTCTime (..), fromGregorian)
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertFailure, testCase, (@?=))

import Shisan.Cli (Currency, parseCurrency)
import Shisan.Config (PriceId, parsePriceId, priceIdText)
import Shisan.Fetch
import Shisan.Market
import Shisan.Report (Problem (..))
import Test.Support

tests :: TestTree
tests =
  testGroup
    "prices and rates"
    [ testCase "a quote is exact and keeps the provider's time" $ do
        q <- right (quoteFrom (ticker "47960.11615246089" "2026-12-24T07:00:00Z"))
        (quoteUsd q, quoteTime q) @?= (4796011615246089 % 10 ^ (11 :: Int), UTCTime (fromGregorian 2026 12 24) (7 * 3600))
    , testCase "malformed quotes" $
        mapM_
          (\b -> quoteFrom b @?= Left (Failed CoinPaprika Malformed))
          [ ticker "0" "2026-12-24T07:00:00Z"
          , ticker "-1" "2026-12-24T07:00:00Z"
          , ticker "1e999999999" "2026-12-24T07:00:00Z"
          , ticker "null" "2026-12-24T07:00:00Z"
          , ticker "\"5\"" "2026-12-24T07:00:00Z"
          , ticker "5" "yesterday"
          , "{\"id\":\"another-coin\",\"last_updated\":\"2026-12-24T07:00:00Z\",\"quotes\":{\"USD\":{\"price\":5}}}"
          , "{\"id\":\"btc-bitcoin\",\"last_updated\":\"2026-12-24T07:00:00Z\",\"quotes\":{\"EUR\":{\"price\":5}}}"
          , "[]"
          , "<html>"
          , ""
          , "\xff\xfe"
          ]
    , testCase "an unknown identifier" $ case runIdentity (readQuote (Identity . ordinary) (identifier "no-such")) of
        Left (NoPrice t) -> assertContains "no-such" t
        other -> assertFailure (show other)
    , testCase "one active coin with exactly this symbol is used" $
        fmap (priceIdText . quoteId) (bySymbol ordinary "AVAX") @?= Right "avax-avalanche"
    , testCase "several coins with the symbol are listed by rank and not chosen between" $ case bySymbol ordinary "TWIN" of
        Left (NoPrice t) -> mapM_ (`assertContains` t) ["3 coins share the symbol TWIN", "price_id", "twin-first or twin-second or twin-unranked"]
        other -> assertFailure (show other)
    , testCase "no coin with the symbol" $ case bySymbol ordinary "NONE" of
        Left (NoPrice t) -> assertContains "no active coin with the symbol NONE" t
        other -> assertFailure (show other)
    , testCase "a full page of matches proves nothing" $ do
        let full = replicate 249 (coin "avax-other" "AVAXX") <> [coin "avax-avalanche" "AVAX"]
        case bySymbol (instead ordinary [(at CoinPaprika ["search", ""], ok (object ["currencies" .= full]))]) "AVAX" of
          Left (NoPrice t) -> assertContains "too many" t
          other -> assertFailure (show other)
    , testCase "an identifier that is not one is not used" $
        bySymbol (instead ordinary [(at CoinPaprika ["search", ""], ok (object ["currencies" .= [coin "../PROVIDER-TEXT" "AVAX"]]))]) "AVAX"
          @?= Left (Failed CoinPaprika Malformed)
    , testCase "an offered currency" $
        rateFrom ordinary "DKK" @?= Offered (Rate 7 (fromGregorian 2026 12 23))
    , testCase "a currency that the source does not list" $
        rateFrom ordinary "RUB" @?= NotOffered ["DKK", "JPY", "USD"]
    , testCase "an empty or odd list is a failure of the source, not of the currency" $ do
        rateFrom (rates (ok ([] :: [Value]))) "DKK" @?= RateFailed Malformed
        rateFrom (rates (answer 200 "[{\"date\":\"2026-12-23\",\"base\":\"EUR\",\"quote\":\"DKK\",\"rate\":7.4}]")) "DKK" @?= RateFailed Malformed
        rateFrom (rates (answer 200 "[{\"date\":\"2026-12-23\",\"base\":\"USD\",\"quote\":\"DKK\",\"rate\":0}]")) "DKK" @?= RateFailed Malformed
        rateFrom (rates (answer 422 "{\"message\":\"PROVIDER-TEXT\"}")) "DKK" @?= RateFailed (BadStatus 422)
    ]
  where
    quoteFrom :: ByteString -> Either Problem Quote
    quoteFrom b = runIdentity (readQuote (\_ -> Identity (answer 200 b)) (identifier "btc-bitcoin"))
    ticker p t = "{\"id\":\"btc-bitcoin\",\"last_updated\":\"" <> t <> "\",\"quotes\":{\"USD\":{\"price\":" <> p <> "}}}"
    bySymbol :: Network -> Text -> Either Problem Quote
    bySymbol network s = runIdentity (readQuoteBySymbol (Identity . network) s)
    coin i s = object ["id" .= (i :: Text), "symbol" .= (s :: Text), "is_active" .= True, "rank" .= (1 :: Int)]
    rates r = instead ordinary [(at Frankfurter ["rates"], r)]
    rateFrom network c = runIdentity (readRate (Identity . network) (currency c))

identifier :: Text -> PriceId
identifier = maybe (error "not an identifier") id . parsePriceId

currency :: Text -> Currency
currency t = maybe (error (T.unpack t)) id (parseCurrency t)
