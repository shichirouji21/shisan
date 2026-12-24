{-# LANGUAGE DataKinds #-}

-- | Polkadot: the account on Asset Hub, where balances, staking and
-- nomination pools live, from JSON-RPC.
module Shisan.Chain.Polkadot (readPolkadot) where

import Control.Monad (unless, when)
import Control.Monad.Trans.Except (except, runExceptT)
import Crypto.Hash (Blake2b, Digest, hash)
import Data.Aeson (Value (Null), toJSON, withObject, withText, (.:))
import Data.Aeson.Types (Parser)
import qualified Data.ByteArray as BA
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import Data.List.NonEmpty (NonEmpty (..))
import Data.Text (Text)

import Shisan.Address (DotAddress, dotBytes)
import Shisan.Bytes (hex, littleEndian, toBigEndian, unhex)
import Shisan.Fetch
import Shisan.Report
import Shisan.XxHash (xxh64)

-- | In planck, all read at one finalized block.
--
-- Bonded, unbonding and pooled funds are holds inside the account's reserved
-- balance, so free plus reserved already contains them; @frozen@ is a limit on
-- spending and not an amount. The claimable pool reward is still in the
-- pool's own account and comes on top.
--
-- A slash that has reached the pool but not yet the member is still inside
-- the reserved balance, and the runtime tells how much it is: that much is
-- subtracted.
readPolkadot :: Monad m => Fetch m -> DotAddress -> m (Position Integer)
readPolkadot fetch address = either (unread . Failed PolkadotRpc) id <$> runExceptT reading
  where
    account = dotBytes address
    reading = do
      -- a shorter argument would be answered with a plausible zero
      when (BS.length account /= 32) malformed
      at <- askRpc fetch PolkadotRpc [""] (Call "chain_getFinalizedHead" []) (withText "hash" pure)
      let storage key = Call "state_getStorage" [toJSON (hex key), toJSON at]
          runtime name = Call "state_call" [toJSON ("NominationPoolsApi_" <> name :: Text), toJSON (hex account), toJSON at]
      answers <-
        askRpcs
          fetch
          PolkadotRpc
          [""]
          [ Call "state_getRuntimeVersion" [toJSON at]
          , storage (blakeKey systemAccount account)
          , storage (blakeKey balancesHolds account)
          , storage (xxKey stakingBonded account)
          , storage (xxKey poolMembers account)
          , runtime "pending_rewards"
          , runtime "member_pending_slash"
          , runtime "member_needs_delegate_migration"
          ]
      case answers of
        [version, balances, holds, bonded, member, claimable, slash, migration] -> do
          chain <- except (version >>= decodeResult (withObject "version" (.: "specName")))
          -- the Relay Chain answers the same calls with zeros
          unless (chain == ("statemint" :: Text)) malformed
          (free, reserved) <- except (balances >>= decodeResult (stored (0, 0) accountBalances))
          held' <- except (holds >>= decodeResult (stored (Just []) (Just . holdReasons)))
          isBonded <- except (bonded >>= decodeResult (stored False (exactly 32 True)))
          isMember <- except (member >>= decodeResult (stored False (const (Just True))))
          pendingReward <- except (claimable >>= decodeResult (returned (sized 16)))
          pendingSlash <- except (slash >>= decodeResult (returned (sized 16)))
          unmigrated <- except (migration >>= decodeResult (returned (sized 1)))
          when (pendingSlash > reserved || unmigrated > 1) malformed
          pure (settle (free + reserved - pendingSlash) pendingReward pendingSlash (unsupported isBonded isMember (unmigrated == 1) held') (free + pendingReward < existentialDeposit))
        _ -> malformed

    settle own pendingReward pendingSlash problem tooSmall =
      Position
        { parts = counted own :| counted pendingReward : [Missing p | Just p <- [problem]]
        , reward = maybe (rewarded pendingReward) RewardUnknown problem
        , notes =
            [HoldingNote "a slash of the nomination pool that is not yet taken from this account is already subtracted" | pendingSlash > 0]
              <> [Note "the pool reward is still too small to be claimed" | pendingReward > 0, tooSmall]
        }

-- | The position forms whose figures would be incomplete or wrong. The checks
-- fail closed: a hold that this version does not know is one of them.
unsupported :: Bool -> Bool -> Bool -> Maybe [ByteString] -> Maybe Problem
unsupported bonded member unmigrated holds = case holds of
  _ | bonded -> Just (Unrecognised "this account nominates directly; its unpaid era rewards are not computed and are missing here")
  Just reasons
    | all (`elem` knownReasons) reasons
    , directStake `notElem` reasons
    , member == (poolStake `elem` reasons)
    , not unmigrated ->
        Nothing
  _ -> Just (Unrecognised "the account's staking position has a form that this version does not recognise")

-- | The smallest balance an account can have, 0.01 DOT. A claim that would
-- leave less than this in the account is refused by the chain.
existentialDeposit :: Integer
existentialDeposit = 100_000_000

-- ---------------------------------------------------------------------------
-- Storage

-- | The hashed names of a pallet and one of its maps.
systemAccount, balancesHolds, stakingBonded, poolMembers :: ByteString
systemAccount = prefix 0x26aa394eea5630e07c48ae0c9558cef7b99d880ec681799c0cf30e8886371da9
balancesHolds = prefix 0xc2261276cc9d1f8598ea4b6a74b15c2f811187ede3c61f3269344d168d3e6337
stakingBonded = prefix 0x5f3e4907f716ac89b6347d15ececedca3ed14b45ed20d054f05e37e2542cfe70
poolMembers = prefix 0x7a6d38deaa01cb6e76ee69889f1696273c5f69e270d5b7a07f9996fe9e4e0488

prefix :: Integer -> ByteString
prefix = toBigEndian 32

-- | Keys of maps hashed with Blake2_128Concat and with Twox64Concat.
blakeKey, xxKey :: ByteString -> ByteString -> ByteString
blakeKey map' key = map' <> BA.convert (hash key :: Digest (Blake2b 128)) <> key
xxKey map' key = map' <> BS.reverse (toBigEndian 8 (toInteger (xxh64 key))) <> key

-- | A stored value, or what its absence means.
stored :: a -> (ByteString -> Maybe a) -> Value -> Parser a
stored absent decode v = case v of
  Null -> pure absent
  _ -> returned decode v

returned :: (ByteString -> Maybe a) -> Value -> Parser a
returned decode = withText "bytes" (maybe (fail "unexpected bytes") pure . (\t -> unhex t >>= decode))

exactly :: Int -> a -> ByteString -> Maybe a
exactly size value bytes = if BS.length bytes == size then Just value else Nothing

sized :: Int -> ByteString -> Maybe Integer
sized size bytes = exactly size (littleEndian bytes) bytes

-- | Free and reserved balance: four counters of 4 bytes, then free, reserved,
-- frozen and flags of 16 bytes each.
accountBalances :: ByteString -> Maybe (Integer, Integer)
accountBalances bytes = exactly 80 (number 16, number 32) bytes
  where
    number offset = littleEndian (BS.take 16 (BS.drop offset bytes))

-- | The reasons of the holds on an account: a count, then for each hold a
-- reason of 2 bytes and an amount of 16. 'Nothing' for any other layout.
holdReasons :: ByteString -> Maybe [ByteString]
holdReasons bytes = do
  (count, items) <- BS.uncons bytes
  let size = fromIntegral (count `div` 4)
  if count `mod` 4 == 0 && BS.length items == 18 * size
    then Just [BS.take 2 (BS.drop (18 * i) items) | i <- [0 .. size - 1]]
    else Nothing

poolStake, directStake :: ByteString
poolStake = BS.pack [0x53, 0]
directStake = BS.pack [0x59, 0]

-- | Holds that are the account's own money: preimages, session keys, message
-- aliases, asset creation, bounty curators, pool stake, staking keys,
-- election submissions, direct stake, code upload and address mapping. The
-- storage deposit of a contract (0x5a01) is absent, because it belongs to
-- those who paid it.
knownReasons :: [ByteString]
knownReasons = map BS.pack [[0x05, 0], [0x16, 0], [0x1f, 0], [0x38, 0], [0x44, 0], [0x53, 0], [0x54, 0], [0x58, 0], [0x59, 0], [0x5a, 0], [0x5a, 2]]
