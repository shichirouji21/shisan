-- | For every request that the program makes, let exactly that request fail
-- in every way, and look at what the whole program then says.
module Test.Failures (tests, wholeConfiguration, configured) where

import Control.Monad (forM_, unless)
import Data.ByteString (ByteString)
import Data.List (nub)
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertBool, assertFailure, testCase, (@?=))

import Shisan.Fetch
import Test.Support
import qualified Test.Synthetic as Synthetic

-- | Each coin's table on its own.
configured :: [(Text, [Text])]
configured =
  [ ("BTC", [address Synthetic.btcSegwit])
  , ("ETH", [address Synthetic.eth, "staked_principal = \"2.1\""])
  , ("SOL", [address Synthetic.sol, "staked_principal = \"15.00312748\""])
  , ("ADA", [address Synthetic.adaBase])
  , ("DOT", [address Synthetic.dot])
  , ("ATOM", [address Synthetic.atom])
  , ("ALGO", [address Synthetic.algo])
  , ("AVAX", ["manual_amount = \"100\"", "manual_rewards = \"1\""])
  ]

  where
    address a = "address = \"" <> a <> "\""

wholeConfiguration :: ByteString
wholeConfiguration = tables (map fst configured)

tables :: [Text] -> ByteString
tables names = TE.encodeUtf8 (T.unlines (concat [("[" <> n <> "]") : ls | (n, ls) <- configured, n `elem` names]))

failures :: [(String, Either Failure Response)]
failures =
  [ ("timeout", Left TimedOut)
  , ("transport failure", Left Unreachable)
  , ("HTTP 429", answer 429 "PROVIDER-TEXT slow down")
  , ("HTTP 503", answer 503 "PROVIDER-TEXT")
  , ("malformed body", answer 200 "PROVIDER-TEXT <html>")
  , ("empty object", answer 200 "{}")
  ]

tests :: TestTree
tests =
  testGroup
    "any single failure is visible"
    [ testCase "without a failure the totals are complete" $
        forM_ views $ \args -> do
          o <- runWith ordinary wholeConfiguration args
          code o @?= 0
          assertLacks "INCOMPLETE" (out o)
    , testGroup "each request of each coin" [testCase (T.unpack name) (eachRequest name) | (name, _) <- configured]
    , testCase "the exchange rate" $
        forM_ failures $ \(how, failure) -> forM_ [[], ["--rewards"]] $ \args -> do
          o <- runWith (instead ordinary [((== Frankfurter) . provider, failure)]) wholeConfiguration (args <> ["--currency", "DKK"])
          incomplete how o
          assertContains "no exchange rate" (out o)
          assertBool "no fallback to US dollars" (not ("USD" `T.isInfixOf` out o))
    ]
  where
    views = [[], ["--rewards"], ["--currency", "DKK"], ["--rewards", "--currency", "DKK"]]

    eachRequest name = forM_ [[], ["--rewards"]] $ \args -> do
      let config = tables [name]
      normal <- runWith ordinary config args
      let requests = nub (asked normal)
      -- Bitcoin has nothing to fetch for the rewards view
      unless (name == "BTC" && args == ["--rewards"]) $
        assertBool "the coin makes requests" (not (null requests))
      forM_ (zip [1 :: Int ..] requests) $ \(i, request) -> forM_ failures $ \(how, failure) -> do
        o <- runWith (instead ordinary [((== request), failure)]) config args
        if holdingOnly name request && args == ["--rewards"]
          then code o @?= 0
          else do
            incomplete (show i <> ", " <> how) o
            assertContains (name <> ": ") (out o)

    -- The one exemption: the exit queue of the ETH staking pool. What is in it
    -- has left the staking position, so it is part of the holding and never
    -- of the reward.
    holdingOnly name request = name == "ETH" && maybe False (T.isInfixOf "ca11bde05977b3631167028862be2a173976ca11" . T.pack . show) (payload request)

    incomplete how o = do
      unless (code o == 3) $ assertFailure (how <> ": exit status " <> show (code o) <> "\n" <> T.unpack (out o))
      let totals = [l | l <- T.lines (out o), "total" `T.isInfixOf` l]
      assertBool (how <> ": the total line is not marked:\n" <> T.unpack (out o)) (any ("INCOMPLETE" `T.isInfixOf`) totals)
      assertBool (how <> ": no figure is marked") (any (`T.isInfixOf` out o) ["unavailable", "partial"])
