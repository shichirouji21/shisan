-- | Public addresses of the seven supported coins: format and checksum
-- validation, and the forms the providers ask for.
--
-- The constructors are not exported, so an address in the program has always
-- been validated. 'Show' never reveals one, and a parser's 'Left' says what is
-- expected without repeating what was given.
module Shisan.Address
  ( BtcAddress
  , btcText
  , parseBtc
  , EthAddress
  , ethBytes
  , parseEth
  , SolAddress
  , solBytes
  , solText
  , solFromBytes
  , parseSol
  , AdaAddress (..)
  , StakeAddress
  , stakeText
  , EnterpriseAddress
  , enterpriseText
  , parseAda
  , DotAddress
  , dotBytes
  , parseDot
  , AtomAddress
  , atomText
  , parseAtom
  , AlgoAddress
  , algoBytes
  , algoText
  , parseAlgo
  ) where

import Control.Monad (guard)
import Crypto.Hash (Blake2b_512, Digest, Keccak_256, SHA256, SHA512t_256, hash)
import Data.Bits (shiftR, (.&.))
import qualified Data.ByteArray as BA
import Data.ByteArray.Encoding (Base (Base16, Base32), convertFromBase, convertToBase)
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import Data.Char (isHexDigit, isLower, isUpper, toLower, toUpper)
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE

import Shisan.Base58
import Shisan.Bech32

expecting :: Text -> Maybe a -> Either Text a
expecting what = maybe (Left what) Right

-- ---------------------------------------------------------------------------
-- Bitcoin

newtype BtcAddress = BtcAddress {btcText :: Text}
  deriving stock (Eq)

instance Show BtcAddress where show _ = "<BTC address>"

-- | P2PKH, P2SH and segwit (version 0 and later) mainnet addresses.
parseBtc :: Text -> Either Text BtcAddress
parseBtc t = expecting "a Bitcoin mainnet address (1..., 3... or bc1...)" (BtcAddress <$> (segwit `orElse` legacy))
  where
    segwit = do
      (variant, "bc", version : program) <- decodeBech32 t
      bytes <- toBytes program
      let size = BS.length bytes
      guard $ case version of
        0 -> variant == Bech32 && size `elem` [20, 32]
        _ -> variant == Bech32m && version <= 16 && size >= 2 && size <= 40
      pure (T.toLower t)
    legacy = do
      bytes <- decodeBase58 t
      let (payload, check) = BS.splitAt 21 bytes
      guard (BS.length bytes == 25 && BS.head payload `elem` [0x00, 0x05])
      guard (check == BS.take 4 (sha256 (sha256 payload)))
      pure t

orElse :: Maybe a -> Maybe a -> Maybe a
orElse a b = maybe b Just a

sha256 :: ByteString -> ByteString
sha256 b = BA.convert (hash b :: Digest SHA256)

-- ---------------------------------------------------------------------------
-- Ethereum

newtype EthAddress = EthAddress {ethBytes :: ByteString}
  deriving stock (Eq)

instance Show EthAddress where show _ = "<ETH address>"

-- | @0x@ and 40 hexadecimal digits. In mixed case the EIP-55 checksum must
-- hold; all-lower and all-upper forms carry no checksum.
parseEth :: Text -> Either Text EthAddress
parseEth t = expecting "an Ethereum address: 0x and 40 hexadecimal digits, with a valid checksum if in mixed case" $ do
  digits <- T.stripPrefix "0x" t
  guard (T.length digits == 40 && T.all isHexDigit digits)
  bytes <- either (const Nothing) Just (convertFromBase Base16 (TE.encodeUtf8 digits))
  guard (not (T.any isUpper digits && T.any isLower digits) || digits == checksummed (T.toLower digits))
  pure (EthAddress bytes)
  where
    checksummed low = T.pack (zipWith cased (T.unpack low) (nibbles (keccak (TE.encodeUtf8 low))))
    cased c n = if n >= 8 then toUpper c else toLower c
    nibbles = concatMap (\b -> [b `shiftR` 4, b .&. 15]) . BS.unpack
    keccak b = BA.convert (hash b :: Digest Keccak_256) :: ByteString

-- ---------------------------------------------------------------------------
-- Solana

newtype SolAddress = SolAddress {solBytes :: ByteString}
  deriving stock (Eq, Ord)

instance Show SolAddress where show _ = "<SOL address>"

solText :: SolAddress -> Text
solText = encodeBase58 . solBytes

solFromBytes :: ByteString -> Maybe SolAddress
solFromBytes b = if BS.length b == 32 then Just (SolAddress b) else Nothing

