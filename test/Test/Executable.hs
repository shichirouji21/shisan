-- | The built program, started with an environment of its own. It has no
-- usable certificate file there, so it cannot contact anything.
module Test.Executable (tests) where

import qualified Data.ByteString as BS
import Data.ByteString (ByteString)
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import System.Directory (createDirectoryIfMissing, findExecutable, makeAbsolute)
import System.Environment (lookupEnv)
import System.Exit (ExitCode (..))
import System.FilePath ((</>))
import System.IO (hClose)
import System.IO.Temp (withSystemTempDirectory)
import System.Process (CreateProcess (..), StdStream (..), createProcess, proc, waitForProcess)
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertFailure, testCase, (@?=))

import Shisan.Cli (helpText)
import Test.Support
import qualified Test.Synthetic as Synthetic

tests :: TestTree
tests =
  testGroup
    "executable"
    [ testCase "--version" $ started Nothing ["--version"] >>= (@?= (ExitSuccess, "shisan 1.0.0\n", ""))
    , testCase "--help" $ started Nothing ["--help"] >>= (@?= (ExitSuccess, helpText, ""))
    , testCase "runtime options are ordinary arguments" $
        started Nothing ["+RTS", "-s"] >>= (@?= (ExitFailure 1, "", "shisan: unexpected argument at position 1\nTry 'shisan --help'.\n"))
    , testCase "a missing configuration names the path and the example" $ do
        (code', out', err') <- started Nothing []
        (code', out') @?= (ExitFailure 2, "")
        mapM_ (`assertContains` err') ["~/.config/shisan/config.toml", "config.example.toml"]
    , testCase "a configuration that cannot be read" $ do
        (code', out', err') <- startedWith (\file -> createDirectoryIfMissing True file) []
        (code', out', err') @?= (ExitFailure 2, "", "shisan: ~/.config/shisan/config.toml: it cannot be read\n")
    , testCase "an invalid configuration" $ do
        (code', out', err') <- started (Just ("[BTC]\naddress = \"" <> TE.encodeUtf8 Synthetic.btcTestnet <> "\"\n")) []
        (code', out') @?= (ExitFailure 2, "")
        assertContains "config.toml:2: [BTC] address" err'
        assertNoLeak err'
    , testCase "the table is written in UTF-8 under LANG=C, without colour in a pipe" $ do
        (code', out', err') <- started (Just ("[BTC]\naddress = \"" <> TE.encodeUtf8 Synthetic.btcSegwit <> "\"\n")) []
        (code', err') @?= (ExitFailure 3, "")
        mapM_ (`assertContains` out') ["╭", "INCOMPLETE", "no trusted certificates found; set SSL_CERT_FILE"]
        assertLacks "\ESC" out'
        assertNoLeak out'
    ]

started :: Maybe ByteString -> [String] -> IO (ExitCode, Text, Text)
started config = startedWith (\file -> mapM_ (BS.writeFile file) config)

-- | Start it after the action has made the configuration file.
startedWith :: (FilePath -> IO ()) -> [String] -> IO (ExitCode, Text, Text)
startedWith prepare args = withSystemTempDirectory "shisan" $ \home -> do
  exe <- lookupEnv "SHISAN_EXE" >>= maybe (findExecutable "shisan") (fmap Just . makeAbsolute)
  let dir = home </> ".config" </> "shisan"
  createDirectoryIfMissing True dir
  prepare (dir </> "config.toml")
  case exe of
    Nothing -> assertFailure "shisan is not on PATH and SHISAN_EXE is not set"
    Just file -> do
      let vars = [("HOME", home), ("LANG", "C"), ("LC_ALL", "C"), ("SSL_CERT_FILE", home </> "none.pem")]
      (_, Just o, Just e, child) <- createProcess (proc file args) {env = Just vars, std_in = NoStream, std_out = CreatePipe, std_err = CreatePipe}
      out' <- BS.hGetContents o
      err' <- BS.hGetContents e
      hClose e
      status' <- waitForProcess child
      pure (status', decoded out', decoded err')
  where
    decoded b = either (const (T.pack "not UTF-8")) id (TE.decodeUtf8' b)
