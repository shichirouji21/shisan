-- | Bytes as hexadecimal text and as fixed-width numbers.
module Shisan.Bytes
  ( hex
  , unhex
  , bigEndian
  , littleEndian
  , toBigEndian
  ) where

import Data.ByteArray.Encoding (Base (Base16), convertFromBase, convertToBase)
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE

-- | With the prefix @0x@.
hex :: ByteString -> Text
hex b = "0x" <> TE.decodeLatin1 (convertToBase Base16 b)

-- | The prefix @0x@ and whole bytes; nothing else is accepted.
unhex :: Text -> Maybe ByteString
unhex t = T.stripPrefix "0x" t >>= either (const Nothing) Just . convertFromBase Base16 . TE.encodeUtf8

bigEndian, littleEndian :: ByteString -> Integer
bigEndian = BS.foldl' (\n b -> n * 256 + toInteger b) 0
littleEndian = bigEndian . BS.reverse

-- | A non-negative number in this many bytes.
toBigEndian :: Int -> Integer -> ByteString
toBigEndian size n = BS.pack [fromInteger (n `div` 256 ^ i) | i <- [size - 1, size - 2 .. 0]]
