-- | Algorand: the account and its stake in Réti pools, from algod.
module Shisan.Chain.Algorand (readAlgorand) where

import Control.Monad (unless)
import Control.Monad.Trans.Except (ExceptT, except, runExceptT, throwE, withExceptT)
import Data.Aeson (Value, withObject, withScientific, withText, (.:))
import Data.Aeson.Types (Parser, explicitParseField)
import Data.ByteArray.Encoding (Base (Base64), convertFromBase, convertToBase)
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import Data.List (nub)
import Data.List.NonEmpty (NonEmpty (..))
import qualified Data.Set as Set
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE

import Shisan.Address (AlgoAddress, algoBytes, algoText)
import Shisan.Bytes (bigEndian)
import Shisan.Decimal (naturalFromNumber)
import Shisan.Fetch
import Shisan.Report

-- | The application of the Réti validator registry on mainnet.
registry :: Integer
registry = 2714516089

-- | A staker's entry in the ledger of one pool.
data Stake = Stake
  { balance :: !Integer
    -- ^ what the pool owes the staker, credited rewards included
  , credited :: !Integer
    -- ^ rewards credited since the staker entered the pool; a partial
    -- withdrawal does not lower it
  , tokens :: !Integer
    -- ^ unclaimed units of the pool's reward token
  }

-- | In microalgos, all read at the round of the first answer. Staked ALGO is
-- in the pool's own account, so the account's amount and the pool balances
-- are disjoint; rewards credited by a pool are inside its balance.
readAlgorand :: Monad m => Fetch m -> AlgoAddress -> Maybe Integer -> m (Position Integer)
readAlgorand fetch address principal = either unread id <$> runExceptT reading
  where
    reading = do
      (amount', at) <- failed (askJson fetch (get Nodely ["v2", "accounts", algoText address] [("exclude", "all")]) account)
      -- the same "box not found" is answered for an application that does not
      -- exist, so the registry itself is read as well
      failed (askJson fetch (get Nodely ["v2", "applications", showT registry] []) theRegistry)
      listed <- failed (readBox fetch at registry ("sps" <> algoBytes address))
      pools <- maybe (pure []) (failed . except . poolsOf) listed
      stakes <- traverse (stakeIn at) pools
      let (stakePart, earned') = reckon principal stakes
      pure
        Position
          { parts = counted amount' :| [stakePart]
          , reward = earned'
          , notes = [Note "a pool's reward token has accumulated too; it is not valued here" | any ((> 0) . tokens) stakes]
          }

    stakeIn at pool = do
      ledger <- failed (readBox fetch at pool "stakers" >>= maybe malformed pure)
      entries <- failed (except (ledgerEntries ledger))
      case [stake | (staker, stake) <- entries, staker == algoBytes address] of
        [stake] -> pure stake
        _ -> throwE (Unrecognised "the Réti registry lists a pool that has no entry for this account")

    account = withObject "account" $ \o -> do
      answered <- o .: "address"
      unless (answered == algoText address) (fail "another account")
      (,) <$> explicitParseField whole o "amount" <*> explicitParseField whole o "round"
    theRegistry = withObject "application" $ \o -> do
      i <- explicitParseField whole o "id"
      unless (i == registry) (fail "another application")

failed :: Monad m => ExceptT Failure m a -> ExceptT Problem m a
failed = withExceptT (Failed Nodely)

-- | The staked part and the reward.
--
-- Without a principal the reward is what the pools have credited since entry,
-- as far as it is still there: a partial withdrawal counts as principal
-- first. With one it is the difference, which cannot be more than what the
-- pools have ever credited.
reckon :: Maybe Integer -> [Stake] -> (Part Integer, Reward Integer)
reckon principal stakes = case principal of
  Nothing -> (counted held', Reward (Set.fromList [PrincipalFirst | remaining > 0]) remaining)
  Just p
    | null stakes -> (Missing noStake, RewardUnknown noStake)
    | held' < p -> (counted held', RewardUnknown belowPrincipal)
    | held' - p > sum (map credited stakes) -> (counted held', RewardUnknown tooLow)
    | otherwise -> (counted held', Reward (Set.singleton FromPrincipal) (held' - p))
  where
    held' = sum (map balance stakes)
    remaining = sum [min (credited s) (balance s) | s <- stakes]
    tooLow = Principal "staked_principal is too low: the pools have credited less reward than that; add your later deposits to it"

-- | The content of an application's box at a round, or 'Nothing' if there is
-- no such box.
readBox :: Monad m => Fetch m -> Integer -> Integer -> ByteString -> Reading m (Maybe ByteString)
readBox fetch at application name = do
  response <- ask fetch (get Nodely ["v2", "applications", showT application, "box"] [("name", "b64:" <> encoded), ("round", showT at)])
  if status response == 404 && json (withObject "error" (.: "message")) (body response) == Right ("box not found" :: Text)
    then pure Nothing
    else Just <$> except (succeeded response >>= json box)
  where
    encoded = TE.decodeLatin1 (convertToBase Base64 name)
    box = withObject "box" $ \o -> do
      answered <- o .: "name"
      unless (answered == encoded) (fail "another box")
      explicitParseField (withText "value" (either (const (fail "not base64")) pure . convertFromBase Base64 . TE.encodeUtf8)) o "value"

-- | The registry's box of a staker: six slots of validator, pool number and
-- pool application, 8 bytes each; an unused slot is zero. There can be unused
-- slots before used ones.
poolsOf :: ByteString -> Either Failure [Integer]
poolsOf bytes
  | BS.length bytes /= 6 * 24 || any halfEmpty slots || nub pools /= pools = Left Malformed
  | otherwise = Right pools
  where
    slots = [map bigEndian (chunks 8 slot) | slot <- chunks 24 bytes]
    halfEmpty slot = any (== 0) slot && any (/= 0) slot
    pools = [pool | [_, _, pool] <- slots, pool /= 0]

-- | A pool's ledger: 200 entries of account, balance, credited rewards,
-- reward tokens and entry round. An unused entry has a zero account, though
-- its entry round can be left over.
ledgerEntries :: ByteString -> Either Failure [(ByteString, Stake)]
ledgerEntries bytes
  | BS.length bytes /= 200 * 64 = Left Malformed
  | otherwise = Right [(BS.take 32 e, Stake (number 32 e) (number 40 e) (number 48 e)) | e <- chunks 64 bytes]
  where
    number offset = bigEndian . BS.take 8 . BS.drop offset

chunks :: Int -> ByteString -> [ByteString]
chunks size bytes
  | BS.null bytes = []
  | otherwise = let (first, rest) = BS.splitAt size bytes in first : chunks size rest

whole :: Value -> Parser Integer
whole = withScientific "whole number" (maybe (fail "not a whole number") pure . naturalFromNumber)

showT :: Integer -> Text
showT = T.pack . show
