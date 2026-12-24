-- | Solana: the wallet and its native stake accounts, from JSON-RPC.
module Shisan.Chain.Solana (readSolana) where

import Control.Monad (unless)
import Control.Monad.Trans.Except (runExceptT)
import Data.Aeson (Value (Null), object, toJSON, withArray, withObject, withScientific, (.:), (.=))
import Data.Aeson.Types (Parser, explicitParseField)
import Data.ByteArray.Encoding (Base (Base64), convertFromBase)
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import Data.Foldable (toList)
import Data.List.NonEmpty (NonEmpty (..))
import Data.Text (Text)
import qualified Data.Text.Encoding as TE

import Shisan.Address (SolAddress, parseSol, solBytes, solText)
import Shisan.Config (StakeAccounts (..))
import Shisan.Decimal (naturalFromNumber)
import Shisan.Fetch
import Shisan.Report

-- | An account as it is stored; only the first bytes of its data are read.
data Account = Account
  { lamports :: !Integer
  , owner :: !Text
  , content :: !ByteString
  }

-- | In lamports. A stake account's lamports contain the delegated stake with
-- its compounded rewards, the rent reserve and any undelegated rest, whatever
-- its activation state, so they are the whole of what it holds.
--
-- The configuration alone decides which stake accounts count: the named ones,
-- or all whose withdraw authority is the wallet.
readSolana :: Monad m => Fetch m -> SolAddress -> StakeAccounts -> Maybe Integer -> m (Position Integer)
readSolana fetch wallet selection principal = do
  listed <- case selection of
    Named accounts -> pure (Right accounts)
    Discovered -> runExceptT (discover fetch wallet)
  found <- runExceptT (readAccounts fetch (wallet : either (const []) id listed))
  pure $ case found of
    Left failure -> unread (Failed SolanaRpc failure)
    Right [] -> unread (Failed SolanaRpc Malformed)
    Right (own : stakes) ->
      let staked = either (Left . NoDiscovery) (const (sum <$> traverse stakeOf stakes)) listed
          (stakeParts, earned') = case staked of
            Left problem -> ([Missing problem], RewardUnknown problem)
            Right value -> let (problems, r) = overPrincipal 0 False principal value in (counted value : map Missing problems, r)
      in Position (walletPart own :| stakeParts) earned' [namedOnly | Named _ <- [selection]]
  where
    namedOnly = Note "only the stake accounts named in staking_address are read; others of this wallet are not looked for"

    -- an account that does not exist holds nothing
    walletPart found = case found of
      Nothing -> counted 0
      Just a
        | owner a == systemProgram -> counted (lamports a)
        | otherwise -> Missing (Unrecognised "the address is not a wallet but an account of a program; use the wallet's own address")

    stakeOf found = case found of
      Just a
        | owner a == stakeProgram, holdsStake (content a), BS.take 32 (BS.drop 44 (content a)) == solBytes wallet -> Right (lamports a)
      -- closed since it was listed: its lamports are elsewhere by now
      Nothing | Discovered <- selection -> Right 0
      _ -> Left (Unrecognised "a stake account does not exist or does not have this wallet as its withdraw authority; check staking_address")

-- | The state in the first four bytes: 1 initialized, 2 delegated.
holdsStake :: ByteString -> Bool
holdsStake bytes = BS.take 4 bytes `elem` [BS.pack [1, 0, 0, 0], BS.pack [2, 0, 0, 0]] && BS.length bytes == headerSize

-- | Up to the end of the withdraw authority: state, rent reserve, stake
-- authority, withdraw authority.
headerSize :: Int
headerSize = 4 + 8 + 32 + 32

systemProgram, stakeProgram :: Text
systemProgram = "11111111111111111111111111111111"
stakeProgram = "Stake11111111111111111111111111111111111111"

-- | All stake accounts whose withdraw authority (at byte 44) is the wallet.
discover :: Monad m => Fetch m -> SolAddress -> Reading m [SolAddress]
discover fetch wallet = askRpc fetch SolanaRpc [""] (Call "getProgramAccounts" [toJSON stakeProgram, options]) (list address)
  where
    options =
      object
        [ "commitment" .= finalized
        , "encoding" .= ("base64" :: Text)
        , "dataSlice" .= slice 0
        , "filters" .= [object ["memcmp" .= object ["offset" .= (44 :: Int), "bytes" .= solText wallet]]]
        ]
    address = withObject "account" $ \o -> o .: "pubkey" >>= either (const (fail "not an address")) pure . parseSol

-- | The accounts in the given order. Up to a hundred are read in one call and
-- therefore at one slot.
readAccounts :: Monad m => Fetch m -> [SolAddress] -> Reading m [Maybe Account]
readAccounts fetch addresses = case splitAt 100 addresses of
  ([], _) -> pure []
  (now, later) -> do
    found <- askRpc fetch SolanaRpc [""] (Call "getMultipleAccounts" [toJSON (map solText now), options]) (withObject "accounts" (\o -> explicitParseField (list account) o "value"))
    unless (length found == length now) malformed
    (found <>) <$> readAccounts fetch later
  where
    options = object ["commitment" .= finalized, "encoding" .= ("base64" :: Text), "dataSlice" .= slice headerSize]
    account v = case v of
      Null -> pure Nothing
      _ -> Just <$> withObject "account" fields v
    fields o =
      Account
        <$> explicitParseField (withScientific "lamports" (maybe (fail "not a whole amount") pure . naturalFromNumber)) o "lamports"
        <*> o .: "owner"
        <*> (o .: "data" >>= decoded)
    decoded d = case d of
      [text, "base64"] -> either (const (fail "not base64")) pure (convertFromBase Base64 (TE.encodeUtf8 text))
      _ -> fail "not base64"

finalized :: Text
finalized = "finalized"

slice :: Int -> Value
slice size = object ["offset" .= (0 :: Int), "length" .= size]

list :: (Value -> Parser a) -> Value -> Parser [a]
list item = withArray "list" (traverse item . toList)
