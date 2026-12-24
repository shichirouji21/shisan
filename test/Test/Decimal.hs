module Test.Decimal (tests) where

import Data.Aeson (Value (Number), decodeStrict)
import Data.ByteString (ByteString)
import Data.Ratio ((%))
import Data.Text (Text)
import qualified Data.Text as T
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (testCase, (@?=))
import Test.Tasty.QuickCheck (NonNegative (..), testProperty, (===))

import Shisan.Decimal

tests :: TestTree
tests =
  testGroup
    "exact decimals"
    [ testCase "plain decimals are read exactly" $ do
        parseDecimal "0.1" @?= Just (1 % 10)
        parseDecimal "12" @?= Just 12
        parseDecimal "007.50" @?= Just (15 % 2)
        parseDecimal "123456789012345678901234567890.000000000000000001" @?= Just (123456789012345678901234567890 + 1 % 10 ^ (18 :: Int))
    , testCase "anything else is refused" $
        mapM_
          (\t -> (t, parseDecimal t) @?= (t, Nothing))
          (["", ".", "1.", ".5", "-1", "+1", "1e3", "1E3", "0x10", "1_000", "1,5", " 1", "1 ", "NaN", "Infinity", "inf", "1.2.3", "\x0661", T.replicate 81 "9"] :: [Text])
    , testCase "JSON numbers are read exactly" $ do
        number "47960.11615246089" @?= Just (4796011615246089 % 10 ^ (11 :: Int))
        number "0.1" @?= Just (1 % 10)
        number "1e3" @?= Just 1000
    , testCase "negative and absurd JSON numbers are refused without being expanded" $ do
        number "-1" @?= Nothing
        number "1e999999999" @?= Nothing
        number "1e-999999999" @?= Nothing
        number ("1" <> "000000000000000000000000000000000000000000000000000000000000000000000000000000000") @?= Nothing
    , testCase "a count of base units must be whole" $ do
        (decodeStrict "12" >>= whole) @?= Just 12
        (decodeStrict "12.5" >>= whole) @?= Nothing
        parseNatural "00012" @?= Just 12
        parseNatural "12.0" @?= Nothing
    , testCase "quantities" $
        map showAmount [0, 1, 1 % 2, 1234567, 123456789 % 100000000, 1 % 10 ^ (8 :: Int), 1 % 10 ^ (9 :: Int), 5 % 10 ^ (9 :: Int)]
          @?= ["0", "1", "0.5", "1,234,567", "1.23456789", "0.00000001", "<0.00000001", "0.00000001"]
    , testCase "prices keep five significant digits and at least two decimals" $
        map showPrice [47960.11615, 2950, 5.12341, 0.1286, 0.99999, 0.000012344, 1 % 10 ^ (20 :: Int), 999.995, 12.3456]
          @?= ["47,960.12", "2,950.00", "5.1234", "0.1286", "0.99999", "0.000012344", "<0.000000000001", "1,000.00", "12.346"]
    , testCase "money" $ do
        map (showMoney 2) [0, 0.004, 0.005, 1.005, 1234567.891] @?= ["0.00", "<0.01", "0.01", "1.01", "1,234,567.89"]
        map (showMoney 0) [0, 0.4, 0.5, 1234.5] @?= ["0", "<1", "1", "1,235"]
    , testProperty "a nonzero quantity is never written as zero" $ \(NonNegative n) (NonNegative d) ->
        let r = (n + 1) % (d + 1) :: Rational in (showAmount r == "0") === False
    , testProperty "base units survive the round trip" $ \(NonNegative n) ->
        (parseDecimal (T.filter (/= ',') (showAmount (fromBaseUnits 8 n)))) === Just (fromBaseUnits 8 n)
    ]
  where
    number :: ByteString -> Maybe Rational
    number t = case decodeStrict t of
      Just (Number s) -> fromNumber s
      _ -> error "the test is not a JSON number"
    whole v = case v of
      Number s -> naturalFromNumber s
      _ -> Nothing
