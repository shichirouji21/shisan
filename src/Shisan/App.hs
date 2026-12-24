-- | The program: observe (configuration, network, clock), decide (pure
-- functions of the other modules), and write once at the end.
module Shisan.App
  ( World (..)
  , realWorld
  , run
  , configPath
  , readPosition
  , assemble
  ) where

import Control.Exception (AsyncException (UserInterrupt), IOException, SomeException, fromException, throwIO, try)
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import Data.List (isPrefixOf)
import Data.List.NonEmpty (NonEmpty (..))
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Data.Time (NominalDiffTime, UTCTime, diffUTCTime, getCurrentTime)
import Data.Word (Word64)
import Foreign.C.Types (CInt (..))
import GHC.Clock (getMonotonicTimeNSec)
import System.Environment (lookupEnv)
import System.IO (Handle, IOMode (ReadMode), stderr, stdout, withBinaryFile)
import System.IO.Error (isDoesNotExistError)
import qualified Data.Set as Set

import Shisan.Chain.Algorand
import Shisan.Chain.Bitcoin
import Shisan.Chain.Cardano
import Shisan.Chain.Cosmos
import Shisan.Chain.Ethereum
import Shisan.Chain.Polkadot
import Shisan.Chain.Solana
import Shisan.Cli
import Shisan.Config
import Shisan.Decimal (fromBaseUnits)
import Shisan.Fetch
import Shisan.Gather
import Shisan.Http
import Shisan.Market
import Shisan.Render
import Shisan.Report
import Shisan.Version (versionText)

-- | Everything the program touches outside itself.
data World = World
  { environment :: String -> IO (Maybe String)
  , readConfiguration :: FilePath -> IO (Either Text ByteString)
    -- ^ the content, or why it cannot be read
  , connect :: IO (Fetch IO)
  , clock :: IO UTCTime
  , screen :: IO Style
  , writeOut :: Text -> IO ()
  , writeError :: Text -> IO ()
  , runMicros :: Int
    -- ^ the time limit for everything that is fetched
  , rateMicros :: Int
    -- ^ the part of it that the exchange rate may use. The rate comes before
    -- everything else, so a source that hangs must not use up the time of the
    -- others.
  }

realWorld :: World
realWorld =
  World
    { environment = lookupEnv
    , readConfiguration = readBounded
    , connect = do
        files <- certificateFiles <$> lookupEnv "SSL_CERT_FILE"
        loadCertificates files >>= newFetch defaultLimits endpoint
    , clock = getCurrentTime
    , screen = do
        columns <- terminalWidth
        noColour <- lookupEnv "NO_COLOR"
        terminal <- lookupEnv "TERM"
        pure
          Style
            { colour = columns > 0 && maybe True null noColour && terminal /= Just "dumb"
            , width = if columns > 0 then Just (fromIntegral columns) else Nothing
            }
    , writeOut = write stdout
    , writeError = write stderr
    , runMicros = 30_000_000
    , rateMicros = 6_000_000
    }
  where
    -- UTF-8 whatever the locale says
    write :: Handle -> Text -> IO ()
    write h = BS.hPut h . TE.encodeUtf8

foreign import ccall unsafe "shisan_terminal_width" terminalWidth :: IO CInt

-- | Read a file of at most one megabyte.
readBounded :: FilePath -> IO (Either Text ByteString)
readBounded file = do
  result <- try (withBinaryFile file ReadMode (`BS.hGet` (limit + 1)))
  pure $ case result of
    Right bytes
      | BS.length bytes > limit -> Left "it is larger than one megabyte"
      | otherwise -> Right bytes
    Left e
      | isDoesNotExistError e -> Left "there is no such file; create it, starting from config.example.toml in the shisan repository"
      | otherwise -> Left (const "it cannot be read" (e :: IOException))
  where
    limit = 1_048_576

