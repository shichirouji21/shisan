-- | An Ethereum node with the Kiln pool, its exit queue and Multicall3. The
-- selectors are written out here and the call data is decoded by code of its
-- own, so that they check the program's.
module Test.Fake.Ethereum where

import Data.Aeson (Value (..), object, (.=))
import qualified Data.Aeson.KeyMap as KM
import Data.Bits (shiftL, (.&.))
import qualified Data.ByteString.Char8 as BC
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Numeric (readHex, showHex)

import Test.Network

data State = State
  { chain :: Integer
  , ether, shares :: Integer
  , underlying :: Maybe Integer
    -- ^ 'Nothing' while the pool is paused
  , poolList :: [Text]
  , poolQueue :: Text
  , age :: Integer
    -- ^ seconds since the epoch of the last report
  , held :: Integer
    -- ^ tickets of the wallet by the queue's own count
  , printed :: Integer
  , tickets :: [Ticket]
  , casks :: [(Integer, Integer, Integer)]
  , queuePaused :: Bool
  }

data Ticket = Ticket
  { index :: Integer
  , holder :: Text
  , position, size, cap :: Integer
  , firstCask :: Integer
    -- ^ what @resolve@ answers
  }

-- | 3 ETH in the wallet, 2 shares worth 2.2 ETH, and two tickets: one that
-- the casks have half filled, and an older one that is ready.
staking :: State
staking =
  State
    { chain = 1
    , ether = 3 * eth
    , shares = 2 * eth
    , underlying = Just (2_200_000_000_000_000_000)
    , poolList = [knownPool]
    , poolQueue = knownQueue
    , age = 80_000
    , held = 2
    , printed = 1100
    , tickets =
        [ Ticket 1099 stranger 9000 5 6 (-3)
        , Ticket 1050 me (100 * eth) (4 * eth) (4_400_000_000_000_000_000) 1
        , Ticket 40 me (50 * eth) eth (1_050_000_000_000_000_000) 0
        ]
    , casks = [(49 * eth, 51 * eth, 56 * eth), (100 * eth, 2 * eth, 3 * eth)]
    , queuePaused = False
    }

eth :: Integer
eth = 10 ^ (18 :: Int)

-- | A wallet that never staked.
idle :: State
idle = staking {shares = 0, underlying = Just 0, held = 0, tickets = []}

me, stranger, knownPool, knownQueue, integration, multicall :: Text
me = T.replicate 20 "22"
stranger = T.replicate 20 "23"
knownPool = "00a0be1bbc0c99898df7e6524bf16e893c1e3bb9"
knownQueue = "8d6fd650500f82c7d978a440348e5a9b886943bf"
integration = "2401c39d7ba9e283668a53fcc7b8f5fd9e716fdf"
multicall = "ca11bde05977b3631167028862be2a173976ca11"

-- | The time of the block; its epoch is a whole number.
now :: Integer
now = 1606824023 + 384 * 500_000

