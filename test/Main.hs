module Main (main) where

import Test.Tasty (defaultMain, testGroup)

import qualified Test.Address
import qualified Test.App
import qualified Test.Bitcoin
import qualified Test.Cli
import qualified Test.Config
import qualified Test.Cosmos
import qualified Test.Decimal
import qualified Test.Executable
import qualified Test.Failures
import qualified Test.Http
import qualified Test.Market
import qualified Test.Render
import qualified Test.Report
import qualified Test.Structure

main :: IO ()
main =
  defaultMain $
    testGroup
      "shisan"
      [ Test.Decimal.tests
      , Test.Address.tests
      , Test.Config.tests
      , Test.Cli.tests
      , Test.Report.tests
      , Test.Render.tests
      , Test.Market.tests
      , Test.Bitcoin.tests
      , Test.Cosmos.tests
      , Test.Failures.tests
      , Test.App.tests
      , Test.Http.tests
      , Test.Structure.tests
      , Test.Executable.tests
      ]
