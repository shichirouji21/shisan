-- | Address formats, against published vectors and synthetic addresses made
-- by a separate implementation.
module Test.Address (tests) where

import qualified Data.ByteString as BS
import Data.Either (isLeft, isRight)
import Data.Text (Text)
import qualified Data.Text as T
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (testCase, (@?=))
import Test.Tasty.QuickCheck (forAll, choose, testProperty, vectorOf, (===))

import Shisan.Address
import Shisan.Base58
import Shisan.Bech32
import Test.Synthetic

tests :: TestTree
tests =
  testGroup
    "addresses"
    [ testCase "Bitcoin: synthetic and BIP 173 / BIP 350 vectors" $ do
        accepts parseBtc [btcSegwit, btcTaproot, btcP2pkh, btcP2sh, T.toUpper btcSegwit, "BC1QW508D6QEJXTDG4Y5R3ZARVARY0C5XW7KV8F3T4", "bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vqzk5jj0"]
        fmap btcText (parseBtc (T.toUpper btcSegwit)) @?= Right btcSegwit
    , testCase "Bitcoin: testnet, wrong checksum variant, mixed case, bad length" $
        refuses parseBtc [btcTestnet, "tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx", "bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vqh2y7hd", "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kemeawh", "Bc1qzyg3zyg3zyg3zyg3zyg3zyg3zyg3zyg3h8ffkz", "bc1gmk9yu", "", "1"]
    , testCase "Ethereum: EIP-55 vectors, one case only, and a wrong checksum" $ do
        accepts parseEth [eth, "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed", "0xfB6916095ca1df60bB79Ce92cE3Ea74c37c5d359", "0x5aaeb6053f3e94c9b9a09f33669435e7ef1beaed", "0x5AAEB6053F3E94C9B9A09F33669435E7EF1BEAED"]
        refuses parseEth ["0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAeD", T.drop 2 eth, eth <> "2", T.dropEnd 1 eth, "0X" <> T.drop 2 eth, "0x222222222222222222222222222222222222222g"]
        fmap ethBytes (parseEth eth) @?= Right (BS.replicate 20 0x22)
    , testCase "Solana: 32 bytes of base58" $ do
        accepts parseSol [sol, "11111111111111111111111111111111", "Stake11111111111111111111111111111111111111"]
        refuses parseSol [T.dropEnd 1 sol, sol <> "1", "0" <> T.drop 1 sol, "", btcP2pkh, T.replicate 5000 "z"]
        fmap solText (parseSol sol) @?= Right sol
    , testCase "Cardano: the stake address comes from the address's own bytes" $ do
        parseAda adaBase @?= parseAda adaStake
        parseAda adaBaseScript @?= parseAda adaStakeScript
        fmap stakeOf (parseAda adaBase) @?= Right (Just adaStake)
        fmap stakeOf (parseAda adaBaseScript) @?= Right (Just adaStakeScript)
        fmap stakeOf (parseAda adaEnterprise) @?= Right Nothing
    , testCase "Cardano: CIP-19 vectors" $ do
        let key = "stake1uyehkck0lajq8gr28t9uxnuvgcqrc6070x3k9r8048z8y5gh6ffgw"
            script = "stake178phkx6acpnf78fuvxn0mkew3l0fd058hzquvz7w36x4gtcccycj5"
        map (fmap stakeOf . parseAda)
          [ "addr1qx2fxv2umyhttkxyxp8x0dlpdt3k6cwng5pxj3jhsydzer3n0d3vllmyqwsx5wktcd8cc3sq835lu7drv2xwl2wywfgse35a3x"
          , "addr1z8phkx6acpnf78fuvxn0mkew3l0fd058hzquvz7w36x4gten0d3vllmyqwsx5wktcd8cc3sq835lu7drv2xwl2wywfgs9yc0hh"
          , "addr1yx2fxv2umyhttkxyxp8x0dlpdt3k6cwng5pxj3jhsydzerkr0vd4msrxnuwnccdxlhdjar77j6lg0wypcc9uar5d2shs2z78ve"
          , "addr1x8phkx6acpnf78fuvxn0mkew3l0fd058hzquvz7w36x4gt7r0vd4msrxnuwnccdxlhdjar77j6lg0wypcc9uar5d2shskhj42g"
          , "addr1vx2fxv2umyhttkxyxp8x0dlpdt3k6cwng5pxj3jhsydzers66hrl8"
          , "addr1w8phkx6acpnf78fuvxn0mkew3l0fd058hzquvz7w36x4gtcyjy7wx"
          , key
          , script
          ]
          @?= map Right [Just key, Just key, Just script, Just script, Nothing, Nothing, Just key, Just script]
    , testCase "Cardano: pointer, Byron, test network and damaged addresses" $
        refuses parseAda [adaPointer, adaTestnet, adaByron, T.dropEnd 1 adaBase <> "w", adaStake <> "q", atom, ""]
    , testCase "Polkadot: prefix 0 only" $ do
        accepts parseDot [dot, "15oF4uVJwmo4TdGW7VfQxNLavjCXviqxT9S1MgbjMNHr6Sp5"]
        refuses parseDot [dotGeneric, dotKusama, T.dropEnd 1 dot <> "k", "", sol]
        fmap dotBytes (parseDot dot) @?= Right (BS.replicate 32 0x55)
    , testCase "Cosmos Hub: account addresses only" $ do
        accepts parseAtom [atom]
        refuses parseAtom [atomValidator, osmosis, T.dropEnd 1 atom <> "q", ""]
    , testCase "Algorand: checksum and canonical form" $ do
        accepts parseAlgo [algo, "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAY5HFKQ"]
        refuses parseAlgo [T.dropEnd 1 algo <> "J", T.dropEnd 1 algo, "B" <> T.drop 1 algo, T.toLower algo, ""]
        fmap algoBytes (parseAlgo algo) @?= Right (BS.replicate 32 0x77)
        fmap algoText (parseAlgo algo) @?= Right algo
    , testCase "an address never shows itself, and a refusal never repeats the input" $ do
        map show [fmap (const ()) (parseBtc btcP2pkh)] @?= ["Right ()"]
        fmap show (parseEth eth) @?= Right "<ETH address>"
        fmap show (parseAda adaBase) @?= Right "AdaStake <ADA stake address>"
        either (T.isInfixOf btcTestnet) (const True) (parseBtc btcTestnet) @?= False
    , testProperty "base58 round trip" $ forAll bytes $ \b -> decodeBase58 (encodeBase58 b) === Just b
    , testProperty "bech32 round trip" $ forAll bytes $ \b ->
        (decodeBech32 (encodeBech32 Bech32m "test" (fromBytes b)) >>= \(v, p, d) -> (,,) v p <$> toBytes d) === Just (Bech32m, "test", b)
    ]
  where
    accepts :: (Text -> Either Text a) -> [Text] -> IO ()
    accepts parse = mapM_ (\t -> (t, isRight (parse t)) @?= (t, True))
    refuses :: (Text -> Either Text a) -> [Text] -> IO ()
    refuses parse = mapM_ (\t -> (t, isLeft (parse t)) @?= (t, True))
    stakeOf a = case a of
      AdaStake s -> Just (stakeText s)
      AdaEnterprise _ -> Nothing
    bytes = choose (0, 60) >>= \n -> BS.pack <$> vectorOf n (choose (0, 255))