network :: State -> Network
network state = rpc $ \method params -> case (method, params) of
  ("eth_getBlockByNumber", [String "latest", Bool False]) -> Right (object ["number" .= t "0x1976400", "timestamp" .= ("0x" <> T.pack (showHex now "")), "hash" .= t "PROVIDER-TEXT"])
  ("eth_chainId", []) -> Right (String ("0x" <> T.pack (showHex (chain state) "")))
  ("eth_getBalance", [String a, String "0x1976400"]) | a == "0x" <> me -> Right (String ("0x" <> T.pack (showHex (ether state) "")))
  ("eth_call", [Object o, String "0x1976400"])
    | Just (String to) <- KM.lookup "to" o, Just (String d) <- KM.lookup "data" o ->
        maybe (Left (object ["code" .= (3 :: Int), "message" .= t "execution reverted: PROVIDER-TEXT", "data" .= t "0xbeab20b9"])) (Right . String . ("0x" <>)) (contract (T.drop 2 to) (T.drop 2 d))
  _ -> Left (object ["code" .= (-32601 :: Int), "message" .= t "PROVIDER-TEXT"])
  where
    t = id :: Text -> Text

    contract to input
      | to == multicall, T.take 8 input == "82ad56cb" = Just (bundle (map nested (subCalls (T.drop 8 input))))
      | otherwise = view to (T.take 8 input) (ws (T.drop 8 input))
    -- a paused queue refuses calls that come from another contract
    nested (to, input) = if to == knownQueue && queuePaused state then Nothing else contract to input

    view to selector arguments = case (selector, arguments) of
      ("70a08231", [a]) | a == number me -> case () of
        _ | to == integration -> Just (w (shares state))
          | to == knownQueue -> Just (w (held state))
          | otherwise -> Nothing
      ("3af9e669", [a]) | to == integration, a == number me -> w <$> underlying state
      ("c5c51dca", []) | to == integration -> Just (T.concat (w 32 : w (toInteger (length (poolList state))) : map (w . number) (poolList state)))
      ("ffed4bf5", []) | to == knownPool -> Just (w (number (poolQueue state)))
      ("06a4c983", []) | to == knownPool -> Just (w (500_000 - age state `div` 384))
      ("cfbd900f", []) | to == knownQueue -> Just (w (printed state))
      ("eddd1bed", [i]) | to == knownQueue, i < printed state -> Just (w (maybe (i `shiftL` 128) identifier (ticketAt i)))
      ("6352211e", [n]) | to == knownQueue, Just k <- ticketAt (n `div` 2 ^ (128 :: Int)), identifier k == n, size k > 0 -> Just (w (number (holder k)))
      ("c129ff32", [n]) | to == knownQueue, Just k <- ticketAt (n `div` 2 ^ (128 :: Int)) -> Just (T.concat (map w [position k, size k, cap k]))
      ("f8c21535", [32, 1, n]) | to == knownQueue, Just k <- ticketAt (n `div` 2 ^ (128 :: Int)) -> Just (T.concat (map w [32, 1, firstCask k `mod` 2 ^ (256 :: Int)]))
      ("53a1a203", []) | to == knownQueue -> Just (w (toInteger (length (casks state))))
      ("82fef84a", [i]) | to == knownQueue, i < toInteger (length (casks state)) -> let (a, b, c) = casks state !! fromInteger i in Just (T.concat (map w [a, b, c]))
      _ -> Nothing
    ticketAt i = case filter ((== i) . index) (tickets state) of
      k : _ -> Just k
      [] -> Nothing

identifier :: Ticket -> Integer
identifier k = (index k `shiftL` 128) + (size k .&. (2 ^ (128 :: Int) - 1))

-- | One word of 64 hexadecimal digits, and back.
w :: Integer -> Text
w n = T.justifyRight 64 '0' (T.pack (showHex n ""))

number :: Text -> Integer
number = fst . foldr const (error "not hexadecimal") . readHex . T.unpack

ws :: Text -> [Integer]
ws = map number . T.chunksOf 64

-- | The calls inside the data of @aggregate3@.
subCalls :: Text -> [(Text, Text)]
subCalls input = [at' (numberAt (64 * i) array) | i <- [0 .. numberAt 64 bytes - 1]]
  where
    -- bytes, since text can only be cut by walking through it
    bytes = TE.encodeUtf8 input
    array = BC.drop 128 bytes
    numberAt offset = fromInteger . number . piece offset 64
    piece offset size = TE.decodeLatin1 . BC.take size . BC.drop offset
    at' offset =
      let tuple = BC.drop (2 * offset) array
      in (piece 24 40 tuple, piece 256 (2 * numberAt 192 tuple) tuple)

-- | The answer of @aggregate3@.
bundle :: [Maybe Text] -> Text
bundle results = T.concat ([w 32, w (toInteger (length results))] <> map w offsets <> bodies)
  where
    bodies = [T.concat [w (maybe 0 (const 1) r), w 64, w (toInteger (T.length d `div` 2)), d <> T.replicate ((-T.length d) `mod` 64) "0"] | r <- results, let d = maybe "beab20b9" id r]
    offsets = scanl (+) (32 * toInteger (length results)) (map ((`div` 2) . toInteger . T.length) (take (length bodies - 1) bodies))
