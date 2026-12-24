-- | The parts of the Ethereum contract ABI that the program needs: calls with
-- one-word arguments, and strict reading of what comes back.
module Shisan.Abi
  ( callData
  , word
  , oneWord
  , threeWords
  , oneElement
  , SubCall (..)
  , aggregate
  , aggregated
  ) where

import Control.Monad (guard)
import Crypto.Hash (Digest, Keccak_256, hash)
import qualified Data.ByteArray as BA
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS

import Shisan.Bytes (bigEndian, toBigEndian)

-- | A call of the function with this signature, such as
-- @balanceOf(address)@. The selector is the start of the signature's hash.
callData :: ByteString -> [Integer] -> ByteString
callData signature arguments = BS.take 4 (BA.convert (hash signature :: Digest Keccak_256)) <> BS.concat (map word arguments)

word :: Integer -> ByteString
word = toBigEndian 32

-- | Exactly one word. An address without code answers with no bytes at all,
-- which is refused here instead of being read as zero.
oneWord :: ByteString -> Maybe Integer
oneWord bytes = bigEndian bytes <$ guard (BS.length bytes == 32)

threeWords :: ByteString -> Maybe (Integer, Integer, Integer)
threeWords bytes = do
  guard (BS.length bytes == 96)
  pure (at 0, at 1, at 2)
  where
    at i = bigEndian (BS.take 32 (BS.drop (32 * i) bytes))

-- | An array of exactly one word.
oneElement :: ByteString -> Maybe Integer
oneElement bytes = do
  (offset, size, element) <- threeWords bytes
  element <$ guard (offset == 32 && size == 1)

-- | A call inside an @aggregate3@ call of the Multicall3 contract.
data SubCall = SubCall {target :: !Integer, argument :: !ByteString}

-- | One call that makes all of these, letting each fail by itself.
aggregate :: [SubCall] -> ByteString
aggregate calls =
  BS.concat (callData "aggregate3((address,bool,bytes)[])" [32, count calls] : map word offsets <> bodies)
  where
    bodies = [BS.concat [word (target c), word 1, word 96, word (toInteger (BS.length (argument c))), padded (argument c)] | c <- calls]
    offsets = scanl (+) (32 * count calls) (map (toInteger . BS.length) (take (length calls - 1) bodies))
    padded b = b <> BS.replicate ((-BS.length b) `mod` 32) 0
    count = toInteger . length

-- | The answers of @aggregate3@ in the order of the calls; 'Nothing' inside
-- for a call that failed. There must be exactly as many as were asked for.
aggregated :: Int -> ByteString -> Maybe [Maybe ByteString]
aggregated expected bytes = do
  32 <- wordAt 0 bytes
  let array = BS.drop 32 bytes
  size <- wordAt 0 array
  guard (size == toInteger expected)
  let elements = BS.drop 32 array
  traverse (\i -> wordAt (32 * i) elements >>= \offset -> guard (offset < toInteger (BS.length elements)) >> result (BS.drop (fromInteger offset) elements)) [0 .. expected - 1]
  where
    result tuple = do
      success <- wordAt 0 tuple
      64 <- wordAt 32 tuple
      size <- wordAt 64 tuple
      guard (success <= 1 && size <= toInteger (BS.length tuple - 96))
      pure (if success == 1 then Just (BS.take (fromInteger size) (BS.drop 96 tuple)) else Nothing)
    wordAt offset b = oneWord (BS.take 32 (BS.drop offset b))
