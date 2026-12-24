module Test.Cli (tests) where

import Data.Either (isLeft)
import Data.Text (Text)
import qualified Data.Text as T
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertBool, assertFailure, testCase, (@?=))

import Shisan.Cli
import Shisan.Report (View (..))

tests :: TestTree
tests =
  testGroup
    "command line"
    [ testCase "no arguments: the portfolio in US dollars" $ parseArguments [] @?= Right (Show Portfolio usd)
    , testCase "each option and both together, in either order" $ do
        parseArguments ["--rewards"] @?= Right (Show Rewards usd)
        shows' ["--currency", "DKK"] Portfolio "DKK"
        shows' ["--currency=jpy"] Portfolio "JPY"
        shows' ["--rewards", "--currency", "DKK"] Rewards "DKK"
        shows' ["--currency", "dkk", "--rewards"] Rewards "DKK"
    , testCase "help and version win over everything else" $ do
        parseArguments ["--help"] @?= Right Help
        parseArguments ["-h", "--bogus"] @?= Right Help
        parseArguments ["--version"] @?= Right Version
    , testCase "usage errors" $
        mapM_
          (\args -> assertBool (show args) (isLeft (parseArguments args)))
          [["--bogus"], ["-r"], ["extra"], ["--currency"], ["--currency", "DK"], ["--currency", "DKKK"], ["--currency", "D1K"], ["--currency", "D\x00d8K"], ["--currency="], ["--currency", "--rewards"], ["--rewards", "--rewards"], ["--currency", "DKK", "--currency", "JPY"], [""]]
    , testCase "a usage error does not repeat the argument" $ case parseArguments ["SECRET"] of
        Left t -> assertBool (T.unpack t) (not ("SECRET" `T.isInfixOf` t))
        Right _ -> assertFailure "accepted"
    , testCase "currencies without a minor unit" $
        map (fmap minorUnits . parseCurrency) ["JPY", "KRW", "ISK", "DKK", "USD"] @?= map Just [0, 0, 0, 2, 2]
    ]
  where
    shows' :: [Text] -> View -> Text -> IO ()
    shows' args v c = case parseArguments args of
      Right (Show v' c') -> (v', currencyCode c') @?= (v, c)
      other -> assertFailure (show other)
