-- | The configuration file: one TOML table per ticker, validated completely
-- before anything is fetched.
--
-- A message names the line, the table and the key and says what is expected.
-- It never repeats a configured value, because that may be an address.
module Shisan.Config
  ( Entry (..)
  , Source (..)
  , StakeAccounts (..)
  , ConfigError (..)
  , parseConfig
  , PriceId
  , priceIdText
  , parsePriceId
  , PriceSource (..)
  , priceSource
  , earnsRewards
  ) where

import Data.ByteString (ByteString)
import Data.Char (isAsciiLower, isAsciiUpper, isDigit)
import Data.Either (partitionEithers)
import Data.List (nub, sortOn)
import qualified Data.Map.Strict as Map
import Data.Ratio (denominator, numerator)
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Toml.Semantics (SemanticError (errorAnn), Table' (MkTable), Value' (..), semantics)
import Toml.Syntax (Located (locPosition), Position (posIndex, posLine), parseRawToml)

import Shisan.Address
import Shisan.Decimal (parseDecimal)

-- | One configured coin.
data Entry = Entry
  { entryTicker :: !Text
    -- ^ in upper case
  , entrySource :: !Source
  }
  deriving stock (Eq, Show)

-- | Where the holding comes from. A principal is in base units.
data Source
  = Bitcoin !BtcAddress
  | Ethereum !EthAddress !(Maybe Integer)
  | Solana !SolAddress !StakeAccounts !(Maybe Integer)
  | Cardano !AdaAddress
  | Polkadot !DotAddress
  | Cosmos !AtomAddress
  | Algorand !AlgoAddress !(Maybe Integer)
  | -- | The complete holding, the part of it that is reward, and the market
    -- identifier, when configured.
    Manual !Rational !(Maybe Rational) !(Maybe PriceId)
  deriving stock (Eq, Show)

-- | Which stake accounts count for a Solana wallet.
data StakeAccounts = Discovered | Named ![SolAddress]
  deriving stock (Eq, Show)

-- | A CoinPaprika identifier such as @avax-avalanche@: lower-case letters,
-- digits and hyphens, safe to print and to put in a path.
newtype PriceId = PriceId {priceIdText :: Text}
  deriving stock (Eq, Ord, Show)

