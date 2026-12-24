module Test.Config (tests) where

import qualified Data.ByteString as BS
import Data.ByteString (ByteString)
import Data.Ratio ((%))
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (Assertion, assertBool, assertFailure, testCase, (@?=))

import Shisan.Address
import Shisan.Config
import Test.Support
import Test.Synthetic

tests :: TestTree
tests =
  testGroup
    "configuration"
    [ testGroup "accepted" accepted
    , testGroup "refused, naming the line, the table and the key" refused
    , testCase "every problem is reported, in the order of the file" $ do
        es <- errorsOf ["[BTC]", "address = \"x\"", "[ETH]", "address = \"y\"", "staked_principal = 1.5", "[AVAX]", "price_id = \"avax-avalanche\""]
        map errorLine es @?= [Just 2, Just 4, Just 5, Just 6]
    , testCase "a file that is not UTF-8" $
        parseConfig (BS.pack [0x5b, 0xff, 0x5d]) @?= Left [ConfigError Nothing "the file is not valid UTF-8"]
    , testCase "the example configuration is valid and shows every kind of table" $ do
        example <- BS.readFile "config.example.toml"
        entries <- right (parseConfig example)
        map entryTicker entries @?= ["BTC", "ETH", "SOL", "ADA", "DOT", "ATOM", "ALGO", "AVAX"]
    ]

accepted :: [TestTree]
accepted =
  [ testCase "all seven coins, in the order of the file" $ do
      entries <-
        entriesOf
          [ "[ALGO]", "address = " <> quoted algo, "staked_principal = \"10.000001\""
          , "[BTC]", "address = " <> quoted btcSegwit
          , "[ETH]", "address = " <> quoted eth, "staked_principal = \"1.000000000000000001\""
          , "[SOL]", "address = " <> quoted sol, "staked_principal = 5"
          , "[ADA]", "address = " <> quoted adaBase
          , "[DOT]", "address = " <> quoted dot
          , "[ATOM]", "address = " <> quoted atom
          ]
      map entryTicker entries @?= ["ALGO", "BTC", "ETH", "SOL", "ADA", "DOT", "ATOM"]
      [p | Algorand _ p <- map entrySource entries] @?= [Just 10_000_001]
      [p | Ethereum _ p <- map entrySource entries] @?= [Just 1_000_000_000_000_000_001]
      [(s, p) | Solana _ s p <- map entrySource entries] @?= [(Discovered, Just 5_000_000_000)]
      map (fmap priceIdText . pinned . priceSource) entries
        @?= map Just ["algo-algorand", "btc-bitcoin", "eth-ethereum", "sol-solana", "ada-cardano", "dot-polkadot", "atom-cosmos"]
      map earnsRewards entries @?= [True, False, True, True, True, True, True]
  , testCase "stake accounts: one or several" $ do
      one <- entriesOf (solWith ("staking_address = " <> quoted solStake1))
      two <- entriesOf (solWith ("staking_address = [" <> quoted solStake1 <> ", " <> quoted solStake2 <> "]"))
      let named = [fmap solText as | es <- [one, two], Solana _ (Named as) _ <- map entrySource es]
      named @?= [[solStake1], [solStake1, solStake2]]
  , testCase "manual assets: exact strings, integers, rewards and an identifier" $ do
      entries <- entriesOf ["[AVAX]", "manual_amount = \"100.10\"", "manual_rewards = \"100.1\"", "price_id = \"avax-avalanche\"", "[xrp]", "manual_amount = 1_000", "[BTC]", "manual_amount = 0"]
      map entryTicker entries @?= ["AVAX", "XRP", "BTC"]
      [(a, r) | Manual a r _ <- map entrySource entries] @?= [(1001 % 10, Just (1001 % 10)), (1000, Nothing), (0, Nothing)]
      map (fmap priceIdText . pinned . priceSource) entries @?= [Just "avax-avalanche", Nothing, Just "btc-bitcoin"]
      map earnsRewards entries @?= [True, False, False]
  , testCase "a manual table for a supported coin may name another identifier" $ do
      entries <- entriesOf ["[DOT]", "manual_amount = 1", "price_id = \"dot-something-else\""]
      map (fmap priceIdText . pinned . priceSource) entries @?= [Just "dot-something-else"]
  , testCase "an enterprise address earns nothing" $
      (map earnsRewards <$> entriesOf ["[ADA]", "address = " <> quoted adaEnterprise]) >>= (@?= [False])
  ]
  where
    pinned s = case s of PricedAs i -> Just i; PricedBySymbol -> Nothing

