module Main (main) where

import qualified Data.Text as T
import System.Environment (getArgs)
import System.Exit (ExitCode (..), exitWith)

import Shisan.App (realWorld, run)

main :: IO ()
main = do
  code <- run realWorld . map T.pack =<< getArgs
  exitWith (if code == 0 then ExitSuccess else ExitFailure code)
