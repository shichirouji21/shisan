-- | Ethereum: the wallet, its share of the Kiln pool behind Trust Wallet's
-- "Trust Nodes", and its tickets in the pool's exit queue, from JSON-RPC.
module Shisan.Chain.Ethereum
  ( readEthereum
  , scanDepth
  , dust
  , reportsWithin
  ) where

import Control.Monad (unless, when)
import Control.Monad.Trans.Class (lift)
import Control.Monad.Trans.Except (except, runExceptT, throwE)
import Data.Aeson (Value, object, toJSON, withObject, withText, (.=))
import Data.Aeson.Types (Parser, explicitParseField)
import Data.Bits (shiftL, shiftR, (.&.))
import Data.ByteString (ByteString)
import Data.Char (isHexDigit)
import Data.List.NonEmpty (NonEmpty (..))
import qualified Data.Map.Strict as Map
import qualified Data.Set as Set
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Read as T (hexadecimal)
import Numeric (showHex)

import Shisan.Abi
import Shisan.Address (EthAddress, ethBytes)
import Shisan.Bytes (bigEndian, hex, toBigEndian, unhex)
import Shisan.Fetch
import Shisan.Report

-- | The staking contract ("On-Chain Staked Ethereum", which Trust Wallet
-- lists as "Trust Nodes"), the Kiln pool it uses, that pool's exit queue, and
-- the public Multicall3 contract.
integration, pool, queue, multicall :: Integer
integration = 0x2401c39d7ba9e283668a53fcc7b8f5fd9e716fdf
pool = 0x00a0be1bbc0c99898df7e6524bf16e893c1e3bb9
queue = 0x8d6fd650500f82c7d978a440348e5a9b886943bf
multicall = 0xca11bde05977b3631167028862be2a173976ca11

-- | What rounding alone can explain, in wei. Every conversion between ether
-- and shares rounds down against the staker, by about 3 wei for a deposit,
-- and a full exit usually leaves one share worth 1 wei behind.
dust :: Integer
dust = 1000

-- | The pool reports once a day. After this many seconds without a report the
-- value of its shares is no longer current: the report of a loss, for
-- example, can be held back.
reportsWithin :: Integer
reportsWithin = 3 * 86400

-- | How many of the newest exit tickets are looked through.
scanDepth :: Integer
scanDepth = 20000