-- | Base58 of 32 bytes. The format has no checksum.
parseSol :: Text -> Either Text SolAddress
parseSol t = expecting "a Solana address (base58 of 32 bytes)" (decodeBase58 t >>= solFromBytes)

-- ---------------------------------------------------------------------------
-- Cardano

-- | What an address lets the program read: the whole stake account, or only
-- the address itself when it has no stake credential.
data AdaAddress = AdaStake !StakeAddress | AdaEnterprise !EnterpriseAddress
  deriving stock (Eq, Show)

newtype StakeAddress = StakeAddress {stakeText :: Text}
  deriving stock (Eq)

instance Show StakeAddress where show _ = "<ADA stake address>"

newtype EnterpriseAddress = EnterpriseAddress {enterpriseText :: Text}
  deriving stock (Eq)

instance Show EnterpriseAddress where show _ = "<ADA address>"

-- | A mainnet base, stake or enterprise address (CIP-19). The stake address
-- of a base address is built from the stake credential in its own bytes.
parseAda :: Text -> Either Text AdaAddress
parseAda t = expecting "a Cardano mainnet address (addr1... or stake1...); Byron and pointer addresses are not supported" $ do
  (Bech32, prefix, groups) <- decodeBech32 t
  bytes <- toBytes groups
  (header, body) <- BS.uncons bytes
  guard (header .&. 15 == 1)
  let kind = header `shiftR` 4
      size = BS.length body
  case prefix of
    "addr"
      | kind <= 3 && size == 56 ->
          -- bit 1 of the type says whether the stake part is a script hash
          let stakeHeader = if kind .&. 2 == 0 then 0xe1 else 0xf1
          in Just (AdaStake (stakeAddress (BS.cons stakeHeader (BS.drop 28 body))))
      | kind `elem` [6, 7] && size == 28 -> Just (AdaEnterprise (EnterpriseAddress (T.toLower t)))
    "stake"
      | kind `elem` [14, 15] && size == 28 -> Just (AdaStake (stakeAddress bytes))
    _ -> Nothing
  where
    stakeAddress = StakeAddress . encodeBech32 Bech32 "stake" . fromBytes

-- ---------------------------------------------------------------------------
-- Polkadot

newtype DotAddress = DotAddress {dotBytes :: ByteString}
  deriving stock (Eq)

instance Show DotAddress where show _ = "<DOT address>"

-- | An SS58 address with the Polkadot prefix 0. Other prefixes belong to
-- other networks or to none, so they are refused.
parseDot :: Text -> Either Text DotAddress
parseDot t = expecting "a Polkadot address (SS58 with network prefix 0, starting with 1)" $ do
  bytes <- decodeBase58 t
  let (payload, check) = BS.splitAt 33 bytes
  guard (BS.length bytes == 35 && BS.head payload == 0)
  guard (check == BS.take 2 (BA.convert (hash ("SS58PRE" <> payload) :: Digest Blake2b_512)))
  pure (DotAddress (BS.drop 1 payload))

-- ---------------------------------------------------------------------------
-- Cosmos Hub

newtype AtomAddress = AtomAddress {atomText :: Text}
  deriving stock (Eq)

instance Show AtomAddress where show _ = "<ATOM address>"

parseAtom :: Text -> Either Text AtomAddress
parseAtom t = expecting "a Cosmos Hub account address (cosmos1...)" $ do
  (Bech32, "cosmos", groups) <- decodeBech32 t
  bytes <- toBytes groups
  guard (BS.length bytes `elem` [20, 32])
  pure (AtomAddress (T.toLower t))

-- ---------------------------------------------------------------------------
-- Algorand

newtype AlgoAddress = AlgoAddress {algoBytes :: ByteString}
  deriving stock (Eq)

instance Show AlgoAddress where show _ = "<ALGO address>"

algoText :: AlgoAddress -> Text
algoText (AlgoAddress key) = T.dropWhileEnd (== '=') (TE.decodeLatin1 (convertToBase Base32 (key <> algoChecksum key)))

algoChecksum :: ByteString -> ByteString
algoChecksum key = BS.drop 28 (BA.convert (hash key :: Digest SHA512t_256))

parseAlgo :: Text -> Either Text AlgoAddress
parseAlgo t = expecting "an Algorand address (58 characters)" $ do
  guard (T.length t == 58)
  bytes <- either (const Nothing) Just (convertFromBase Base32 (TE.encodeUtf8 (t <> "======")))
  let (key, check) = BS.splitAt 32 bytes
  guard (BS.length bytes == 36 && check == algoChecksum key)
  let address = AlgoAddress key
  -- the last character carries unused bits; only the canonical form is taken
  guard (algoText address == t)
  pure address
