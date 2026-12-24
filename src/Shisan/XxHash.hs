-- | XXH64 with seed 0. Substrate chains use it for the keys of some storage
-- maps, where it only spreads the keys; it protects nothing.
module Shisan.XxHash (xxh64) where

import Data.Bits (rotateL, shiftL, shiftR, xor, (.|.))
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import Data.Word (Word64)

xxh64 :: ByteString -> Word64
xxh64 input = avalanche (tailBytes (start + fromIntegral size) rest)
  where
    size = BS.length input
    (start, rest)
      | size >= 32 = stripes (prime1 + prime2, prime2, 0, negate prime1) input
      | otherwise = (prime5, input)

-- | Consume 32 bytes at a time in four lanes, then merge the lanes.
stripes :: (Word64, Word64, Word64, Word64) -> ByteString -> (Word64, ByteString)
stripes (a, b, c, d) bytes
  | BS.length bytes >= 32 =
      let lane acc i = step acc (little 8 (BS.drop i bytes))
      in stripes (lane a 0, lane b 8, lane c 16, lane d 24) (BS.drop 32 bytes)
  | otherwise = (foldl merge (rotateL a 1 + rotateL b 7 + rotateL c 12 + rotateL d 18) [a, b, c, d], bytes)
  where
    merge h acc = (h `xor` step 0 acc) * prime1 + prime4

-- | The last 0 to 31 bytes.
tailBytes :: Word64 -> ByteString -> Word64
tailBytes h bytes
  | BS.length bytes >= 8 = tailBytes (rotateL (h `xor` step 0 (little 8 bytes)) 27 * prime1 + prime4) (BS.drop 8 bytes)
  | BS.length bytes >= 4 = tailBytes (rotateL (h `xor` (little 4 bytes * prime1)) 23 * prime2 + prime3) (BS.drop 4 bytes)
  | otherwise = BS.foldl' (\x byte -> rotateL (x `xor` (fromIntegral byte * prime5)) 11 * prime1) h bytes

step :: Word64 -> Word64 -> Word64
step acc value = rotateL (acc + value * prime2) 31 * prime1

avalanche :: Word64 -> Word64
avalanche h0 = h2 `xor` (h2 `shiftR` 32)
  where
    h1 = (h0 `xor` (h0 `shiftR` 33)) * prime2
    h2 = (h1 `xor` (h1 `shiftR` 29)) * prime3

-- | The first bytes as a little-endian number.
little :: Int -> ByteString -> Word64
little n = BS.foldr (\byte acc -> (acc `shiftL` 8) .|. fromIntegral byte) 0 . BS.take n

prime1, prime2, prime3, prime4, prime5 :: Word64
prime1 = 0x9E3779B185EBCA87
prime2 = 0xC2B2AE3D27D4EB4F
prime3 = 0x165667B19E3779F9
prime4 = 0x85EBCA77C2B2AE63
prime5 = 0x27D4EB2F165667C5