-- | In wei, all read at one block. The parts are disjoint: an exit burns its
-- shares at once and leaves a ticket, and a claim turns the ticket into ether
-- in the wallet. The numbers of shares and tickets are not amounts.
readEthereum :: Monad m => Fetch m -> EthAddress -> Maybe Integer -> m (Position Integer)
readEthereum fetch address principal = either (unread . Failed EthereumRpc) id <$> runExceptT reading
  where
    wallet = bigEndian (ethBytes address)
    reading = do
      (number, time) <- askRpc fetch EthereumRpc [""] (Call "eth_getBlockByNumber" [toJSON ("latest" :: Text), toJSON False]) block
      let at = toJSON ("0x" <> T.pack (showHex number ""))
          call contract input = Call "eth_call" [object ["to" .= hex (toBigEndian 20 contract), "data" .= hex input], at]
          view' contract signature arguments = call contract (callData signature arguments)
          several calls =
            askRpc fetch EthereumRpc [""] (call multicall (aggregate calls)) (contractAnswer Just)
              >>= maybe malformed pure . aggregated (length calls)
      answers <-
        askRpcs
          fetch
          EthereumRpc
          [""]
          [ Call "eth_chainId" []
          , Call "eth_getBalance" [toJSON (hex (ethBytes address)), at]
          , view' integration "balanceOf(address)" [wallet]
          , view' integration "balanceOfUnderlying(address)" [wallet]
          , view' integration "pools()" []
          , view' pool "exitQueue()" []
          , view' pool "lastEpoch()" []
          , view' queue "balanceOf(address)" [wallet]
          , view' queue "ticketCount()" []
          ]
      case answers of
        [chain, balance, shares, underlying, poolList, poolQueue, epoch, held', printed] -> do
          chainId <- except (chain >>= decodeResult quantity)
          when (chainId /= 1) malformed
          own <- except (balance >>= decodeResult quantity)
          onlyPool <- except (poolList >>= decodeResult (contractAnswer oneElement'))
          itsQueue <- except (number' poolQueue)
          outstanding <- except (number' held')
          exits <-
            if outstanding == 0
              then pure (Right [])
              else lift (runExceptT (except (number' printed) >>= readExits several wallet outstanding))
          let staked = do
                -- without shares there is nothing whose value could be unknown
                sharesHeld <- readable (number' shares)
                value <- if sharesHeld == 0 then Right 0 else readable (number' underlying)
                if value <= dust then Right value else do
                  reported <- readable (number' epoch)
                  current (time - beaconGenesis - 384 * reported) value
          pure (settle (onlyPool == Just pool && itsQueue == queue) own staked outstanding (readable exits))
        _ -> malformed

    number' = (>>= decodeResult (contractAnswer oneWord))
    readable = either (Left . Failed EthereumRpc) Right
    -- the pool list is well formed even when it is not the expected one
    oneElement' bytes = Just (oneElement bytes)

    current age value
      | age > reportsWithin = Left (Unrecognised ("the staking pool's last report is " <> showT (age `div` 86400) <> " days old, so the staked amount is not current"))
      | otherwise = Right value

    settle expected own staked outstanding exits =
      Position
        { parts = counted own :| stakeParts <> exitParts <> [Missing unknownPool | not expected]
        , reward = if expected then earned' else RewardUnknown unknownPool
        , notes = [HoldingNote "a pending exit is counted at its highest possible amount" | Counted marks' _ <- exitParts, UpperBound `Set.member` marks']
        }
      where
        (stakeParts, earned') = case staked of
          Left problem -> ([Missing problem], RewardUnknown problem)
          Right value -> let (problems, r) = overPrincipal dust (outstanding > 0) principal value in (counted value : map Missing problems, r)
        exitParts = case exits of
          Left problem -> [Missing problem]
          Right fs
            | toInteger (length fs) /= outstanding -> [Missing notFound]
            | otherwise -> [counted (sum (map claimable fs)) | not (null fs)] <> [Counted (Set.singleton UpperBound) p | let p = sum (map pending fs), p > 0]
    unknownPool = Unrecognised "the staking contract no longer uses the one pool and exit queue that this version knows; look for a newer version"
    notFound = Unrecognised ("an exit ticket was not found among the newest " <> showT scanDepth <> "; claiming an old ticket that is ready completes the row")

-- | The start of the beacon chain; an epoch is 384 seconds.
beaconGenesis :: Integer
beaconGenesis = 1606824023

-- ---------------------------------------------------------------------------
-- The exit queue

-- | A ticket's place in the queue, in pool shares, and the most it can still
-- pay, in wei.
data Ticket = Ticket {place :: !Integer, size :: !Integer, cap :: !Integer}

-- | A cask of ether that the pool has delivered for a stretch of the queue.
data Cask = Cask {start :: !Integer, extent :: !Integer, value' :: !Integer}

-- | A ticket while casks are poured into it: the next cask, and what the
-- earlier ones pay.
data Filling = Filling {next :: !Integer, claimable :: !Integer, rest :: !Ticket}

-- | What the part of a ticket that no cask has reached can pay at most. The
-- cap of a ticket that is used up means nothing.
pending :: Filling -> Integer
pending f = if size (rest f) > 0 then cap (rest f) else 0

-- | Pour the casks into the ticket as far as they are at hand. Each pays its
-- share of what the pool delivered, but no more than the same share of the
-- cap; both round down.
fill :: Map.Map Integer Cask -> Filling -> Either Failure Filling
fill casks f@(Filling k paid t)
  | size t == 0 = Right f
  | Just c <- Map.lookup k casks =
      let part = min (size t) (start c + extent c - place t)
          pay = min (part * value' c `div` extent c) (part * cap t `div` size t)
      in if place t < start c || part <= 0
           then Left Malformed
           else fill casks (Filling (k + 1) (paid + pay) (Ticket (place t + part) (size t - part) (cap t - pay)))
  | otherwise = Right f

type Several m = [SubCall] -> Reading m [Maybe ByteString]

-- | The wallet's tickets, valued. There are fewer than outstanding when some
-- were not among the newest ones.
readExits :: Monad m => Several m -> Integer -> Integer -> Integer -> Reading m [Filling]
readExits several wallet outstanding printed = do
  found <- findTickets several wallet outstanding printed
  let ask' = answered several
  casks <- ask' oneWord [onQueue "caskCount()" []] >>= \ns -> case ns of
    [n] -> pure n
    _ -> malformed
  tickets <- ask' threeWords [onQueue "ticket(uint256)" [t] | t <- found]
  unless (and [s == t .&. lowHalf | (t, (_, s, _)) <- zip found tickets]) malformed
  first <- ask' threeWords [onQueue "resolve(uint256[])" [32, 1, t] | t <- found]
  fillings <- traverse (either throwE pure) [Filling <$> from casks r <*> pure 0 <*> pure (Ticket p s c) | (r, (p, s, c)) <- zip first tickets]
  pour casks Map.empty fillings
  where
    -- an array of one signed number: the first cask, or -3 when no cask has
    -- reached the ticket yet
    from casks answer = case answer of
      (32, 1, n)
        | n < casks -> Right n
        | n == bit256 - 3 -> Right casks
      _ -> Left Malformed
    bit256 = 1 `shiftL` 256

    pour casks known fillings = do
      filled <- either throwE pure (traverse (fill known) fillings)
      let wanted = Set.toList (Set.fromList [k | f <- filled, size (rest f) > 0, k <- [next f .. min (casks - 1) (next f + 19)]])
      if null wanted
        then pure filled
        else do
          more <- answered several threeWords [onQueue "cask(uint32)" [k] | k <- wanted]
          pour casks (Map.fromList (zip wanted [Cask p s v | (p, s, v) <- more])) filled

-- | Look for the wallet's tickets from the newest one back, a thousand at a
-- time, until all are found or the depth is reached. A ticket's identifier is
-- its index and, in the low half, what is left of its size; a ticket that was
-- paid in full has nothing left and no owner.
findTickets :: Monad m => Several m -> Integer -> Integer -> Integer -> Reading m [Integer]
findTickets several wallet outstanding printed = go [] [] printed
  where
    lowest = max 0 (printed - scanDepth)
    go found unowned upper
      | toInteger (length found) > outstanding = malformed
      | toInteger (length found) == outstanding || (null unowned && upper <= lowest) = pure found
      | otherwise = do
          let lower = max lowest (upper - 1000)
              indices = [upper - 1, upper - 2 .. lower]
          -- one request asks for the owners of the last thousand and for the
          -- identifiers of the next
          answers <- several (map (\t -> onQueue "ownerOf(uint256)" [t]) unowned <> map (\i -> onQueue "ticketIdAtIndex(uint32)" [i]) indices) >>= traverse (readAnswer oneWord)
          let (owners, tickets) = splitAt (length unowned) answers
          unless (and (zipWith (\i t -> t `shiftR` 128 == i) indices tickets)) malformed
          go (found <> [t | (t, o) <- zip unowned owners, o == wallet]) [t | t <- tickets, t .&. lowHalf /= 0] lower

lowHalf :: Integer
lowHalf = (1 `shiftL` 128) - 1

onQueue :: ByteString -> [Integer] -> SubCall
onQueue signature arguments = SubCall queue (callData signature arguments)

-- | Any number of calls, a thousand in one request, each decoded.
answered :: Monad m => Several m -> (ByteString -> Maybe a) -> [SubCall] -> Reading m [a]
answered several decode calls = case splitAt 1000 calls of
  ([], _) -> pure []
  (now, later) -> (<>) <$> (several now >>= traverse (readAnswer decode)) <*> answered several decode later

-- | A call that failed, as all do while the contracts are paused, is an error
-- answer and never a zero.
readAnswer :: Monad m => (ByteString -> Maybe a) -> Maybe ByteString -> Reading m a
readAnswer decode = maybe (throwE ErrorAnswer) (maybe malformed pure . decode)

-- ---------------------------------------------------------------------------
-- JSON values

block :: Value -> Parser (Integer, Integer)
block = withObject "block" $ \o -> (,) <$> explicitParseField quantity o "number" <*> explicitParseField quantity o "timestamp"

-- | A number in hexadecimal without padding.
quantity :: Value -> Parser Integer
quantity = withText "quantity" $ \t -> case T.stripPrefix "0x" t of
  Just digits | not (T.null digits), T.length digits <= 64, T.all isHexDigit digits, Right (n, "") <- T.hexadecimal digits -> pure n
  _ -> fail "not a quantity"

contractAnswer :: (ByteString -> Maybe a) -> Value -> Parser a
contractAnswer decode = withText "bytes" (maybe (fail "unexpected bytes") pure . (\t -> unhex t >>= decode))

showT :: Integer -> Text
showT = T.pack . show
