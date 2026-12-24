-- | Prices from CoinPaprika and exchange rates from Frankfurter.
module Shisan.Market
  ( Quote (..)
  , readQuote
  , readQuoteBySymbol
  , Rate (..)
  , RateAnswer (..)
  , readRate
  ) where

import Control.Monad (unless)
import Control.Monad.Trans.Except (except, runExceptT, throwE, withExceptT)
import Data.Aeson (Value, withArray, withBool, withObject, withScientific, withText, (.:))
import Data.Aeson.Types (Parser, explicitParseField)
import Data.Foldable (toList)
import Data.List (sortOn)
import Data.Text (Text)
import qualified Data.Text as T
import Data.Time (Day, UTCTime, defaultTimeLocale, parseTimeM)

import Shisan.Cli (Currency, currencyCode)
import Shisan.Config (PriceId, parsePriceId, priceIdText)
import Shisan.Decimal (fromNumber)
import Shisan.Fetch
import Shisan.Report (Problem (..))

-- | What a symbol search established. A full page may hide further matches,
-- so it settles nothing.
data Matches = Listed ![PriceId] | TooMany

-- | The most coins the search returns at once.
searchLimit :: Int
searchLimit = 250

-- | The price of one coin in US dollars at the provider's own time.
data Quote = Quote
  { quoteId :: !PriceId
  , quoteUsd :: !Rational
  , quoteTime :: !UTCTime
  }
  deriving stock (Eq, Show)

-- | The quote for an identifier.
readQuote :: Monad m => Fetch m -> PriceId -> m (Either Problem Quote)
readQuote fetch wanted = runExceptT $ do
  response <- failed (ask fetch (get CoinPaprika ["v1", "tickers", priceIdText wanted] []))
  case status response of
    404 -> throwE (NoPrice ("CoinPaprika has no active coin with the identifier " <> priceIdText wanted <> "; check price_id"))
    _ -> failed (except (succeeded response >>= json ticker))
  where
    failed = withExceptT (Failed CoinPaprika)
    ticker = withObject "ticker" $ \o -> do
      answered <- o .: "id"
      unless (answered == priceIdText wanted) (fail "another coin")
      time <- explicitParseField timestamp o "last_updated"
      quotes <- o .: "quotes"
      dollars <- quotes .: "USD"
      price <- explicitParseField positive dollars "price"
      pure (Quote wanted price time)

timestamp :: Value -> Parser UTCTime
timestamp = withText "time" (parseTimeM False defaultTimeLocale "%Y-%m-%dT%H:%M:%SZ" . T.unpack)

positive :: Value -> Parser Rational
positive = withScientific "number" $ \s -> case fromNumber s of
  Just r | r > 0 -> pure r
  _ -> fail "not a positive number"

-- | The quote for a ticker without a configured identifier. The search also
-- returns coins whose symbol merely starts with the ticker and coins that are
-- no longer traded, so only active coins with exactly this symbol count. One
-- match is used; several are never chosen between.
readQuoteBySymbol :: Monad m => Fetch m -> Text -> m (Either Problem Quote)
readQuoteBySymbol fetch symbol = do
  found <- runExceptT (askJson fetch search matches)
  case found of
    Left failure -> pure (Left (Failed CoinPaprika failure))
    Right (Listed ids) -> pick ids
    Right TooMany -> pure (Left (NoPrice ("too many coins match the symbol " <> symbol <> "; set price_id")))
  where
    pick ids = case ids of
      [] -> pure (Left (NoPrice ("CoinPaprika has no active coin with the symbol " <> symbol <> "; set price_id if it is listed under another symbol")))
      [i] -> readQuote fetch i
      several -> pure (Left (NoPrice (T.pack (show (length several)) <> " coins share the symbol " <> symbol <> "; set price_id to the right one, for example " <> candidates several)))
    search = get CoinPaprika ["v1", "search", ""] [("q", symbol), ("c", "currencies"), ("modifier", "symbol_search"), ("limit", T.pack (show searchLimit))]
    candidates = T.intercalate " or " . map priceIdText . take 3
    matches = withObject "search" $ \o -> do
      coins <- explicitParseField (withArray "coins" (traverse coin . toList)) o "currencies"
      let exact = [(r, i) | (s, active, r, i) <- coins, active, T.toUpper s == symbol]
      if length coins >= searchLimit
        then pure TooMany
        else Listed <$> traverse (maybe (fail "unusable identifier") pure . parsePriceId . snd) (sortOn byRank exact)
    coin = withObject "coin" $ \o ->
      (,,,) <$> o .: "symbol" <*> explicitParseField (withBool "active" pure) o "is_active" <*> explicitParseField rank o "rank" <*> o .: "id"
    rank = withScientific "rank" (maybe (fail "not a rank") pure . fromNumber)
    -- rank 0 means unranked, so it goes last
    byRank (r, i) = (r == 0, r, i)

-- | An ECB reference rate: one US dollar in the wanted currency.
data Rate = Rate
  { rateValue :: !Rational
  , rateDay :: !Day
  }
  deriving stock (Eq, Show)

data RateAnswer
  = Offered !Rate
  | -- | The source answered and does not list the currency; these it lists.
    NotOffered ![Text]
  | RateFailed !Failure
  deriving stock (Eq, Show)

-- | Ask for all rates and pick one. The complete list tells a currency that
-- the source does not offer from a gap in its data, and no request says which
-- currency is wanted.
readRate :: Monad m => Fetch m -> Currency -> m RateAnswer
readRate fetch currency = either RateFailed choose <$> runExceptT rates
  where
    rates = do
      found <- askJson fetch (get Frankfurter ["v2", "providers", "ecb", "rates"] [("base", "USD")]) (withArray "rates" (traverse rate . toList))
      if null found then malformed else pure found
    choose found = case lookup (currencyCode currency) found of
      Just r -> Offered r
      Nothing -> NotOffered (map fst found)
    rate = withObject "rate" $ \o -> do
      base <- o .: "base"
      unless (base == ("USD" :: Text)) (fail "another base")
      quote <- o .: "quote"
      unless (T.length quote == 3 && T.all (`elem` ['A' .. 'Z']) quote) (fail "not a currency code")
      value <- explicitParseField positive o "rate"
      day <- explicitParseField (withText "date" (parseTimeM False defaultTimeLocale "%Y-%m-%d" . T.unpack)) o "date"
      pure (quote, Rate value day)
