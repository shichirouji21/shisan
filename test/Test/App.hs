-- | The whole program on the constructed network.
module Test.App (tests) where

import Control.Monad (forM_)
import Data.Aeson (Value (..))
import qualified Data.Aeson.KeyMap as KM
import Data.IORef
import Data.List (nub)
import Data.Text (Text)
import qualified Data.Text as T
import Data.Time (addUTCTime)
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertBool, testCase, (@?=))

import Shisan.App
import Shisan.Cli (helpText)
import Shisan.Fetch
import Test.Failures (wholeConfiguration)
import Test.Support

tests :: TestTree
tests =
  testGroup
    "the program"
    [ testGroup
        "the four views"
        [ testCase name $ do
            o <- runWith ordinary wholeConfiguration args
            (code o, err o) @?= (0, "")
            golden name (out o)
        | (name, args) <- [("portfolio", []), ("rewards", ["--rewards"]), ("portfolio-dkk", ["--currency", "DKK"]), ("rewards-jpy", ["--rewards", "--currency", "JPY"])]
        ]
    , testCase "US dollars need no exchange rate" $ do
        o <- runWith ordinary wholeConfiguration []
        [() | r <- asked o, provider r == Frankfurter] @?= []
    , testCase "the exchange rate is asked for before any address is sent" $ do
        o <- runWith ordinary wholeConfiguration ["--currency", "DKK"]
        map provider (take 1 (asked o)) @?= [Frankfurter]
    , testCase "a currency that is not offered ends the run before anything else is asked" $ do
        o <- runWith ordinary wholeConfiguration ["--currency", "RUB"]
        (code o, out o, map provider (asked o)) @?= (1, "", [Frankfurter])
        assertContains "choose USD, DKK, JPY" (err o)
    , testCase "a failed exchange rate leaves the quantities" $ do
        o <- runWith (instead ordinary [((== Frankfurter) . provider, Left Unreachable)]) wholeConfiguration ["--currency", "DKK"]
        code o @?= 3
        golden "no-rate" (out o)
    , testCase "the rewards view reads only coins that can earn" $ do
        o <- runWith ordinary wholeConfiguration ["--rewards"]
        [() | r <- asked o, provider r == Mempool || path r == ["v1", "tickers", "btc-bitcoin"]] @?= []
    , testCase "nothing that can earn" $ do
        o <- runWith ordinary "[AVAX]\nmanual_amount = 1\n" ["--rewards"]
        (code o, out o, length (asked o)) @?= (0, "No configured coin has a staking reward to report.\n", 0)
    , testCase "a ticker priced by symbol names the identifier and how to pin it" $ do
        o <- runWith ordinary "[avax]\nmanual_amount = 1\n" []
        code o @?= 0
        assertContains "AVAX: priced as avax-avalanche, the only active coin with this symbol; set price_id = \"avax-avalanche\"" (out o)
    , testCase "a colliding ticker is not priced" $ do
        o <- runWith ordinary "[TWIN]\nmanual_amount = 1\n" []
        code o @?= 3
        assertContains "3 coins share the symbol TWIN" (out o)
    , testCase "a configured identifier is used as it is" $ do
        o <- runWith ordinary "[TWIN]\nmanual_amount = 2\nprice_id = \"avax-avalanche\"\n" []
        (code o, map path (asked o)) @?= (0, [["v1", "tickers", "avax-avalanche"]])
        assertContains "40.00" (out o)
    , testCase "a quote is stale after an hour, on the row and in the total" $ do
        let runAt seconds = do
              (world, output) <- fakeWorld "[AVAX]\nmanual_amount = 1\nprice_id = \"avax-avalanche\"\n" (pure . ordinary)
              c <- run world {clock = pure (addUTCTime seconds fixtureTime)} []
              (,) c . fst <$> output
        -- the quote is five minutes older than the fixture time
        (c1, fresh) <- runAt 3300
        (c2, stale) <- runAt 3301
        (c1, c2) @?= (0, 0)
        assertLacks "~" fresh
        T.count "20.00~" stale @?= 3
        assertContains "~ uses a price quote that is more than an hour old" stale
    , testCase "help and version read nothing" $ do
        help <- runWith ordinary "not a configuration" ["--help"]
        (code help, out help) @?= (0, helpText)
        version <- runWith ordinary "not a configuration" ["--version"]
        (code version, out version) @?= (0, "shisan 1.0.0\n")
    , testCase "a usage error" $ do
        o <- runWith ordinary wholeConfiguration ["--bogus"]
        (code o, out o, err o) @?= (1, "", "shisan: unknown option at position 1\nTry 'shisan --help'.\n")
    , testCase "a configuration error fetches nothing" $ do
        o <- runWith ordinary "[BTC]\naddress = \"nonsense\"\n[ETH]\n" []
        (code o, out o, length (asked o)) @?= (2, "", 0)
        err o @?= "shisan: ~/.config/shisan/config.toml:2: [BTC] address: expected a Bitcoin mainnet address (1..., 3... or bc1...)\nshisan: ~/.config/shisan/config.toml:3: [ETH] needs an address or a manual_amount\n"
    , testCase "where the configuration is looked for" $ do
        configPath (Just "/x") (Just "/h") @?= Just "/x/shisan/config.toml"
        configPath (Just "relative") (Just "/h") @?= Just "/h/.config/shisan/config.toml"
        configPath (Just "") (Just "/h") @?= Just "/h/.config/shisan/config.toml"
        configPath Nothing Nothing @?= Nothing
    , testCase "an unexpected exception ends with a fixed message" $ do
        (world, output) <- fakeWorld wholeConfiguration (pure . ordinary)
        c <- run world {screen = ioError (userError "PROVIDER-TEXT")} []
        (o, e) <- output
        (c, o) @?= (4, "")
        assertNoLeak e
        assertContains "internal error" e
    , testCase "every request is on the list of read-only requests" $ do
        seen <- newIORef []
        forM_ [[], ["--rewards"], ["--currency", "DKK"]] $ \args -> do
          o <- runWith ordinary wholeConfiguration args
          modifyIORef seen (asked o <>)
        requests <- nub <$> readIORef seen
        forM_ requests $ \r -> assertBool (T.unpack (describe r)) (readOnly r)
    ]

