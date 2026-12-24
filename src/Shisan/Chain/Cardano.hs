-- | Cardano: a stake account with everything under its credential, or a
-- single address that has none, from Koios.
module Shisan.Chain.Cardano (readCardano) where

import Control.Monad (unless)
import Control.Monad.Trans.Except (runExceptT)
import Data.Aeson (Value, object, withArray, withObject, withText, (.:), (.=))
import Data.Aeson.Types (Parser, explicitParseField)
import Data.Foldable (toList)
import Data.List.NonEmpty (NonEmpty (..))
import Data.Text (Text)

import Shisan.Address (AdaAddress (..), enterpriseText, stakeText)
import Shisan.Decimal (parseNatural)
import Shisan.Fetch
import Shisan.Report

-- | In lovelace.
--
-- The stake address was built from the configured address itself, so a payment
-- address that the chain has not seen yet still leads to its account. An
-- empty answer means that the credential or address was never used, which is a
-- known zero; an account that holds ADA without being registered is answered
-- like any other.
readCardano :: Monad m => Fetch m -> AdaAddress -> m (Position Integer)
readCardano fetch address = either (unread . Failed Koios) id <$> runExceptT reading
  where
    reading = case address of
      AdaStake stake -> do
        found <- askJson fetch (question "account_info" "_stake_addresses" (stakeText stake) "stake_address,status,total_balance,utxo,rewards_available") (list (account (stakeText stake)))
        case found of
          [] -> pure (Position (counted 0 :| []) (rewarded 0) [])
          [position] -> pure position
          _ -> malformed
      AdaEnterprise single -> do
        found <- askJson fetch (question "address_info" "_addresses" (enterpriseText single) "address,balance") (list (addressBalance (enterpriseText single)))
        case found of
          [] -> pure (Position (counted 0 :| []) NotApplicable [])
          [balance] -> pure (Position (counted balance :| []) NotApplicable [])
          _ -> malformed

    question endpoint key value columns =
      (post Koios ["api", "v1", endpoint] (object [key .= [value]])) {query = [("select", columns)]}

list :: (Value -> Parser a) -> Value -> Parser [a]
list item = withArray "list" (traverse item . toList)

-- | Unspent outputs plus the reward account. The provider's total is exactly
-- their sum; it serves as a check and is never added. A key that is not
-- registered cannot hold rewards.
account :: Text -> Value -> Parser (Position Integer)
account wanted = withObject "account" $ \o -> do
  named wanted =<< o .: "stake_address"
  status' <- o .: "status"
  utxo <- explicitParseField lovelace o "utxo"
  rewards <- explicitParseField lovelace o "rewards_available"
  whole <- explicitParseField lovelace o "total_balance"
  unless (whole == utxo + rewards) (fail "the parts do not add up")
  case status' :: Text of
    "registered" -> pure ()
    "not registered" | rewards == 0 -> pure ()
    _ -> fail "unknown state of the account"
  pure (Position (counted utxo :| [counted rewards]) (rewarded rewards) [])

addressBalance :: Text -> Value -> Parser Integer
addressBalance wanted = withObject "address" $ \o -> do
  named wanted =<< o .: "address"
  explicitParseField lovelace o "balance"

named :: Text -> Text -> Parser ()
named wanted answered = unless (answered == wanted) (fail "another address")

lovelace :: Value -> Parser Integer
lovelace = withText "lovelace" (maybe (fail "not a whole amount") pure . parseNatural)
