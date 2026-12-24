-- | A Solana node with a few accounts.
module Test.Fake.Solana where

import Data.Aeson (Value (..), object, toJSON, (.=))
import qualified Data.Aeson.KeyMap as KM
import Data.ByteArray.Encoding (Base (Base64), convertToBase)
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import Data.Foldable (toList)
import Data.Text (Text)
import qualified Data.Text.Encoding as TE

import Test.Network
import qualified Test.Synthetic as Synthetic

data State = State
  { discovery :: Either Value [Text]
    -- ^ what @getProgramAccounts@ answers
  , accounts :: [(Text, (Integer, Text, ByteString))]
    -- ^ address, lamports, owner, data
  }

-- | A wallet with two stake accounts. The first holds 10 SOL of delegated
-- stake, an old rent reserve and an undelegated rest, the second only its
-- reserve beside 5 SOL.
staking :: State
staking =
  State
    { discovery = Right [Synthetic.solStake1, Synthetic.solStake2]
    , accounts =
        [ (Synthetic.sol, (2_000_000_000, system, ""))
        , (Synthetic.solStake1, (10_002_782_880, stakeProgram, stakeAccount 2 wallet))
        , (Synthetic.solStake2, (5_000_844_600, stakeProgram, stakeAccount 1 wallet))
        ]
    }

wallet :: ByteString
wallet = BS.replicate 32 0x33

system, stakeProgram :: Text
system = "11111111111111111111111111111111"
stakeProgram = "Stake11111111111111111111111111111111111111"

-- | A stake account of 200 bytes: state, rent reserve, stake authority (some
-- other key), withdraw authority, and then the lockup and the delegation.
stakeAccount :: Int -> ByteString -> ByteString
stakeAccount state withdrawer =
  BS.concat [BS.pack [fromIntegral state, 0, 0, 0], BS.pack [0x80, 0xd5, 0x22, 0, 0, 0, 0, 0], BS.replicate 32 0x99, withdrawer, BS.replicate 124 7]

network :: State -> Network
network state = rpc $ \method params -> case (method, params) of
  ("getProgramAccounts", [String p, Object o])
    | p == stakeProgram
    , Just (Array filters) <- KM.lookup "filters" o
    , toList filters == [object ["memcmp" .= object ["offset" .= (44 :: Int), "bytes" .= Synthetic.sol]]] ->
        fmap (toJSON . map (\a -> object ["pubkey" .= a, "account" .= account o (1, stakeProgram, "")])) (discovery state)
  ("getMultipleAccounts", [Array as, Object o]) ->
    Right (object ["context" .= object ["slot" .= (9 :: Int)], "value" .= [maybe Null (account o) (lookup a (accounts state)) | String a <- toList as]])
  _ -> Left (object ["code" .= (-32601 :: Int), "message" .= ("PROVIDER-TEXT" :: Text)])
  where
    account :: KM.KeyMap Value -> (Integer, Text, ByteString) -> Value
    account o (l, owner, content) =
      object ["lamports" .= l, "owner" .= owner, "data" .= [TE.decodeLatin1 (convertToBase Base64 (cut o content)), "base64"], "executable" .= False, "rentEpoch" .= (3 :: Int), "space" .= BS.length content]
    -- the slice that the request asks for
    cut o content = case KM.lookup "dataSlice" o of
      Just (Object s) | Just (Number from) <- KM.lookup "offset" s, Just (Number size) <- KM.lookup "length" s -> BS.take (truncate size) (BS.drop (truncate from) content)
      _ -> content
