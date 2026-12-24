-- | Koios, for one stake account or one address.
module Test.Fake.Cardano where

import Data.Aeson (Value, object, (.=))
import Data.Text (Text)

import Shisan.Fetch
import Test.Network
import qualified Test.Synthetic as Synthetic

data Account = Account
  { status' :: Text
  , total, utxo, available :: Text
  }

-- | Lifetime rewards and withdrawals, the deposit and the refund are nonzero
-- and must not appear in any figure.
staking :: Maybe Account
staking = Just (Account "registered" "5250000" "5000000" "250000")

network :: Maybe Account -> Network
network state request = case (path request, payload request) of
  (["api", "v1", "account_info"], Just b) | b == object ["_stake_addresses" .= [Synthetic.adaStake]] -> ok (maybe [] (pure . account) state)
  (["api", "v1", "address_info"], Just b) | b == object ["_addresses" .= [Synthetic.adaEnterprise]] -> ok (maybe [] (pure . single . utxo) state)
  _ -> answer 500 "PROVIDER-TEXT"

account :: Account -> Value
account a =
  object
    [ "stake_address" .= Synthetic.adaStake
    , "status" .= status' a
    , "delegated_pool" .= ("PROVIDER-TEXT" :: Text)
    , "total_balance" .= total a
    , "utxo" .= utxo a
    , "rewards" .= ("900000" :: Text)
    , "withdrawals" .= ("650000" :: Text)
    , "rewards_available" .= available a
    , "deposit" .= ("2000000" :: Text)
    , "reserves" .= ("11" :: Text)
    , "treasury" .= ("13" :: Text)
    , "proposal_refund" .= ("17" :: Text)
    ]

single :: Text -> Value
single balance = object ["address" .= Synthetic.adaEnterprise, "balance" .= balance, "stake_address" .= (Nothing :: Maybe Text), "utxo_set" .= [object ["value" .= ("3" :: Text)]]]
