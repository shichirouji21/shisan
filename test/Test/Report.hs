-- | Accounting: disjoint parts, partial holdings, totals and their gaps.
module Test.Report (tests) where

import Data.List.NonEmpty (NonEmpty (..))
import qualified Data.Set as Set
import qualified Data.Text as T
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (testCase, (@?=))
import Test.Tasty.QuickCheck hiding (total)

import Shisan.Cli (usd)
import Shisan.Fetch (Failure (..), Provider (..))
import Shisan.Render
import Shisan.Report hiding (known)
import qualified Shisan.Report
import Test.Support (fixtureTime)

tests :: TestTree
tests =
  testGroup
    "accounting"
    [ testCase "a holding is the sum of its parts, with their marks" $
        holding (counted 1 :| [Counted (Set.singleton UpperBound) 2, counted 3]) @?= Whole (Figure (Set.singleton UpperBound) 6)
    , testCase "a missing part makes the holding partial" $
        holding (counted 1 :| [Missing broken, counted 3]) @?= Partial (Figure Set.empty 4) (broken :| [])
    , testCase "zeros beside a missing part are not shown as a holding" $
        holding (counted 0 :| [Missing broken]) @?= Unknown (broken :| [])
    , testCase "a verified zero is a known holding" $ holding (counted 0 :| [counted 0]) @?= Whole (Figure Set.empty 0)
    , testCase "the reward is not added to the holding's value" $ do
        let row = known "ATOM" 10 (rewarded 2)
        fmap amount (fst (contribution Portfolio row)) @?= Just 100
        fmap amount (fst (contribution Rewards row)) @?= Just 20
    , testCase "a reward that is unknown is a gap only in the rewards view" $ do
        let row = known "ETH" 10 (RewardUnknown (Principal "no basis"))
        gaps (total Portfolio [row]) @?= []
        gaps (total Rewards [row]) @?= [Gap (Just "ETH") (Principal "no basis")]
    , testCase "a row without rewards by nature is no gap in the rewards view" $
        total Rewards [known "BTC" 1 NotApplicable, known "ATOM" 1 (rewarded 1)] @?= Total (Just (Figure Set.empty 10)) []
    , testCase "a missing price is a gap even for an empty holding" $
        gaps (total Portfolio [(known "ADA" 0 (rewarded 0)) {price = Left (NoPrice "none")}]) @?= [Gap (Just "ADA") (NoPrice "none")]
    , testCase "a missing rate is one gap, not one for each row" $
        total Portfolio [r {price = Left (NoRate TimedOut)} | r <- [known "ADA" 1 NotApplicable, known "BTC" 1 NotApplicable]]
          @?= Total Nothing [Gap Nothing (NoRate TimedOut)]
    , testCase "marks reach the total of the view that uses the figure" $ do
        let row = (known "ALGO" 1 (Reward (Set.singleton PrincipalFirst) 1)) {held = Whole (Figure (Set.singleton UpperBound) 1)}
        fmap marks (Shisan.Report.known (total Portfolio [row])) @?= Just (Set.singleton UpperBound)
        fmap marks (Shisan.Report.known (total Rewards [row])) @?= Just (Set.singleton PrincipalFirst)
    , testProperty "a total of known readings is complete and exact" $ eachView $ \v -> forAll (listOf1 knownRow) $ \rs ->
        let t = total v rs
        in (gaps t, exitStatus t, fmap amount (Shisan.Report.known t))
            === ([], 0, Just (sum [amount f | r <- rs, Just f <- [fst (contribution v r)]]))
    , testProperty "replacing any reading a total depends on makes it INCOMPLETE" $ eachView $ \v ->
        forAll (listOf knownRow) $ \before -> forAll (knownRow `suchThat` inView v) $ \row -> forAll (damage v row) $ \worse -> forAll (listOf knownRow) $ \after ->
          let rs = before <> [worse] <> after
              text = render (Style False Nothing) (Report v usd rs Nothing)
              totalLines = [l | l <- T.lines text, "total" `T.isInfixOf` l]
          in counterexample (T.unpack text) $
              exitStatus (total v rs) === 3 .&&. property (any ("INCOMPLETE" `T.isInfixOf`) totalLines)
    , testProperty "INCOMPLETE is written exactly when there is a gap, at any width" $ eachView $ \v (Positive w) -> forAll (listOf1 (oneof [knownRow, knownRow >>= damage Portfolio])) $ \rs ->
        any (inView v) rs ==>
          let text = render (Style False (Just w)) (Report v usd rs Nothing)
          in counterexample (T.unpack text) $ ("INCOMPLETE" `T.isInfixOf` text) === (exitStatus (total v rs) == 3)
    ]

broken :: Problem
broken = Failed Koios TimedOut

-- | A row at a price of ten.
known :: T.Text -> Rational -> Reward Rational -> Row
known t a r = Row t (Whole (Figure Set.empty a)) r (Right (Price Set.empty 10 fixtureTime)) []

eachView :: Testable t => (View -> t) -> Property
eachView = forAll (elements [Portfolio, Rewards])

knownRow :: Gen Row
knownRow = do
  a <- quantity
  r <- oneof [pure NotApplicable, Reward <$> someMarks <*> quantity]
  m <- someMarks
  p <- Price <$> someMarks <*> quantity <*> pure fixtureTime
  t <- elements ["BTC", "ETH", "AVAX"]
  pure (Row t (Whole (Figure m a)) r (Right p) [])
  where
    quantity = (\n -> fromInteger n / 1000) <$> choose (0, 10 ^ (9 :: Int))
    someMarks = Set.fromList <$> sublistOf [minBound .. maxBound]

-- | Replace one reading the view's total depends on.
damage :: View -> Row -> Gen Row
damage v row = do
  p <- elements [broken, Unrecognised "unrecognised", Failed Mempool Malformed]
  elements $
    [row {price = Left q} | q <- [Failed CoinPaprika RateLimited, NoPrice "no price", NoRate Unreachable]]
      <> case v of
        Portfolio -> [row {held = Unknown (p :| [])}, row {held = Partial (Figure Set.empty 1) (p :| [])}]
        Rewards -> [row {earned = RewardUnknown p}]
