-- | Exact decimal numbers: reading them from text and JSON, and writing them
-- for people. Every quantity, price, rate and value in the program is a
-- 'Rational' or an 'Integer' of base units; nothing here or elsewhere uses
-- binary floating point.
--
-- Rounding happens once, here, when a number is written: to the nearest
-- displayed digit, halves away from zero.
module Shisan.Decimal
  ( -- * Reading
    parseDecimal
  , fromNumber
  , naturalFromNumber
  , parseNatural
  , fromBaseUnits
    -- * Writing
  , showAmount
  , showPrice
  , showMoney
  ) where

import Data.Char (isDigit)
import Data.Ratio (denominator, numerator)
import Data.Scientific (Scientific, base10Exponent, coefficient)
import Data.Text (Text)
import qualified Data.Text as T

-- | A plain non-negative decimal such as @12@ or @0.25@: ASCII digits with at
-- most one point between digits. No sign, exponent, separator or space.
parseDecimal :: Text -> Maybe Rational
parseDecimal t
  | T.length t > maxDigits = Nothing
  | otherwise = case T.splitOn "." t of
      [whole] | digits whole -> Just (fromInteger (readDigits whole))
      [whole, part]
        | digits whole, digits part ->
            Just (fromInteger (readDigits (whole <> part)) / fromInteger (10 ^ T.length part))
      _ -> Nothing

-- | A plain non-negative whole number of base units, as providers send it in
-- a JSON string.
parseNatural :: Text -> Maybe Integer
parseNatural t
  | digits t, T.length t <= maxDigits = Just (readDigits t)
  | otherwise = Nothing

digits :: Text -> Bool
digits t = not (T.null t) && T.all (\c -> isDigit c && c <= '9') t

readDigits :: Text -> Integer
readDigits = T.foldl' (\n c -> n * 10 + toInteger (fromEnum c - fromEnum '0')) 0

-- | Longer than any quantity a chain or a market can state.
maxDigits :: Int
maxDigits = 80

-- | A JSON number as an exact non-negative value. An exponent or a
-- coefficient outside a sane range is refused before it is expanded, so a
-- number such as @1e999999999@ cannot exhaust memory.
fromNumber :: Scientific -> Maybe Rational
fromNumber s
  | c < 0 || c >= 10 ^ maxDigits = Nothing
  | abs e > maxDigits = Nothing
  | e >= 0 = Just (fromInteger (c * 10 ^ e))
  | otherwise = Just (fromInteger c / fromInteger (10 ^ negate e))
  where
    c = coefficient s
    e = base10Exponent s

-- | A JSON number that must be a whole, non-negative count of base units.
naturalFromNumber :: Scientific -> Maybe Integer
naturalFromNumber s = do
  r <- fromNumber s
  if denominator r == 1 then Just (numerator r) else Nothing

-- | Base units of a coin with the given number of decimals, in whole coins.
fromBaseUnits :: Int -> Integer -> Rational
fromBaseUnits decimals n = fromInteger n / fromInteger (10 ^ decimals)

-- | A quantity of a coin: up to eight decimals, without trailing zeros.
showAmount :: Rational -> Text
showAmount = showTrimmed 0 8

-- | A unit price: at least two decimals, and as many as five significant
-- digits need (0.1286 stays 0.1286), up to twelve.
showPrice :: Rational -> Text
showPrice r = showTrimmed 2 places r
  where
    places
      | r >= 1 = max 2 (5 - T.length (T.pack (show (truncate r :: Integer))))
      | otherwise = min 12 (5 + leadingZeros r)

-- | Zeros between the point and the first significant digit of a value below
-- one, counted no further than the display can use.
leadingZeros :: Rational -> Int
leadingZeros r = length (takeWhile (< 1) (take 12 (drop 1 (iterate (* 10) r))))

-- | A sum of money with a fixed number of decimals.
showMoney :: Int -> Rational -> Text
showMoney places = showTrimmed places places

-- | Write a non-negative number with at most @most@ decimals, dropping
-- trailing zeros down to @least@. A nonzero number that would show as zero is
-- written as below the smallest displayed step.
showTrimmed :: Int -> Int -> Rational -> Text
showTrimmed least most r
  | r > 0 && scaled == 0 = "<" <> render least most 1
  | otherwise = render least most scaled
  where
    scaled = roundHalfUp (r * fromInteger (10 ^ most))

render :: Int -> Int -> Integer -> Text
render least most scaled
  | T.null part = grouped
  | otherwise = grouped <> "." <> part
  where
    padded = T.justifyRight (most + 1) '0' (T.pack (show scaled))
    (whole, allPlaces) = T.splitAt (T.length padded - most) padded
    (kept, rest) = T.splitAt least allPlaces
    part = kept <> T.dropWhileEnd (== '0') rest
    grouped = T.intercalate "," (reverse (map T.reverse (T.chunksOf 3 (T.reverse whole))))

roundHalfUp :: Rational -> Integer
roundHalfUp r = (2 * numerator r + denominator r) `div` (2 * denominator r)
