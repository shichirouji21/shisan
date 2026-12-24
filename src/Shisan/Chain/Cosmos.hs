-- | Cosmos Hub: liquid, delegated and unbonding ATOM and the outstanding
-- staking rewards, from the REST interface of a node.
module Shisan.Chain.Cosmos (readCosmos) where

import Control.Monad (unless, when)
import Control.Monad.Trans.Except (except, runExceptT)
import qualified Data.Aeson.Key as Key
import Data.Aeson (Value (Null), withArray, withObject, withText, (.:))
import Data.Aeson.Types (Parser, explicitParseField)
import Data.Foldable (toList)
import Data.List.NonEmpty (NonEmpty (..))
import Data.Text (Text)
import qualified Data.Text as T

import Shisan.Address (AtomAddress, atomText)
import Shisan.Decimal (parseDecimal, parseNatural)
import Shisan.Fetch
import Shisan.Report

-- | In @uatom@. Every read after the first asks for the block height of the
-- first, so a claim or a delegation in between cannot be counted twice.
--
-- The four parts are disjoint: the bank balance excludes delegated and
-- unbonding coins, and outstanding rewards sit in the distribution module
-- until they are withdrawn.
readCosmos :: Monad m => Fetch m -> AtomAddress -> m (Position Integer)
readCosmos fetch address = either (unread . Failed CosmosHub) id <$> runExceptT reading
  where
    account = atomText address
    reading = do
      first <- ask fetch (get CosmosHub ["cosmos", "bank", "v1beta1", "balances", account, "by_denom"] [("denom", native)])
      liquid <- except (succeeded first >>= json (withObject "balance" (\o -> explicitParseField nativeCoin o "balance")))
      height <- maybe malformed pure (header "x-cosmos-block-height" first >>= \h -> h <$ parseNatural h)
      let at request = request {headers = [("x-cosmos-block-height", height)]}
      delegated <- paged fetch at ["cosmos", "staking", "v1beta1", "delegations", account] "delegation_responses" delegation
      unbonding <- paged fetch at ["cosmos", "staking", "v1beta1", "delegators", account, "unbonding_delegations"] "unbonding_responses" unbondingEntries
      (perValidator, foreignRewards) <-
        askJson fetch (at (get CosmosHub ["cosmos", "distribution", "v1beta1", "delegators", account, "rewards"] [])) outstanding
      let rewards = sum perValidator
      pure
        Position
          { parts = counted liquid :| [counted (sum delegated), counted (sum (concat unbonding)), counted rewards]
          , reward = rewarded rewards
          , notes = [Note "rewards in other denominations are outstanding too; they are not valued here" | foreignRewards]
          }

native :: Text
native = "uatom"

-- | All pages of a list. A page that cannot be read, or more pages than an
-- account can plausibly have, makes the whole list unavailable.
paged :: Monad m => Fetch m -> (Request -> Request) -> [Text] -> Text -> (Value -> Parser a) -> Reading m [a]
paged fetch at segments field item = go (100 :: Int) Nothing
  where
    go 0 _ = malformed
    go left key = do
      let page = ("pagination.limit", "200") : [("pagination.key", k) | Just k <- [key]]
      (items, next) <- askJson fetch (at (get CosmosHub segments page)) answer
      when (next == key && next /= Nothing) malformed
      case next of
        Nothing -> pure items
        Just _ -> (items <>) <$> go (left - 1) next
    answer = withObject "page" $ \o -> do
      items <- explicitParseField (list item) o (Key.fromText field)
      pagination <- o .: "pagination"
      next <- explicitParseField nextKey pagination "next_key"
      pure (items, next)
    nextKey v = case v of
      Null -> pure Nothing
      _ -> withText "key" (\t -> pure (if T.null t then Nothing else Just t)) v

list :: (Value -> Parser a) -> Value -> Parser [a]
list item = withArray "list" (traverse item . toList)

-- | The current value of a delegation. Its @shares@ are not an amount: they
-- differ from the balance once the validator has been slashed.
delegation :: Value -> Parser Integer
delegation = withObject "delegation" $ \o -> explicitParseField nativeCoin o "balance"

-- | What each unbonding entry will still pay out; @initial_balance@ ignores
-- a later slash.
unbondingEntries :: Value -> Parser [Integer]
unbondingEntries = withObject "unbonding delegation" $ \o ->
  explicitParseField (list (withObject "entry" (\e -> explicitParseField wholeText e "balance"))) o "entries"

-- | The outstanding reward at each validator in whole @uatom@, and whether
-- there is any reward in another denomination. A withdrawal pays each
-- delegation's reward rounded down, so that is how it is counted.
outstanding :: Value -> Parser ([Integer], Bool)
outstanding = withObject "rewards" $ \o -> do
  perValidator <- explicitParseField (list (withObject "validator" (\v -> explicitParseField (list decCoin) v "reward"))) o "rewards"
  let coins = concat perValidator
  pure ([floor a | (d, a) <- coins, d == native], or [a > 0 | (d, a) <- coins, d /= native])
  where
    decCoin = withObject "coin" $ \c -> do
      denom <- c .: "denom"
      quantity <- explicitParseField (withText "amount" (maybe (fail "not a decimal") pure . parseDecimal)) c "amount"
      pure (denom :: Text, quantity)

nativeCoin :: Value -> Parser Integer
nativeCoin = withObject "coin" $ \o -> do
  denom <- o .: "denom"
  unless (denom == native) (fail "another denomination")
  explicitParseField wholeText o "amount"

wholeText :: Value -> Parser Integer
wholeText = withText "whole amount" (maybe (fail "not a whole amount") pure . parseNatural)