-- | @$XDG_CONFIG_HOME/shisan/config.toml@ when that variable holds an
-- absolute path, otherwise the same under @~/.config@.
configPath :: Maybe String -> Maybe String -> Maybe FilePath
configPath xdg home = case (xdg, home) of
  (Just dir, _) | "/" `isPrefixOf` dir -> Just (dir <> "/shisan/config.toml")
  (_, Just dir) | not (null dir) -> Just (dir <> "/.config/shisan/config.toml")
  _ -> Nothing

-- | Run with the given arguments and return the exit status. Whatever goes
-- wrong unexpectedly ends in a fixed message: the text of an exception can
-- hold a request, and with it an address.
run :: World -> [Text] -> IO Int
run world args = do
  result <- try (perform world args)
  case result of
    Right code -> pure code
    Left e
      | Just UserInterrupt <- fromException e -> throwIO UserInterrupt
      | otherwise -> const 4 <$> writeError world (const "shisan: internal error; nothing was changed anywhere. Please report how it happened, without your addresses.\n" (e :: SomeException))

perform :: World -> [Text] -> IO Int
perform world args = case parseArguments args of
  Left problem -> 1 <$ writeError world ("shisan: " <> problem <> "\nTry 'shisan --help'.\n")
  Right Help -> 0 <$ writeOut world helpText
  Right Version -> 0 <$ writeOut world ("shisan " <> versionText <> "\n")
  Right (Show wantedView wantedCurrency) -> do
    home <- environment world "HOME"
    xdg <- environment world "XDG_CONFIG_HOME"
    case configPath xdg home of
      Nothing -> 2 <$ writeError world "shisan: cannot find the configuration: neither XDG_CONFIG_HOME nor HOME is set\n"
      Just file -> do
        let shown = T.pack (abbreviated home file)
        content <- readConfiguration world file
        case content of
          Left reason -> 2 <$ writeError world ("shisan: " <> shown <> ": " <> reason <> "\n")
          Right bytes -> case parseConfig bytes of
            Left problems -> 2 <$ writeError world (T.concat ["shisan: " <> shown <> maybe "" ((":" <>) . T.pack . show) line <> ": " <> t <> "\n" | ConfigError line t <- problems])
            Right entries -> report world wantedView wantedCurrency entries
  where
    abbreviated home file = case home of
      Just dir | not (null dir), (dir <> "/") `isPrefixOf` file -> "~" <> drop (length dir) file
      _ -> file

-- | Fetch, decide, print. With another currency than US dollars the exchange
-- rate comes first, before any address is sent anywhere.
report :: World -> View -> Currency -> [Entry] -> IO Int
report world wantedView wantedCurrency entries = do
  start <- getMonotonicTimeNSec
  fetch <- retrying <$> connect world
  let remaining = (\t -> runMicros world - elapsedMicros start t) <$> getMonotonicTimeNSec
      within limit lanes = remaining >>= \micros -> gather (min limit micros) lanes
  answer <-
    if wantedCurrency == usd
      then pure Nothing
      else Just . maybe (RateFailed TimedOut) id . firstOf <$> within (rateMicros world) [[readRate fetch wantedCurrency]]
  case answer of
    Just (NotOffered offered) ->
      1 <$ writeError world ("shisan: the ECB rates have no such currency; choose USD, " <> T.intercalate ", " (filter (/= currencyCode usd) offered) <> "\n")
    _ -> do
      let wanted = [e | e <- entries, wantedView == Portfolio || earnsRewards e]
          rateFailure = case answer of Just (RateFailed f) -> Just f; _ -> Nothing
          positions = [[Left <$> readPosition fetch e] | e <- wanted]
          -- one after another, to stay within the source's request rate
          quotes = [Right <$> quoteFor fetch e | e <- wanted, rateFailure == Nothing]
      results <- within (runMicros world) (positions <> [quotes])
      time <- clock world
      style <- screen world
      let (positionLanes, quoteLanes) = splitAt (length wanted) results
          foundPositions = [either Just (const Nothing) =<< firstOf [lane] | lane <- positionLanes]
          foundQuotes = map (>>= either (const Nothing) Just) (concat quoteLanes) <> repeat Nothing
          rateUsed = case answer of Just (Offered r) -> Just r; _ -> Nothing
          tableRows = zipWith3 (assemble time (maybe (Right rateUsed) Left rateFailure)) wanted foundPositions foundQuotes
          outcome = Report wantedView wantedCurrency tableRows rateUsed
      writeOut world (render style outcome)
      pure (exitStatus (total wantedView tableRows))
  where
    firstOf lanes = case lanes of
      (first : _) : _ -> first
      _ -> Nothing

