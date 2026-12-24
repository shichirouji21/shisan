-- | Whole tables, compared with files that were checked by hand.
module Test.Render (tests) where

import Data.List.NonEmpty (NonEmpty (..))
import Data.Ratio ((%))
import qualified Data.Set as Set
import Data.Text (Text)
import qualified Data.Text as T
import Data.Time (UTCTime (..), addUTCTime, fromGregorian)
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertBool, testCase, (@?=))

import Shisan.Cli (Currency, parseCurrency, usd)
import Shisan.Fetch (Failure (..), Provider (..))
import Shisan.Market (Rate (..))
import Shisan.Render
import Shisan.Report
import Test.Support

tests :: TestTree
tests =
  testGroup
    "tables"
    [ testCase "every kind of cell" $ golden "cells" (render plainStyle everything)
    , testCase "the rewards view of the same rows" $ golden "cells-rewards" (render plainStyle everything {view = Rewards})
    , testCase "in colour" $ golden "colour" (render (Style True (Just 120)) everything)
    , testCase "a narrow terminal" $ golden "narrow" (render (Style False (Just 40)) everything)
    , testCase "the table is used exactly when it fits" $ do
        let table = render plainStyle everything
            needed = maximum (map T.length (takeWhile (not . T.null) (T.lines table)))
        render (Style False (Just needed)) everything @?= table
        assertBool "one column less" (render (Style False (Just (needed - 1))) everything /= table)
    , testCase "every row, the total and its marker survive in a very narrow terminal" $ do
        let text = render (Style False (Just 10)) everything
        mapM_ (`assertContains` text) (["total INCOMPLETE", "unavailable"] <> map ticker (rows everything))
    , testCase "every line of a table has the same width" $ do
        let table = takeWhile (not . T.null) (T.lines (render plainStyle everything))
        length (filter (/= T.length (head' table)) (map T.length table)) @?= 0
    , testCase "a verified zero, and yen without decimals" $
        golden "zero-yen" (render plainStyle (Report Portfolio yen [whole "ATOM" 0 (rewarded 0) 700] (Just (Rate (1563 % 10) (fromGregorian 2026 12 23)))))
    , testCase "nothing known at all" $
        golden "nothing" (render plainStyle (Report Portfolio usd [Row "BTC" (Unknown (broken :| [])) NotApplicable (Left (Failed CoinPaprika RateLimited)) []] Nothing))
    ]
  where
    plainStyle = Style False Nothing
    head' = foldr const ""

yen :: Currency
yen = maybe usd id (parseCurrency "JPY")

broken :: Problem
broken = Failed Mempool TimedOut

whole :: Text -> Rational -> Reward Rational -> Rational -> Row
whole t a r p = Row t (Whole (Figure Set.empty a)) r (Right (Price Set.empty p noon)) []

noon :: UTCTime
noon = UTCTime (fromGregorian 2026 12 24) (12 * 3600)

everything :: Report
everything =
  Report
    { view = Portfolio
    , currency = usd
    , rate = Nothing
    , rows =
        [ whole "BTC" (125 % 100) NotApplicable (4796011615246089 % 10 ^ (11 :: Int))
        , (whole "ETH" (12345678901234567 % 10 ^ (16 :: Int)) (Reward (Set.singleton FromPrincipal) (1 % 7)) 2950)
            { held = Whole (Figure (Set.singleton UpperBound) (12345678901234567 % 10 ^ (16 :: Int)))
            , remarks = [HoldingNote "a pending exit is counted at its highest possible amount", Note "another remark"]
            }
        , (whole "SOL" 10 (RewardUnknown (Principal "set staked_principal to see the reward")) 200)
        , Row "ADA" (Unknown (Failed Koios RateLimited :| [])) (RewardUnknown (Failed Koios RateLimited)) (Right (Price Set.empty (1286 % 10000) (addUTCTime (-90) noon))) []
        , (whole "DOT" 5 (rewarded (1 % 10 ^ (10 :: Int))) 5) {held = Partial (Figure Set.empty 5) (Unrecognised "directly nominated; unpaid era rewards are not computed" :| [])}
        , (whole "ALGO" 1000000 (Reward (Set.singleton PrincipalFirst) 12) (3 % 10)) {price = Right (Price (Set.singleton StaleQuote) (3 % 10) (addUTCTime (-90000) noon))}
        , (whole "AVAX" 100 (rewarded 1) 20) {price = Left (NoPrice "CoinPaprika has no active coin with the symbol AVAX; set price_id if it is listed under another symbol")}
        , whole "DUST" (1 % 10 ^ (9 :: Int)) (rewarded 0) (1 % 1000)
        ]
    }
