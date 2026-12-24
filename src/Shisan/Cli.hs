-- | The command line, as a calculation from arguments to a command.
module Shisan.Cli
  ( Command (..)
  , Currency
  , usd
  , currencyCode
  , parseCurrency
  , minorUnits
  , parseArguments
  , helpText
  ) where

import Data.Char (isAsciiLower, isAsciiUpper)
import Data.Text (Text)
import qualified Data.Text as T

import Shisan.Report (View (..))

data Command
  = Help
  | Version
  | Show !View !Currency
  deriving stock (Eq, Show)

-- | A three-letter code in upper case.
newtype Currency = Currency {currencyCode :: Text}
  deriving stock (Eq, Show)

usd :: Currency
usd = Currency "USD"

parseCurrency :: Text -> Maybe Currency
parseCurrency t
  | T.length t == 3 && T.all (\c -> isAsciiLower c || isAsciiUpper c) t = Just (Currency (T.toUpper t))
  | otherwise = Nothing

-- | Decimals used for sums of money. These three currencies are used without
-- a minor unit; every other one is shown with two decimals.
minorUnits :: Currency -> Int
minorUnits (Currency code) = if code `elem` ["JPY", "KRW", "ISK"] then 0 else 2

-- | The command, or a message about the first argument that is wrong. The
-- message gives the position of the argument and never repeats its text.
parseArguments :: [Text] -> Either Text Command
parseArguments args
  | any (`elem` ["--help", "-h"]) args = Right Help
  | "--version" `elem` args = Right Version
  | otherwise = go Nothing Nothing (zip [1 :: Int ..] args)
  where
    go view currency rest = case rest of
      [] -> Right (Show (maybe Portfolio id view) (maybe usd id currency))
      (_, "--rewards") : more
        | Nothing <- view -> go (Just Rewards) currency more
        | otherwise -> Left "--rewards is given twice"
      (_, "--currency") : (_, code) : more -> withCurrency code more
      [(_, "--currency")] -> Left "--currency needs a three-letter code such as DKK"
      (n, arg) : more
        | Just code <- T.stripPrefix "--currency=" arg -> withCurrency code more
        | "-" `T.isPrefixOf` arg -> Left ("unknown option at position " <> T.pack (show n))
        | otherwise -> Left ("unexpected argument at position " <> T.pack (show n))
      where
        withCurrency code more
          | Just _ <- currency = Left "--currency is given twice"
          | Just c <- parseCurrency code = go view (Just c) more
          | otherwise = Left "--currency needs a three-letter code such as DKK"

helpText :: Text
helpText =
  T.unlines
    [ "Usage: shisan [--rewards] [--currency CODE]"
    , ""
    , "Show what the configured cryptocurrency holdings are worth now, and the"
    , "staking rewards that have accumulated and are not yet withdrawn."
    , ""
    , "Options:"
    , "  --rewards        show only the current rewards and their value"
    , "  --currency CODE  value in another currency, such as DKK or JPY (default USD)"
    , "  --version        print the version"
    , "  -h, --help       print this help"
    , ""
    , "Configuration: $XDG_CONFIG_HOME/shisan/config.toml, otherwise"
    , "~/.config/shisan/config.toml, with one table for each coin:"
    , ""
    , "  [BTC]"
    , "  address = \"...\""
    , ""
    , "  [AVAX]"
    , "  manual_amount = \"100\""
    , ""
    , "Exit status: 0 the total is complete, 1 usage error or unsupported"
    , "currency, 2 configuration error, 3 the total is INCOMPLETE, 4 internal error."
    , ""
    , "shisan only reads public data. Never give it a private key or a seed phrase."
    ]
