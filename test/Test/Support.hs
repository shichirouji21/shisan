-- | A network made of constructed answers, and a world around it.
module Test.Support
  ( -- * A constructed network
    Network
  , answer
  , ok
  , instead
  , recorded
  , ordinary
  , at
    -- * Running the program
  , fixtureTime
  , fakeWorld
  , Outcome (..)
  , runWith
    -- * Assertions
  , assertNoLeak
  , assertContains
  , assertLacks
  , right
  , golden
  ) where

import Control.Monad.Trans.State.Strict (State, modify, runState)
import Data.Aeson (ToJSON, encode, object, (.=))
import Data.ByteString (ByteString)
import qualified Data.ByteString.Lazy as BL
import Data.Foldable (for_)
import Data.IORef
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.IO.Utf8 as Utf8
import Data.Time (UTCTime (..), fromGregorian, secondsToDiffTime)
import System.Environment (lookupEnv)
import Test.Tasty.HUnit (Assertion, assertBool, assertFailure)

import Shisan.App (World (..), run)
import Shisan.Fetch
import Shisan.Render (Style (..))
import qualified Test.Synthetic as Synthetic

type Network = Request -> Either Failure Response

answer :: Int -> ByteString -> Either Failure Response
answer code content = Right (Response code [("x-cosmos-block-height", "34000001")] content)

ok :: ToJSON a => a -> Either Failure Response
ok = answer 200 . BL.toStrict . encode

-- | The network with some requests answered differently.
instead :: Network -> [(Request -> Bool, Either Failure Response)] -> Network
instead network changes request = case [r | (matches, r) <- changes, matches request] of
  r : _ -> r
  [] -> network request

-- | Requests whose path ends like this.
at :: Provider -> [Text] -> Request -> Bool
at p end request = provider request == p && reverse end == take (length end) (reverse (path request))

-- | Run an adapter on a network; also return its requests in order.
recorded :: Network -> (Fetch (State [Request]) -> State [Request] a) -> (a, [Request])
recorded network action = reverse <$> runState (action fetch) []
  where
    fetch request = network request <$ modify (request :)

-- | Answers for the synthetic addresses in an ordinary state. In every
-- fixture the fields an adapter must not use are nonzero and differ from the
-- ones it must use.
ordinary :: Network
ordinary request = case (provider request, path request) of
  (Mempool, ["api", "address", a]) ->
    ok $ object ["address" .= a, "chain_stats" .= stats 150_000_000 25_000_000, "mempool_stats" .= stats 0 0]
  (CosmosHub, ["cosmos", "bank", "v1beta1", "balances", _, "by_denom"]) ->
    ok $ object ["balance" .= coin "uatom" "1500000"]
  (CosmosHub, ["cosmos", "staking", "v1beta1", "delegations", a]) ->
    ok $
      object
        [ "delegation_responses"
            .= [ delegation a Synthetic.atomValidator "10000000.000000000000000000" "9990000"
               , delegation a Synthetic.atomValidator1 "2000000.000000000000000000" "2000000"
               ]
        , "pagination" .= lastPage
        ]
  (CosmosHub, ["cosmos", "staking", "v1beta1", "delegators", a, "unbonding_delegations"]) ->
    ok $
      object
        [ "unbonding_responses"
            .= [ object
                   [ "delegator_address" .= a
                   , "validator_address" .= Synthetic.atomValidator
                   , "entries" .= [unbonding "3000000" "2999000", unbonding "400000" "400000"]
                   ]
               ]
        , "pagination" .= lastPage
        ]
  (CosmosHub, ["cosmos", "distribution", "v1beta1", "delegators", _, "rewards"]) ->
    ok $
      object
        [ "rewards"
            .= [ reward Synthetic.atomValidator [coin "uatom" "70000.900000000000000000"]
               , reward Synthetic.atomValidator1 [coin "ibc/0123" "55.000000000000000000", coin "uatom" "8000.900000000000000000"]
               ]
        , "total" .= [coin "ibc/0123" "55.000000000000000000", coin "uatom" "78001.800000000000000000"]
        ]
  (CoinPaprika, ["v1", "tickers", i]) | Just p <- lookup i prices -> ok (ticker i p "2026-12-24T07:00:00Z")
  (CoinPaprika, ["v1", "tickers", _]) -> answer 404 "{\"error\":\"id not found\"}"
  (CoinPaprika, ["v1", "search", ""]) ->
    ok $
      object
        [ "currencies"
            .= [ found "avax-avalanche" "AVAX" True 30
               , found "avaxai-avax-ai" "AVAXAI" True 900
               , found "avax-old" "AVAX" False 0
               , found "twin-second" "TWIN" True 700
               , found "twin-first" "TWIN" True 40
               , found "twin-unranked" "TWIN" True 0
               ]
        ]
  (Frankfurter, ["v2", "providers", "ecb", "rates"]) ->
    ok [rate "DKK" 7, rate "JPY" 150, rate "USD" 1]
  _ -> answer 404 "PROVIDER-TEXT no such path"
  where
    stats funded spent =
      object ["funded_txo_count" .= n 3, "funded_txo_sum" .= n funded, "spent_txo_count" .= n 1, "spent_txo_sum" .= n spent, "tx_count" .= n 4]
    n = id :: Integer -> Integer
    coin d a = object ["denom" .= (d :: Text), "amount" .= (a :: Text)]
    delegation a v shares balance =
      object
        [ "delegation" .= object ["delegator_address" .= a, "validator_address" .= v, "shares" .= (shares :: Text)]
        , "balance" .= coin "uatom" balance
        ]
    unbonding initial balance =
      object ["creation_height" .= ("1" :: Text), "completion_time" .= ("2027-01-05T00:00:00Z" :: Text), "initial_balance" .= (initial :: Text), "balance" .= (balance :: Text)]
    reward v coins = object ["validator_address" .= v, "reward" .= coins]
    lastPage = object ["next_key" .= (Nothing :: Maybe Text), "total" .= ("2" :: Text)]
    found i s active r = object ["id" .= (i :: Text), "name" .= ("PROVIDER-TEXT" :: Text), "symbol" .= (s :: Text), "is_active" .= active, "rank" .= n r]
    rate q v = object ["date" .= ("2026-12-23" :: Text), "base" .= ("USD" :: Text), "quote" .= (q :: Text), "rate" .= n v]
    ticker i p time =
      object
        [ "id" .= i
        , "name" .= ("PROVIDER-TEXT" :: Text)
        , "last_updated" .= (time :: Text)
        , "quotes" .= object ["USD" .= object ["price" .= n p, "volume_24h" .= n 999]]
        ]
    prices = [("btc-bitcoin", 50000), ("atom-cosmos", 4), ("avax-avalanche", 20), ("eth-ethereum", 3000), ("sol-solana", 200), ("ada-cardano", 2), ("dot-polkadot", 5), ("algo-algorand", 3)]

