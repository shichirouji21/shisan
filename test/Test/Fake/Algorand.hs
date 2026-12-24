-- | algod with the Réti registry and two pools.
module Test.Fake.Algorand where

import Data.Aeson (Value, object, (.=))
import Data.ByteArray.Encoding (Base (Base64), convertToBase)
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import Data.Text (Text)
import qualified Data.Text.Encoding as TE

import Shisan.Fetch
import Test.Network
import qualified Test.Synthetic as Synthetic

data State = State
  { balance :: Integer
  , registered :: Maybe ByteString
    -- ^ the staker's box in the registry
  , ledgers :: [(Text, ByteString)]
    -- ^ the box of each pool application
  }

-- | Two pools, listed with an unused slot before the second. In the second
-- pool more was credited than is left, which a partial withdrawal can cause.
staking :: State
staking =
  State
    { balance = 1_000_000
    , registered = Just (registryBox [(7, 1, 3001), (0, 0, 0), (9, 2, 3002)])
    , ledgers =
        [ ("3001", ledger [(other, 5_000_000, 4_000_000, 3, 60), (nobody, 0, 0, 0, 61), (me, 500_000_000, 20_000_000, 7, 62)])
        , ("3002", ledger [(me, 100_000_000, 130_000_000, 0, 63)])
        ]
    }

-- | Never staked.
idle :: State
idle = staking {registered = Nothing, ledgers = []}

me, other, nobody :: ByteString
me = BS.replicate 32 0x77
other = BS.replicate 32 0x78
nobody = BS.replicate 32 0

registryBox :: [(Integer, Integer, Integer)] -> ByteString
registryBox slots = BS.concat [number a <> number b <> number c | (a, b, c) <- take 6 (slots <> repeat (0, 0, 0))]

ledger :: [(ByteString, Integer, Integer, Integer, Integer)] -> ByteString
ledger entries = BS.concat [a <> number b <> number c <> number d <> number e | (a, b, c, d, e) <- take 200 (entries <> repeat (nobody, 0, 0, 0, 0))]

number :: Integer -> ByteString
number n = BS.pack [fromInteger (n `div` 256 ^ i) | i <- [7, 6 .. 0 :: Int]]

network :: State -> Network
network state request = case (path request, query request) of
  (["v2", "accounts", a], [("exclude", "all")]) | a == Synthetic.algo -> ok (account (balance state))
  (["v2", "applications", "2714516089"], []) -> ok (object ["id" .= (2714516089 :: Integer), "params" .= object ["creator" .= ("PROVIDER-TEXT" :: Text)]])
  (["v2", "applications", "2714516089", "box"], [("name", n), ("round", "68000000")]) | n == "b64:" <> base64 ("sps" <> me) -> box ("sps" <> me) (registered state)
  (["v2", "applications", pool, "box"], [("name", n), ("round", "68000000")]) | n == "b64:" <> base64 "stakers" -> box "stakers" (lookup pool (ledgers state))
  _ -> answer 400 "{\"message\":\"PROVIDER-TEXT\"}"
  where
    box name content = case content of
      Nothing -> answer 404 "{\"message\":\"box not found\"}"
      Just b -> ok (object ["name" .= base64 name, "round" .= (68000000 :: Integer), "value" .= base64 b])

account :: Integer -> Value
account n = object ["address" .= Synthetic.algo, "amount" .= n, "amount-without-pending-rewards" .= (n - 1), "pending-rewards" .= (1 :: Integer), "min-balance" .= (100000 :: Integer), "rewards" .= (5 :: Integer), "round" .= (68000000 :: Integer)]

base64 :: ByteString -> Text
base64 = TE.decodeLatin1 . convertToBase Base64
