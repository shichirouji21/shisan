-- | Rules about the source text itself.
module Test.Structure (tests) where

import Control.Monad (forM)
import Data.Char (isAlphaNum)
import Data.List (isSuffixOf)
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.IO.Utf8 as Utf8
import System.Directory (doesDirectoryExist, listDirectory)
import System.FilePath ((</>))
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertBool, testCase, (@?=))

tests :: TestTree
tests =
  testGroup
    "structure"
    [ testCase "the check sees the names it looks for" $ do
        names "x :: Double -> Float -- no Double" @?= ["x", "Double", "Float"]
        names "Double' _ _ -> wrong" @?= ["Double'", "_", "_", "wrong"]
        names "f \"--rewards\" (x :: Double) -- Float" @?= ["f", "x", "Double"]
        names "g \"a \\\" -- b\" writeFile '\"' system" @?= ["g", "writeFile", "system"]
    , testCase "no module uses binary floating point" $ do
        found <- uses (\_ n -> n `elem` ["Double", "Float", "CDouble", "CFloat", "realToFrac", "toRealFloat", "fromRational", "sqrt"])
        found @?= []
    , testCase "only Shisan.Http reaches the network" $ do
        found <- importsOf ["Network.", "Data.X509"]
        filter ((/= "src/Shisan/Http.hs") . fst) found @?= []
        assertBool "the check sees that module's imports" (not (null found))
    , testCase "nothing starts a process or writes a file" $ do
        found <- uses (\_ n -> n `elem` ["writeFile", "appendFile", "openFile", "WriteMode", "AppendMode", "ReadWriteMode", "createProcess", "callProcess", "readProcess", "system"])
        found @?= []
        importsOf ["System.Process", "System.Posix"] >>= (@?= [])
    ]

sources :: IO [(FilePath, Text)]
sources = concat <$> mapM walk ["src", "app"]
  where
    walk dir = do
      entries <- listDirectory dir
      concat <$> forM entries (\e -> do
        let p = dir </> e
        nested <- doesDirectoryExist p
        if nested then walk p else if ".hs" `isSuffixOf` p then (\t -> [(p, t)]) <$> Utf8.readFile p else pure [])

uses :: (FilePath -> Text -> Bool) -> IO [(FilePath, Text)]
uses wanted = do
  files <- sources
  assertBool "no sources found" (length files > 10)
  pure [(file, n) | (file, text) <- files, line <- T.lines text, n <- names line, wanted file n]

importsOf :: [Text] -> IO [(FilePath, Text)]
importsOf prefixes = do
  files <- sources
  pure [(file, line) | (file, text) <- files, line <- T.lines text, "import " `T.isPrefixOf` line, any (`T.isInfixOf` line) (map (" " <>) prefixes)]

-- | The identifiers of a line of Haskell, without its strings and its
-- comment. Two hyphens inside a string do not start a comment.
names :: Text -> [Text]
names line = filter (not . T.null) (T.split (\c -> not (isAlphaNum c || c == '_' || c == '\'')) (T.pack (code (T.unpack line))))
  where
    code text = case text of
      '-' : '-' : _ -> ""
      '\'' : '"' : '\'' : rest -> ' ' : code rest
      '"' : rest -> ' ' : string rest
      c : rest -> c : code rest
      "" -> ""
    string text = case text of
      '\\' : _ : rest -> string rest
      '"' : rest -> ' ' : code rest
      _ : rest -> string rest
      "" -> ""