-- | The reviewed list: provider, whether it has a body, path, and for
-- JSON-RPC the method. @*@ stands for one address or identifier.
readOnly :: Request -> Bool
readOnly r = any matches allowed
  where
    matches (p, segments, method) =
      provider r == p && method == rpcMethod r && length segments == length (path r) && and (zipWith (\s x -> s == "*" || s == x) segments (path r))
    allowed =
      [ (Mempool, ["api", "address", "*"], Nothing)
      , (CosmosHub, ["cosmos", "bank", "v1beta1", "balances", "*", "by_denom"], Nothing)
      , (CosmosHub, ["cosmos", "staking", "v1beta1", "delegations", "*"], Nothing)
      , (CosmosHub, ["cosmos", "staking", "v1beta1", "delegators", "*", "unbonding_delegations"], Nothing)
      , (CosmosHub, ["cosmos", "distribution", "v1beta1", "delegators", "*", "rewards"], Nothing)
      , (CoinPaprika, ["v1", "tickers", "*"], Nothing)
      , (CoinPaprika, ["v1", "search", ""], Nothing)
      , (Frankfurter, ["v2", "providers", "ecb", "rates"], Nothing)
      ]

rpcMethod :: Request -> Maybe Text
rpcMethod r = case payload r of
  Nothing -> Nothing
  Just (Object o) | Just (String m) <- KM.lookup "method" o -> Just m
  Just _ -> Just "a body that is not JSON-RPC"

describe :: Request -> Text
describe r = T.intercalate " " [providerName (provider r), T.intercalate "/" (path r), maybe "GET" id (rpcMethod r)]