refused :: [TestTree]
refused =
  [ refusal "nothing configured" [] Nothing ["no coin is configured"]
  , refusal "a syntax error on an address line" ["[BTC]", "address = " <> btcSegwit] (Just 2) ["not valid TOML"]
  , refusal "an unterminated address" ["[BTC]", "address = \"" <> btcSegwit] (Just 2) ["not valid TOML"]
  , refusal "a table twice" ["[BTC]", "address = " <> quoted btcSegwit, "[BTC]", "address = " <> quoted btcSegwit] (Just 3) ["defined twice"]
  , refusal "a ticker twice in different case" ["[btc]", "address = " <> quoted btcSegwit, "[BTC]", "address = " <> quoted btcTaproot] (Just 3) ["[BTC]", "configured twice"]
  , refusal "an address in place of a ticker" ["[" <> btcSegwit <> "]", "address = 1"] (Just 1) ["named by a ticker"]
  , refusal "a value outside a table" ["currency = \"DKK\""] (Just 1) ["[CURRENCY]", "expected a table"]
  , refusal "address and manual_amount" ["[BTC]", "address = " <> quoted btcSegwit, "manual_amount = 1"] (Just 1) ["[BTC]", "both address and manual_amount"]
  , refusal "neither" ["[BTC]"] (Just 1) ["[BTC]", "needs an address or a manual_amount"]
  , refusal "an address for an unsupported coin" ["[AVAX]", "address = " <> quoted eth] (Just 2) ["[AVAX]", "use manual_amount"]
  , refusal "a damaged checksum" ["[BTC]", "address = " <> quoted (T.dropEnd 1 btcSegwit <> "q")] (Just 2) ["[BTC] address", "Bitcoin mainnet"]
  , refusal "another coin's address" ["[ATOM]", "address = " <> quoted osmosis] (Just 2) ["[ATOM] address", "Cosmos Hub"]
  , refusal "a Byron or pointer address" ["[ADA]", "address = " <> quoted adaPointer] (Just 2) ["[ADA] address", "Byron and pointer"]
  , refusal "an address of the wrong type" ["[DOT]", "address = 12"] (Just 2) ["[DOT] address", "quoted string"]
  , refusal "an unknown key" ["[BTC]", "address = " <> quoted btcSegwit, "adress2 = \"x\""] (Just 3) ["[BTC]", "unknown key"]
  , refusal "staked_principal without effect" ["[ADA]", "address = " <> quoted adaBase, "staked_principal = \"1\""] (Just 3) ["[ADA] staked_principal", "no effect"]
  , refusal "staking_address without effect" ["[ETH]", "address = " <> quoted eth, "staking_address = " <> quoted eth] (Just 3) ["[ETH] staking_address", "no effect"]
  , refusal "price_id beside an address" ["[BTC]", "address = " <> quoted btcSegwit, "price_id = \"btc-bitcoin\""] (Just 3) ["[BTC] price_id", "no effect"]
  , refusal "manual_rewards beside an address" ["[BTC]", "address = " <> quoted btcSegwit, "manual_rewards = 1"] (Just 3) ["[BTC] manual_rewards", "no effect"]
  , refusal "a principal of zero" ["[ALGO]", "address = " <> quoted algo, "staked_principal = 0"] (Just 3) ["[ALGO] staked_principal", "above zero"]
  , refusal "a principal finer than the coin" ["[ALGO]", "address = " <> quoted algo, "staked_principal = \"0.0000001\""] (Just 3) ["[ALGO] staked_principal", "at most 6 decimals"]
  , refusal "a TOML float" ["[AVAX]", "manual_amount = 1.5"] (Just 2) ["[AVAX] manual_amount", "in quotes"]
  , refusal "a huge TOML float" ["[AVAX]", "manual_amount = 1e999999999"] (Just 2) ["[AVAX] manual_amount", "in quotes"]
  , refusal "not a number" ["[AVAX]", "manual_amount = nan"] (Just 2) ["[AVAX] manual_amount", "in quotes"]
  , refusal "a negative integer" ["[AVAX]", "manual_amount = -1"] (Just 2) ["[AVAX] manual_amount", "non-negative"]
  , refusal "a negative string" ["[AVAX]", "manual_amount = \"-1\""] (Just 2) ["[AVAX] manual_amount", "non-negative"]
  , refusal "an empty quantity" ["[AVAX]", "manual_amount = \"\""] (Just 2) ["[AVAX] manual_amount", "non-negative"]
  , refusal "a boolean quantity" ["[AVAX]", "manual_amount = true"] (Just 2) ["[AVAX] manual_amount", "non-negative"]
  , refusal "more rewards than holding" ["[AVAX]", "manual_amount = 1", "manual_rewards = \"1.01\""] (Just 3) ["[AVAX] manual_rewards", "no more than manual_amount"]
  , refusal "rewards alone" ["[AVAX]", "manual_rewards = 1"] (Just 1) ["[AVAX]", "needs a manual_amount"]
  , refusal "an identifier that is none" ["[AVAX]", "manual_amount = 1", "price_id = \"../AVAX\""] (Just 3) ["[AVAX] price_id", "identifier"]
  , refusal "a stake account twice" (solWith ("staking_address = [" <> quoted solStake1 <> ", " <> quoted solStake1 <> "]")) (Just 3) ["[SOL] staking_address", "only once"]
  , refusal "no stake account" (solWith "staking_address = []") (Just 3) ["[SOL] staking_address", "at least one"]
  , refusal "a damaged stake account" (solWith ("staking_address = [" <> quoted solStake1 <> ", \"x\"]")) (Just 3) ["[SOL] staking_address", "Solana address"]
  ]

-- | The first error is on this line and says these things; no error repeats a
-- configured address.
refusal :: String -> [Text] -> Maybe Int -> [Text] -> TestTree
refusal name source line says = testCase name $ do
  es <- errorsOf source
  case es of
    ConfigError l t : _ -> do
      l @?= line
      mapM_ (`assertContains` t) says
    [] -> assertFailure "no error"
  mapM_ (assertNoLeak . errorText) es

solWith :: Text -> [Text]
solWith key = ["[SOL]", "address = " <> quoted sol, key]

quoted :: Text -> Text
quoted t = "\"" <> t <> "\""

source' :: [Text] -> ByteString
source' = TE.encodeUtf8 . T.unlines

entriesOf :: [Text] -> IO [Entry]
entriesOf = right . parseConfig . source'

errorsOf :: [Text] -> IO [ConfigError]
errorsOf ls = case parseConfig (source' ls) of
  Left es -> es <$ (assertBool "no error" (not (null es)) :: Assertion)
  Right _ -> assertFailure "accepted"