-- | Shortly after the quotes of 'ordinary'.
fixtureTime :: UTCTime
fixtureTime = UTCTime (fromGregorian 2026 12 24) (secondsToDiffTime (7 * 3600 + 300))

-- | A world with this configuration file and network, writing to references.
fakeWorld :: ByteString -> Fetch IO -> IO (World, IO (Text, Text))
fakeWorld config fetch = do
  out <- newIORef ""
  err <- newIORef ""
  let world =
        World
          { environment = \name -> pure (lookup name [("HOME", "/home/someone")])
          , readConfiguration = \_ -> pure (Right config)
          , connect = pure fetch
          , clock = pure fixtureTime
          , screen = pure (Style False Nothing)
          , writeOut = \t -> modifyIORef' out (<> t)
          , writeError = \t -> modifyIORef' err (<> t)
          , runMicros = 20_000_000
          }
  pure (world, (,) <$> readIORef out <*> readIORef err)

data Outcome = Outcome
  { code :: Int
  , out :: Text
  , err :: Text
  , asked :: [Request]
    -- ^ every request, in the order in which they were made
  }

-- | Run the whole program on a constructed network. No address and no text
-- of a provider may ever come out, whatever the case is about.
runWith :: Network -> ByteString -> [Text] -> IO Outcome
runWith network config args = do
  requests <- newIORef []
  (world, output) <- fakeWorld config $ \request -> do
    atomicModifyIORef' requests (\rs -> (request : rs, ()))
    pure (network request)
  c <- run world args
  (o, e) <- output
  rs <- readIORef requests
  assertNoLeak (o <> e)
  pure (Outcome c o e (reverse rs))

-- | Neither a synthetic address nor provider text.
assertNoLeak :: Text -> Assertion
assertNoLeak text =
  for_ ("PROVIDER-TEXT" : Synthetic.everyAddress) $ \secret ->
    assertBool ("leaked " <> T.unpack secret <> " in:\n" <> T.unpack text) (not (T.toLower secret `T.isInfixOf` T.toLower text))

assertContains, assertLacks :: Text -> Text -> Assertion
assertContains part text = assertBool ("expected " <> show part <> " in:\n" <> T.unpack text) (part `T.isInfixOf` text)
assertLacks part text = assertBool ("unexpected " <> show part <> " in:\n" <> T.unpack text) (not (part `T.isInfixOf` text))

right :: Show e => Either e a -> IO a
right = either (assertFailure . show) pure

-- | Compare with a file under @test/golden@. A missing file fails; the files
-- are rewritten only when @SHISAN_GOLDEN=write@ is set.
golden :: String -> Text -> Assertion
golden name actual = do
  mode <- lookupEnv "SHISAN_GOLDEN"
  let file = "test/golden/" <> name <> ".txt"
  if mode == Just "write"
    then Utf8.writeFile file actual
    else do
      expected <- Utf8.readFile file
      assertBool ("differs from " <> file <> "; got:\n" <> T.unpack actual) (expected == actual)
