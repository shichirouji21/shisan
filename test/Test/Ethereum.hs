module Test.Ethereum (tests) where

import Control.Monad (forM_)
import Data.Aeson (object, (.=))
import qualified Data.Set as Set
import qualified Data.Text as T
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertBool, assertFailure, testCase, (@?=))

import Shisan.Address (parseEth)
import Shisan.Chain.Ethereum
import Shisan.Fetch
import Shisan.Report hiding (held)
import Test.Fake.Ethereum hiding (index)
import qualified Test.Fake.Ethereum as Fake
import Test.Support hiding (at)
import qualified Test.Synthetic as Synthetic

tests :: TestTree
tests =
  testGroup
    "Ethereum"
    [ testGroup "holding" holdings
    , testGroup "reward" rewards
    , testGroup "exit tickets" exits
    , testGroup "states in which a figure loses its meaning" anomalies
    ]

holdings :: [TestTree]
holdings =
  [ testCase "ether, the value of the shares, and tickets by what they pay" $
      -- 2 shares, 2 tickets and the size of a ticket would give other figures
      parts' (found staking Nothing) @?= [counted (3 * eth), counted 2_200_000_000_000_000_000, counted 3_250_000_000_000_000_000, Counted (Set.singleton UpperBound) 2_200_000_000_000_000_000]
  , testCase "the row says that a pending exit is an upper bound" $ length (notes (found staking Nothing)) @?= 1
  , testCase "no position: known zeros, one block and one batch" $ do
      let (p, requests) = reading (network idle) Nothing
      (parts' p, reward p, notes p, length requests) @?= (map counted [3 * eth, 0], rewarded 0, [], 2)
  ]

rewards :: [TestTree]
rewards =
  [ testCase "the value above the principal; the exit queue is not part of it" $
      reward (found staking (Just 2_100_000_000_000_000_000)) @?= Reward (Set.singleton FromPrincipal) 100_000_000_000_000_000
  , testCase "without a principal the reward is unavailable and the holding known" $ do
      let p = found staking Nothing
      (reward p, [m | Missing m <- parts' p]) @?= (RewardUnknown principalWanted, [])
  , testCase "a principal that is too high" $ do
      let p = found staking (Just (3 * eth))
      (reward p, [m | Missing m <- parts' p]) @?= (RewardUnknown belowPrincipal, [])
  , testCase "a principal without any position makes the holding unknown" $ do
      let p = found idle (Just eth)
      (reward p, parts' p) @?= (RewardUnknown noStake, [counted (3 * eth), counted 0, Missing noStake])
  , testCase "a principal beside nothing but tickets is explained without a gap in the holding" $ do
      let p = found staking {shares = 1, underlying = Just 1} (Just eth)
      (reward p, [m | Missing m <- parts' p]) @?= (RewardUnknown belowPrincipal, [])
  , testCase "a remainder of up to 1,000 wei is held but is no staked position" $ do
      let left n = found idle {shares = 1, underlying = Just n}
      (parts' (left dust Nothing), reward (left dust Nothing)) @?= (map counted [3 * eth, 1000], rewarded 0)
      (parts' (left dust (Just eth)), reward (left dust (Just eth))) @?= ([counted (3 * eth), counted 1000, Missing noStake], RewardUnknown noStake)
      reward (left (dust + 1) Nothing) @?= RewardUnknown principalWanted
      reward (left (dust + 1) (Just eth)) @?= RewardUnknown belowPrincipal
  , testCase "a shortfall of up to 1,000 wei after a deposit is rounding" $ do
      let short n = reward (found idle {shares = eth, underlying = Just (2 * eth - n)} (Just (2 * eth)))
      short 3 @?= Reward (Set.singleton FromPrincipal) 0
      short dust @?= Reward (Set.singleton FromPrincipal) 0
      short (dust + 1) @?= RewardUnknown belowPrincipal
  ]

exits :: [TestTree]
exits =
  [ testCase "a ticket among the newest thousand ends the search there" $ do
      let (p, requests) = reading (network staking {held = 1, tickets = take 2 (tickets staking)}) Nothing
      drop 2 (parts' p) @?= [counted 2_200_000_000_000_000_000, Counted (Set.singleton UpperBound) 2_200_000_000_000_000_000]
      searches requests @?= 2
  , testCase "a ticket further back" $
      searches (snd (reading (network staking) Nothing)) @?= 3
  , testCase "the whole depth is searched with twenty-one requests, and no further" $ do
      let deep = staking {printed = 30_000, tickets = [Ticket 10_000 me 0 5 5 0], held = 1, casks = [(0, 5, 5)]}
          (p, requests) = reading (network deep) Nothing
      (drop 2 (parts' p), searches requests) @?= ([counted 5], 21)
  , testCase "two tickets of which one is beyond the depth: the exit is unknown" $ do
      let deep = staking {printed = 30_000, tickets = [Ticket 29_999 me 0 5 5 0, Ticket 9_999 me 0 5 5 0], casks = [(0, 5, 5)]}
      case drop 2 (parts' (found deep Nothing)) of
        [Missing (Unrecognised t)] -> assertContains "not found among the newest 20000" t
        other -> assertFailure (show other)
      -- the ticket that was found is pending, but no exit is counted
      notes (found deep {casks = [], tickets = [t {firstCask = -3} | t <- tickets deep]} Nothing) @?= []
  , testCase "a cask that delivers less than the cap, then one that has not come" $
      -- first cask: 150 of 250 for 275 is 165, the cap's share also 165;
      -- second: 100 for 90, below the cap's share of 110; 50 are left
      filled (Ticket 0 me 1000 300 330 0) [(900, 250, 275), (1150, 100, 90)] @?= [counted 255, upTo 75]
  , testCase "a ticket that a loss paid out below its cap is owed no more" $
      filled (Ticket 0 me 0 100 110 0) [(0, 100, 90)] @?= [counted 90]
  , testCase "each cask rounds down, and the last one pays the rest of the cap" $
      filled (Ticket 0 me 0 3 10 0) [(0, 2, 7), (2, 5, 100)] @?= [counted 10]
  , testCase "a ticket over more casks than one request asks for" $
      filled (Ticket 0 me 0 50 100 0) [(n, 1, 2) | n <- [0 .. 49]] @?= [counted 100]
  , testCase "a ticket that was claimed in part has a new identifier and counts with the rest" $
      filled (Ticket 0 me 1150 200 165 1) [(900, 250, 275), (1150, 100, 90)] @?= [counted 82, upTo 83]
  , testCase "a ticket paid in full owes nothing, whatever its cap says" $ do
      let paid = staking {held = 1, printed = 2, tickets = [Ticket 1 me 100 0 77 (-2), Ticket 0 me 0 5 5 0], casks = [(0, 5, 5)]}
      drop 2 (parts' (found paid Nothing)) @?= [counted 5]
  , testCase "a paused queue is an error and never a zero" $ do
      let p = found staking {queuePaused = True} (Just (2 * eth))
      drop 2 (parts' p) @?= [Missing (Failed EthereumRpc ErrorAnswer)]
      reward p @?= Reward (Set.singleton FromPrincipal) 200_000_000_000_000_000
  , testCase "more tickets than the queue counts, or casks that do not fit" $ do
      drop 2 (parts' (found staking {held = 1, tickets = [Ticket 1099 me 0 5 5 0, Ticket 1098 me 0 5 5 0]} Nothing)) @?= [Missing (Failed EthereumRpc Malformed)]
      filled (Ticket 0 me 0 5 5 0) [(1, 5, 5)] @?= [Missing (Failed EthereumRpc Malformed)]
      filled (Ticket 0 me 0 5 5 (-1)) [(0, 5, 5)] @?= [Missing (Failed EthereumRpc Malformed)]
  ]
  where
    searches requests = length [() | r <- requests, "eddd1bed" `T.isInfixOf` T.pack (show (payload r)) || "6352211e" `T.isInfixOf` T.pack (show (payload r))]
    filled ticket cs = drop 2 (parts' (found staking {held = 1, printed = Fake.index ticket + 1, tickets = [ticket], casks = cs} Nothing))
    upTo = Counted (Set.singleton UpperBound)

anomalies :: [TestTree]
anomalies =
  [ testCase "a report that is more than three days old" $ do
      let aged seconds = found staking {age = seconds} (Just (2 * eth))
      reward (aged reportsWithin) @?= Reward (Set.singleton FromPrincipal) 200_000_000_000_000_000
      case (reward (aged (reportsWithin + 384)), drop 1 (parts' (aged (reportsWithin + 384)))) of
        (RewardUnknown (Unrecognised t), Missing (Unrecognised _) : _) -> assertContains "last report is 3 days old" t
        other -> assertFailure (show other)
  , testCase "an old report does not matter without a stake" $
      parts' (found idle {age = 100 * 86400, shares = 1, underlying = Just 1} Nothing) @?= map counted [3 * eth, 1]
  , testCase "a paused pool: the stake is unavailable, but nothing is missing without shares" $ do
      let p = found staking {underlying = Nothing} (Just (2 * eth))
      take 1 (drop 1 (parts' p)) @?= [Missing (Failed EthereumRpc ErrorAnswer)]
      reward p @?= RewardUnknown (Failed EthereumRpc ErrorAnswer)
      parts' (found idle {underlying = Nothing} Nothing) @?= map counted [3 * eth, 0]
  , testCase "another pool, a second pool or another queue" $
      forM_ [staking {poolList = [stranger]}, staking {poolList = [knownPool, stranger]}, staking {poolList = []}, staking {poolQueue = stranger}] $ \state -> do
        let p = found state (Just (2 * eth))
        assertBool (show p) (not (null [() | Missing (Unrecognised _) <- parts' p]))
        case reward p of
          RewardUnknown (Unrecognised _) -> pure ()
          other -> assertFailure (show other)
  , testCase "another chain" $ parts' (found staking {chain = 5} Nothing) @?= [Missing (Failed EthereumRpc Malformed)]
  , testCase "each call of the batch matters" $
      forM_ [1 .. 9] $ \k -> do
        let p = fst (reading (failingCall k (network staking)) (Just (2 * eth)))
        assertBool ("call " <> show k <> ": " <> show p) (not (null [() | Missing _ <- parts' p]))
  , testCase "an address without code answers nothing, which is not zero" $ do
      let empty = rpc $ \method _ -> Right $ case method of
            "eth_getBlockByNumber" -> object ["number" .= ("0x10" :: T.Text), "timestamp" .= ("0x5fc63057" :: T.Text)]
            "eth_call" -> "0x"
            _ -> "0x1"
      parts' (fst (reading empty Nothing)) @?= [Missing (Failed EthereumRpc Malformed)]
  ]

found :: State -> Maybe Integer -> Position Integer
found state principal = fst (reading (network state) principal)

reading :: Network -> Maybe Integer -> (Position Integer, [Request])
reading n principal = case parseEth Synthetic.eth of
  Right a -> recorded n (\fetch -> readEthereum fetch a principal)
  Left _ -> error "synthetic address refused"