parsePriceId :: Text -> Maybe PriceId
parsePriceId t
  | T.length t >= 3 && T.length t <= 100 && T.all (\c -> isAsciiLower c || isDigit' c || c == '-') t && T.any (== '-') t = Just (PriceId t)
  | otherwise = Nothing

isDigit' :: Char -> Bool
isDigit' c = isDigit c && c <= '9'

data PriceSource = PricedAs !PriceId | PricedBySymbol
  deriving stock (Eq, Show)

-- | How the coin is priced: by its fixed or configured identifier, or by
-- looking the ticker up at the market source.
priceSource :: Entry -> PriceSource
priceSource entry = case entrySource entry of
  Manual _ _ (Just i) -> PricedAs i
  _ -> maybe PricedBySymbol PricedAs (Map.lookup (entryTicker entry) supported)

-- | The coins that can be read from an address, with their identifiers.
supported :: Map.Map Text PriceId
supported =
  PriceId
    <$> Map.fromList
      [ ("BTC", "btc-bitcoin")
      , ("ETH", "eth-ethereum")
      , ("SOL", "sol-solana")
      , ("ADA", "ada-cardano")
      , ("DOT", "dot-polkadot")
      , ("ATOM", "atom-cosmos")
      , ("ALGO", "algo-algorand")
      ]

-- | Whether the coin can carry a staking reward at all, as far as the
-- configuration alone tells.
earnsRewards :: Entry -> Bool
earnsRewards entry = case entrySource entry of
  Bitcoin _ -> False
  Cardano (AdaEnterprise _) -> False
  Manual _ Nothing _ -> False
  _ -> True

-- ---------------------------------------------------------------------------
-- Errors

data ConfigError = ConfigError
  { errorLine :: !(Maybe Int)
  , errorText :: !Text
  }
  deriving stock (Eq, Show)

-- | A validation that collects every error instead of stopping at the first.
newtype Check a = Check (Either [ConfigError] a)
  deriving stock (Functor)

instance Applicative Check where
  pure = Check . Right
  Check (Left a) <*> Check (Left b) = Check (Left (a <> b))
  Check (Left a) <*> Check (Right _) = Check (Left a)
  Check (Right f) <*> Check r = Check (f <$> r)

runCheck :: Check a -> Either [ConfigError] a
runCheck (Check r) = r

-- ---------------------------------------------------------------------------
-- Parsing

-- | The entries in the order of their tables in the file.
parseConfig :: ByteString -> Either [ConfigError] [Entry]
parseConfig bytes = do
  text <- either (const (Left [ConfigError Nothing "the file is not valid UTF-8"])) Right (TE.decodeUtf8' bytes)
  exprs <- either (Left . pure . syntaxError . posLine . locPosition) Right (parseRawToml text)
  MkTable tables <- either (Left . pure . syntaxError . posLine . errorAnn) Right (semantics exprs)
  let inOrder = sortOn (\(_, (at, _)) -> posIndex at) (Map.toList tables)
      (errors, entries) = partitionEithers [runCheck (tableEntry name at value) | (name, (at, value)) <- inOrder]
      names = [(T.toUpper name, posLine at) | (name, (at, _)) <- inOrder, isTicker name]
      duplicates =
        [ ConfigError (Just line) ("[" <> name <> "] is configured twice; tickers do not depend on upper or lower case")
        | (i, (name, line)) <- zip [0 :: Int ..] names
        , name `elem` map fst (take i names)
        ]
  case concat errors <> duplicates of
    [] | null entries -> Left [ConfigError Nothing "no coin is configured; add a table such as [BTC] with an address"]
       | otherwise -> Right entries
    es -> Left (sortOn errorLine es)
  where
    syntaxError line = ConfigError (Just line) "not valid TOML here (a syntax error, or a table or key that is defined twice)"

-- | ASCII letters and digits with a few signs that real tickers use, short
-- enough that an address pasted in the wrong place is not one.
isTicker :: Text -> Bool
isTicker t =
  T.length t >= 1 && T.length t <= 16 && T.all allowed t && T.any (\c -> isAsciiUpper c || isAsciiLower c || isDigit' c) t
  where
    allowed c = isAsciiUpper c || isAsciiLower c || isDigit' c || c `elem` (".-_$+" :: String)

tableEntry :: Text -> Position -> Value' Position -> Check Entry
tableEntry name at value
  | not (isTicker name) = failing (Just at) "expected a table named by a ticker, such as [BTC]"
  | otherwise = case value of
      Table' _ (MkTable fields) -> Entry ticker <$> tableSource ticker at fields
      _ -> failing (Just at) ("expected a table [" <> ticker <> "], not a single value")
  where
    ticker = T.toUpper name

failing :: Maybe Position -> Text -> Check a
failing at t = Check (Left [ConfigError (posLine <$> at) t])

type Fields = Map.Map Text (Position, Value' Position)

tableSource :: Text -> Position -> Fields -> Check Source
tableSource ticker at fields = case (has "address", has "manual_amount") of
  (True, True) -> failing (Just at) (table <> " has both address and manual_amount; keep one of them") <* onlyKeys allKeys
  (False, False)
    | known -> failing (Just at) (table <> " needs an address or a manual_amount") <* onlyKeys allKeys
    | otherwise -> failing (Just at) (table <> " needs a manual_amount") <* onlyKeys allKeys
  (False, True) ->
    onlyKeys ["manual_amount", "manual_rewards", "price_id"] *> manual
  (True, False) -> case ticker of
    "BTC" -> onlyKeys ["address"] *> (Bitcoin <$> address parseBtc)
    "ETH" -> onlyKeys ["address", "staked_principal"] *> (Ethereum <$> address parseEth <*> principal 18)
    "SOL" -> onlyKeys ["address", "staking_address", "staked_principal"] *> (Solana <$> address parseSol <*> stakeAccounts <*> principal 9)
    "ADA" -> onlyKeys ["address"] *> (Cardano <$> address parseAda)
    "DOT" -> onlyKeys ["address"] *> (Polkadot <$> address parseDot)
    "ATOM" -> onlyKeys ["address"] *> (Cosmos <$> address parseAtom)
    "ALGO" -> onlyKeys ["address", "staked_principal"] *> (Algorand <$> address parseAlgo <*> principal 6)
    _ ->
      failing (fst <$> Map.lookup "address" fields) (table <> " cannot be read from an address; use manual_amount")
        <* onlyKeys allKeys
  where
    table = "[" <> ticker <> "]"
    known = Map.member ticker supported
    has key = Map.member key fields
    allKeys = ["address", "staking_address", "staked_principal", "manual_amount", "manual_rewards", "price_id"]

    -- every key must be one that has an effect in this table
    onlyKeys used =
      () <$ traverse unexpected [(key, pos) | (key, (pos, _)) <- Map.toList fields, key `notElem` used]
    unexpected (key, pos)
      | key `elem` allKeys = failing (Just pos) (table <> " " <> key <> " has no effect in this table; remove it") :: Check ()
      | otherwise = failing (Just pos) (table <> " has an unknown key; the keys are " <> T.intercalate ", " allKeys)

    wrong key pos expected = failing (Just pos) (table <> " " <> key <> ": expected " <> expected)

    required :: Text -> (Position -> Value' Position -> Check a) -> Check a
    required key parse = maybe (failing (Just at) (table <> " needs " <> key)) (uncurry parse) (Map.lookup key fields)

    optional :: Text -> (Position -> Value' Position -> Check a) -> Check (Maybe a)
    optional key parse = traverse (uncurry parse) (Map.lookup key fields)

    text key parse pos v = case v of
      Text' _ t -> either (wrong key pos) pure (parse t)
      _ -> wrong key pos "a quoted string"

    address parse = required "address" (text "address" parse)

    quantity key pos v = case v of
      Text' _ t -> maybe (wrong key pos plain) pure (parseDecimal t)
      Integer' _ n | n >= 0 -> pure (fromInteger n)
      Integer' _ _ -> wrong key pos plain
      Double' _ _ -> wrong key pos "the number in quotes, such as \"1.25\", so that it is read exactly"
      _ -> wrong key pos plain
    plain = "a non-negative decimal in quotes, such as \"1.25\""

    -- whole base units, so that the difference with a chain figure is exact
    principal :: Int -> Check (Maybe Integer)
    principal decimals = optional key $ \pos v -> andThen (quantity key pos v) $ \q ->
      let units = q * fromInteger (10 ^ decimals)
      in if q == 0
           then wrong key pos "an amount above zero; without a staked position, remove the key"
           else
             if denominator units /= 1
               then wrong key pos ("at most " <> T.pack (show decimals) <> " decimals")
               else pure (numerator units)
      where key = "staked_principal"

    stakeAccounts = maybe Discovered Named <$> optional "staking_address" accounts
    accounts pos v = case v of
      List' _ [] -> wrong "staking_address" pos "at least one stake account; remove the key to find them automatically"
      List' _ items -> andThen (traverse account [(annotation item, item) | item <- items]) (distinct pos)
      _ -> pure <$> account (pos, v)
    account (pos, v) = text "staking_address" parseSol pos v
    distinct pos found
      | length (nub found) /= length found = wrong "staking_address" pos "each stake account only once"
      | otherwise = pure found

    manual = andThen ((,,) <$> required "manual_amount" (quantity "manual_amount") <*> optional "manual_rewards" (quantity "manual_rewards") <*> optional "price_id" (text "price_id" priceId)) $ \(held, rewards, i) ->
      case (rewards, Map.lookup "manual_rewards" fields) of
        (Just r, Just (pos, _)) | r > held -> wrong "manual_rewards" pos "no more than manual_amount, which already includes the rewards"
        _ -> pure (Manual held rewards i)
    priceId t = maybe (Left "a CoinPaprika identifier such as \"avax-avalanche\"") Right (parsePriceId t)

andThen :: Check a -> (a -> Check b) -> Check b
andThen (Check r) f = either (Check . Left) f r

annotation :: Value' a -> a
annotation v = case v of
  Integer' a _ -> a
  Double' a _ -> a
  List' a _ -> a
  Table' a _ -> a
  Bool' a _ -> a
  Text' a _ -> a
  TimeOfDay' a _ -> a
  ZonedTime' a _ -> a
  LocalTime' a _ -> a
  Day' a _ -> a
