-- | Base58 with the Bitcoin alphabet, as Bitcoin, Solana and Polkadot
-- addresses use it.
module Shisan.Base58
  ( decodeBase58
  , encodeBase58
  ) where

import Control.Monad (guard)
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import Data.Text (Text)
import qualified Data.Text as T

alphabet :: Text
alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

-- | Decode; a leading @1@ stands for a leading zero byte.
decodeBase58 :: Text -> Maybe ByteString
decodeBase58 t = do
  -- the longest address here is well below this; it bounds the work
  guard (T.length t <= 128)
  values <- traverse digit (T.unpack t)
  let zeros = T.length (T.takeWhile (== '1') t)
      number = foldl (\n d -> n * 58 + toInteger d) 0 values
  pure (BS.replicate zeros 0 <> bigEndian number)
  where
    digit c = T.findIndex (== c) alphabet

encodeBase58 :: ByteString -> Text
encodeBase58 bytes = T.replicate zeros "1" <> T.pack (go (fromBigEndian bytes) "")
  where
    zeros = BS.length (BS.takeWhile (== 0) bytes)
    go 0 acc = acc
    go n acc = let (q, r) = n `divMod` 58 in go q (T.index alphabet (fromInteger r) : acc)

bigEndian :: Integer -> ByteString
bigEndian = BS.reverse . BS.unfoldr step
  where
    step 0 = Nothing
    step n = let (q, r) = n `divMod` 256 in Just (fromInteger r, q)

fromBigEndian :: ByteString -> Integer
fromBigEndian = BS.foldl' (\n b -> n * 256 + toInteger b) 0
