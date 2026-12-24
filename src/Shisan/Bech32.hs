-- | Bech32 (BIP 173) and Bech32m (BIP 350) without the 90-character limit,
-- which Cardano addresses exceed.
module Shisan.Bech32
  ( Variant (..)
  , decodeBech32
  , encodeBech32
  , toBytes
  , fromBytes
  ) where

import Control.Monad (guard)
import Data.Bits (shiftL, shiftR, testBit, xor, (.&.), (.|.))
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import Data.Char (isAscii, isLower, isUpper, ord)
import Data.Text (Text)
import qualified Data.Text as T
import Data.Word (Word8)

data Variant = Bech32 | Bech32m
  deriving stock (Eq, Show)

alphabet :: Text
alphabet = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"

-- | The variant, the human-readable prefix in lower case and the data as
-- five-bit groups without the checksum.
decodeBech32 :: Text -> Maybe (Variant, Text, [Word8])
decodeBech32 input = do
  guard (T.length input <= 256)
  guard (T.all (\c -> isAscii c && c > ' ' && c < '\DEL') input)
  guard (not (T.any isUpper input && T.any isLower input))
  let text = T.toLower input
      (before, dataPart) = T.breakOnEnd "1" text
      prefix = T.dropEnd 1 before
  guard (not (T.null prefix) && T.length dataPart >= 6)
  groups <- traverse (\c -> fromIntegral <$> T.findIndex (== c) alphabet) (T.unpack dataPart)
  variant <- case polymod (expand prefix <> groups) of
    1 -> Just Bech32
    0x2bc830a3 -> Just Bech32m
    _ -> Nothing
  pure (variant, prefix, take (length groups - 6) groups)

encodeBech32 :: Variant -> Text -> [Word8] -> Text
encodeBech32 variant prefix groups =
  prefix <> "1" <> T.pack (map (T.index alphabet . fromIntegral) (groups <> checksum))
  where
    target = case variant of Bech32 -> 1; Bech32m -> 0x2bc830a3
    residue = polymod (expand prefix <> groups <> replicate 6 0) `xor` target
    checksum = [fromIntegral ((residue `shiftR` (5 * (5 - i))) .&. 31) | i <- [0 .. 5]]

expand :: Text -> [Word8]
expand prefix = map (`shiftR` 5) codes <> [0] <> map (.&. 31) codes
  where
    codes = map (fromIntegral . ord) (T.unpack prefix)

polymod :: [Word8] -> Int
polymod = foldl step 1
  where
    step chk v =
      let top = chk `shiftR` 25
          next = ((chk .&. 0x1ffffff) `shiftL` 5) `xor` fromIntegral v
      in foldl xor next [g | (i, g) <- zip [0 ..] generators, testBit top i]
    generators = [0x3b6a57b2, 0x26508e6d, 0x1ea119fa, 0x3d4233dd, 0x2a1462b3]

-- | Five-bit groups to bytes; padding must be short and zero.
toBytes :: [Word8] -> Maybe ByteString
toBytes = go 0 0 []
  where
    go :: Int -> Int -> [Word8] -> [Word8] -> Maybe ByteString
    go acc bits out [] = do
      guard (bits < 5 && acc .&. ((1 `shiftL` bits) - 1) == 0)
      pure (BS.pack (reverse out))
    go acc bits out (v : vs)
      | bits' >= 8 = go acc' (bits' - 8) (fromIntegral ((acc' `shiftR` (bits' - 8)) .&. 255) : out) vs
      | otherwise = go acc' bits' out vs
      where
        acc' = ((acc `shiftL` 5) .|. fromIntegral v) .&. 0xfff
        bits' = bits + 5

-- | Bytes to five-bit groups, padded with zero bits.
fromBytes :: ByteString -> [Word8]
fromBytes = go 0 0 . BS.unpack
  where
    go :: Int -> Int -> [Word8] -> [Word8]
    go acc bits rest
      | bits >= 5 = fromIntegral ((acc `shiftR` (bits - 5)) .&. 31) : go acc (bits - 5) rest
      | otherwise = case rest of
          b : bs -> go (((acc `shiftL` 8) .|. fromIntegral b) .&. 0xfff) (bits + 8) bs
          [] | bits > 0 -> [fromIntegral ((acc `shiftL` (5 - bits)) .&. 31)]
             | otherwise -> []
