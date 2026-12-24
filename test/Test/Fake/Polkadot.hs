-- | An Asset Hub node for the synthetic account. The storage keys are written
-- out here; the hashes in them were computed by a separate implementation.
module Test.Fake.Polkadot where

import Data.Aeson (Value (..), object, (.=))
import qualified Data.ByteString as BS
import Data.ByteString (ByteString)
import Data.Text (Text)
import qualified Data.Text as T

import Shisan.Bytes (hex)
import Test.Network

data State = State
  { specName :: Text
  , account :: Maybe (Integer, Integer, Integer)
    -- ^ free, reserved, frozen
  , holds :: Maybe ByteString
  , bonded, member :: Maybe ByteString
  , pending, slash :: Integer
  , unmigrated :: Integer
  }

-- | A pool member: 1 DOT free, 20 reserved of which 19.5 are pool stake, and
-- 0.3 to claim. The frozen amount belongs in no figure.
pooled :: State
pooled =
  State
    { specName = "statemint"
    , account = Just (10_000_000_000, 200_000_000_000, 150_000_000_000)
    , holds = Just (holdList [(0x05, 0, 5_000_000_000), (0x53, 0, 195_000_000_000)])
    , bonded = Nothing
    , member = Just (BS.replicate 41 1)
    , pending = 3_000_000_000
    , slash = 0
    , unmigrated = 0
    }

-- | No staking of any kind; the emptied list of holds is still stored.
idle :: State
idle = pooled {account = Just (10_000_000_000, 0, 0), holds = Just (BS.pack [0]), member = Nothing, pending = 0}

holdList :: [(Int, Int, Integer)] -> ByteString
holdList items = BS.concat (BS.pack [fromIntegral (4 * length items)] : [BS.pack [fromIntegral a, fromIntegral b] <> little 16 n | (a, b, n) <- items])

little :: Int -> Integer -> ByteString
little width n = BS.pack [fromInteger (n `div` 256 ^ i) | i <- [0 .. width - 1]]

network :: State -> Network
network state = rpc $ \method params -> case (method, params) of
  ("chain_getFinalizedHead", []) -> Right (String block)
  ("state_getRuntimeVersion", [String b]) | b == block -> Right (object ["specName" .= specName state, "specVersion" .= (2007002 :: Int)])
  ("state_getStorage", [String key, String b]) | b == block -> maybe failure (Right . maybe Null (String . hex)) (lookup key storage)
  ("state_call", [String name, String argument, String b])
    | b == block, argument == "0x" <> me, Just bytes <- lookup name calls -> Right (String (hex bytes))
  _ -> failure
  where
    failure = Left (object ["code" .= (4003 :: Int), "message" .= ("PROVIDER-TEXT" :: Text)])
    block = "0x" <> T.replicate 32 "ab"
    storage =
      [ ("0x26aa394eea5630e07c48ae0c9558cef7b99d880ec681799c0cf30e8886371da9" <> blake, entry <$> account state)
      , ("0xc2261276cc9d1f8598ea4b6a74b15c2f811187ede3c61f3269344d168d3e6337" <> blake, holds state)
      , ("0x5f3e4907f716ac89b6347d15ececedca3ed14b45ed20d054f05e37e2542cfe70" <> twox, bonded state)
      , ("0x7a6d38deaa01cb6e76ee69889f1696273c5f69e270d5b7a07f9996fe9e4e0488" <> twox, member state)
      ]
    calls =
      [ ("NominationPoolsApi_pending_rewards", little 16 (pending state))
      , ("NominationPoolsApi_member_pending_slash", little 16 (slash state))
      , ("NominationPoolsApi_member_needs_delegate_migration", little 1 (unmigrated state))
      ]
    entry (free, reserved, frozen) = BS.concat [little 4 1, little 4 2, little 4 3, little 4 0, little 16 free, little 16 reserved, little 16 frozen, little 16 (2 ^ (127 :: Int))]

me, blake, twox :: Text
me = T.replicate 32 "55"
blake = "16195a83e5507aa5c01c414daeff3976" <> me
twox = "738e5d69d575224e" <> me
