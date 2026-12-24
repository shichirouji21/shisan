-- | Hashes and encodings of the chains, against published values and values
-- found on the chains themselves.
module Test.Bytes (tests) where

import qualified Data.ByteString as BS
import Data.ByteString (ByteString)
import Data.Text (Text)
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (testCase, (@?=))
import Test.Tasty.QuickCheck (choose, forAll, listOf, oneof, testProperty, vectorOf, (===))

import Shisan.Abi
import Shisan.Bytes
import Shisan.XxHash

tests :: TestTree
tests =
  testGroup
    "bytes"
    [ testCase "XXH64: vectors of the reference implementation" $
        map (xxh64 . (`BS.take` sample)) [0, 1, 4, 8, 32] @?= [0xef46db3751d8e999, 0xe934a84adb052768, 0x9136a0dca57457ee, 0xcdbcf538e71d1348, 0x18b216492bb44b70]
    , testCase "XXH64: longer than one stripe, and text" $ do
        xxh64 (sample <> BS.pack [0x59]) @?= 0x55c8dc3e578f5b59
        xxh64 (sample <> BS.pack [0x59, 0xc0, 0xff, 0xfc, 0x8f, 0x85, 0xb9, 0x33]) @?= 0x23b3810d7d8b1731
        xxh64 "xxhash" @?= 0x32dd38952c4bc720
        xxh64 "I want an unsigned 64-bit seed!" @?= 0xd4cb0a70a2b8c7c1
    , testCase "XXH64: the key hashes of three nomination pool accounts on chain" $
        [xxh64 ("modlpy/nopls" <> BS.pack [0, n] <> BS.replicate 18 0) | n <- [1, 2, 16]] @?= [0xcbbded7fbeb6eadf, 0x98f12e9302de81a7, 0x3fb5f01819fafb21]
    , testCase "selectors come from the signatures" $
        [ hex (BS.take 4 (callData s []))
        | s <- ["balanceOf(address)", "balanceOfUnderlying(address)", "pools()", "exitQueue()", "lastEpoch()", "ticketCount()", "ticketIdAtIndex(uint32)", "ownerOf(uint256)", "ticket(uint256)", "resolve(uint256[])", "caskCount()", "cask(uint32)", "aggregate3((address,bool,bytes)[])"]
        ]
          @?= (["0x70a08231", "0x3af9e669", "0xc5c51dca", "0xffed4bf5", "0x06a4c983", "0xcfbd900f", "0xeddd1bed", "0x6352211e", "0xc129ff32", "0xf8c21535", "0x53a1a203", "0x82fef84a", "0x82ad56cb"] :: [Text])
    , testCase "contract answers of another length are refused" $ do
        oneWord "" @?= Nothing
        oneWord (BS.replicate 31 0) @?= Nothing
        oneWord (BS.replicate 33 0) @?= Nothing
        oneWord (word 7) @?= Just 7
        oneElement (word 32 <> word 1 <> word 9) @?= Just 9
        oneElement (word 32 <> word 2 <> word 9 <> word 9) @?= Nothing
        threeWords (word 1 <> word 2) @?= Nothing
    , testCase "answers of several calls: damaged ones are refused" $ do
        let good = answers [Just (word 5), Nothing, Just ""]
        aggregated 3 good @?= Just [Just (word 5), Nothing, Just ""]
        aggregated 2 good @?= Nothing
        aggregated 3 (BS.take (BS.length good - 40) good) @?= Nothing
        aggregated 1 (word 32 <> word 1 <> word (2 ^ (200 :: Int))) @?= Nothing
        aggregated 1 "" @?= Nothing
    , testProperty "answers of several calls round trip" $
        forAll (listOf (oneof [pure Nothing, Just <$> (choose (0, 70) >>= \n -> BS.pack <$> vectorOf n (choose (0, 255)))])) $ \rs ->
          aggregated (length rs) (answers rs) === Just rs
    , testCase "hexadecimal text" $ do
        unhex "0x00ff" @?= Just (BS.pack [0, 255])
        map unhex ["00ff", "0x0", "0xzz", "", "0X00"] @?= replicate 5 Nothing
        unhex "0x" @?= Just ""
        littleEndian (BS.pack [1, 2]) @?= 513
        toBigEndian 4 258 @?= BS.pack [0, 0, 1, 2]
    ]
  where
    sample = maybe "" id (unhex "0x0052929bb732a3242d00af950eecb893e3dfef93aad6cd2a538b5c3f545a6fd5")

-- | The answer of @aggregate3@ as the contract encodes it.
answers :: [Maybe ByteString] -> ByteString
answers rs = BS.concat ([word 32, word (toInteger (length rs))] <> map word (take (length rs) (scanl (+) (32 * toInteger (length rs)) (map (toInteger . BS.length) bodies))) <> bodies)
  where
    bodies = [BS.concat [word (maybe 0 (const 1) r), word 64, word (toInteger (BS.length d)), d, BS.replicate ((-BS.length d) `mod` 32) 0] | r <- rs, let d = maybe "" id r]