elapsedMicros :: Word64 -> Word64 -> Int
elapsedMicros from to = fromIntegral ((to - from) `div` 1000)

quoteFor :: Monad m => Fetch m -> Entry -> m (Either Problem Quote)
quoteFor fetch entry = case priceSource entry of
  PricedAs i -> readQuote fetch i
  PricedBySymbol -> readQuoteBySymbol fetch (entryTicker entry)

-- | Read one coin, in whole coins.
readPosition :: Monad m => Fetch m -> Entry -> m (Position Rational)
readPosition fetch entry = case entrySource entry of
  Bitcoin address -> fmap (fromBaseUnits 8) <$> readBitcoin fetch address
  Cosmos address -> fmap (fromBaseUnits 6) <$> readCosmos fetch address
  Ethereum address principal -> fmap (fromBaseUnits 18) <$> readEthereum fetch address principal
  Solana address accounts principal -> fmap (fromBaseUnits 9) <$> readSolana fetch address accounts principal
  Cardano address -> fmap (fromBaseUnits 6) <$> readCardano fetch address
  Polkadot address -> fmap (fromBaseUnits 10) <$> readPolkadot fetch address
  Algorand address principal -> fmap (fromBaseUnits 6) <$> readAlgorand fetch address principal
  Manual held rewards _ -> pure (Position (counted held :| []) (maybe NotApplicable rewarded rewards) [])

-- | The provider that is named when a coin was not read in time.
readsFrom :: Source -> Provider
readsFrom source = case source of
  Bitcoin _ -> Mempool
  Ethereum _ _ -> EthereumRpc
  Solana {} -> SolanaRpc
  Cardano _ -> Koios
  Polkadot _ -> PolkadotRpc
  Cosmos _ -> CosmosHub
  Algorand _ _ -> Nodely
  Manual {} -> CoinPaprika

-- | One row, from what was read before the time was up.
assemble :: UTCTime -> Either Failure (Maybe Rate) -> Entry -> Maybe (Position Rational) -> Maybe (Either Problem Quote) -> Row
assemble time rateUsed entry position quote =
  Row
    { ticker = entryTicker entry
    , held = holding (parts found)
    , earned = if earnsRewards entry then reward found else NotApplicable
    , price = do
        exchange <- either (Left . NoRate) (Right . maybe 1 rateValue) rateUsed
        priced exchange <$> maybe (Left (Failed CoinPaprika OutOfTime)) id quote
    , remarks = notes found <> [pinned q | PricedBySymbol <- [priceSource entry], Just (Right q) <- [quote]]
    }
  where
    found = maybe (unread (Failed (readsFrom (entrySource entry)) OutOfTime)) id position
    priced exchange q =
      Price
        { priceMarks = Set.fromList [StaleQuote | diffUTCTime time (quoteTime q) > staleAfter]
        , unitPrice = quoteUsd q * exchange
        , quotedAt = quoteTime q
        }
    pinned q =
      let i = priceIdText (quoteId q)
      in Note $ "priced as " <> i <> ", the only active coin with this symbol; set price_id = \"" <> i <> "\" to keep it so"

-- | Older quotes are marked in the table. The source updates every few
-- minutes.
staleAfter :: NominalDiffTime
staleAfter = 3600
