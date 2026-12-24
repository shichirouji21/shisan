-- | Bitcoin: the confirmed balance of one address, from an Esplora API.
module Shisan.Chain.Bitcoin (readBitcoin) where

import Control.Monad (unless)
import Control.Monad.Trans.Except (runExceptT)
import Data.Aeson (Value, withObject, withScientific, (.:))
import Data.Aeson.Types (Parser, explicitParseField)
import Data.List.NonEmpty (NonEmpty (..))

import Shisan.Address (BtcAddress, btcText)
import Shisan.Decimal (naturalFromNumber)
import Shisan.Fetch
import Shisan.Report

data Stats = Stats {funded :: !Integer, spent :: !Integer}

-- | In satoshis. An address the chain has never seen has zero sums, which is
-- a known zero. Unconfirmed activity is not counted, only mentioned.
readBitcoin :: Monad m => Fetch m -> BtcAddress -> m (Position Integer)
readBitcoin fetch address = either (unread . Failed Mempool) id <$> runExceptT reading
  where
    reading = do
      (confirmed, pending) <- askJson fetch (get Mempool ["api", "address", btcText address] []) answer
      unless (funded confirmed >= spent confirmed) malformed
      pure
        Position
          { parts = counted (funded confirmed - spent confirmed) :| []
          , reward = NotApplicable
          , notes = [HoldingNote "unconfirmed transactions are not counted yet" | funded pending /= 0 || spent pending /= 0]
          }
    answer = withObject "address" $ \o -> do
      echoed <- o .: "address"
      unless (echoed == btcText address) (fail "another address")
      (,) <$> explicitParseField stats o "chain_stats" <*> explicitParseField stats o "mempool_stats"

stats :: Value -> Parser Stats
stats = withObject "stats" $ \o ->
  Stats <$> explicitParseField satoshis o "funded_txo_sum" <*> explicitParseField satoshis o "spent_txo_sum"

satoshis :: Value -> Parser Integer
satoshis = withScientific "satoshis" (maybe (fail "not a whole amount") pure . naturalFromNumber)
