module Test.Polkadot (tests) where

import Control.Monad (forM_)
import qualified Data.ByteString as BS
import qualified Data.List.NonEmpty as NE
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertBool, assertFailure, testCase, (@?=))

import Shisan.Address (parseDot)
import Shisan.Chain.Polkadot
import Shisan.Fetch
import Shisan.Report
import Test.Fake.Polkadot
import Test.Support
import qualified Test.Synthetic as Synthetic

tests :: TestTree
tests =
  testGroup
    "Polkadot"
    [ testCase "free and reserved, which contains the pool stake, and the pool reward" $
        -- frozen and the hold itself are in no figure
        found pooled @?= position [210_000_000_000, 3_000_000_000] (rewarded 3_000_000_000) []
    , testCase "a claim moves the reward to the balance" $
        found pooled {account = Just (13_000_000_000, 200_000_000_000, 0), pending = 0} @?= position [213_000_000_000, 0] (rewarded 0) []
    , testCase "no staking, and an account that does not exist: known zeros" $ do
        found idle @?= position [10_000_000_000, 0] (rewarded 0) []
        found idle {holds = Nothing} @?= position [10_000_000_000, 0] (rewarded 0) []
        found idle {account = Nothing, holds = Nothing} @?= position [0, 0] (rewarded 0) []
    , testCase "a pending slash is subtracted to the planck and mentioned" $
        forM_ [1, 28_670_188] $ \n -> do
          let p = found pooled {slash = n}
          (parts' p, reward p, length (notes p)) @?= (map counted [210_000_000_000 - n, 3_000_000_000], rewarded 3_000_000_000, 1)
    , testCase "without a pending slash the account's own hold is what counts" $
        -- a pool balance can exceed the hold by a planck or two of rounding
        parts' (found pooled {holds = Just (holdList [(0x53, 0, 194_999_999_998)])}) @?= map counted [210_000_000_000, 3_000_000_000]
    , testCase "a reward that is too small to be claimed is shown and mentioned" $ do
        let p = found pooled {account = Just (0, 200_000_000_000, 0), pending = 99_999_999}
        (reward p, length (notes p)) @?= (rewarded 99_999_999, 1)
        notes (found pooled {account = Just (0, 200_000_000_000, 0), pending = 100_000_000}) @?= []
    , testCase "direct nomination: what was read, and that era rewards are missing" $
        forM_
          [ pooled {bonded = Just controller, member = Nothing, pending = 0, holds = Just (holdList [(0x59, 0, 200_000_000_000)])}
          , pooled {bonded = Just (BS.replicate 32 0x56), member = Nothing, pending = 0, holds = Just (holdList [(0x59, 0, 200_000_000_000)])}
          , pooled {bonded = Just controller, member = Nothing, pending = 0, holds = Just (BS.pack [0])}
          , pooled {bonded = Just controller, holds = Just (holdList [(0x53, 0, 5), (0x59, 0, 6)])}
          ]
          $ \state -> do
            let p = found state
            case (parts' p, reward p) of
              ([Counted _ 210_000_000_000, Counted _ claimable, Missing (Unrecognised t)], RewardUnknown (Unrecognised _)) -> do
                claimable @?= pending state
                assertContains "nominates directly" t
              other -> assertFailure (show other)
    , testCase "forms that are not recognised" $
        forM_
          [ ("a member that needs migration", pooled {unmigrated = 1})
          , ("a member without the hold", pooled {holds = Just (holdList [(0x05, 0, 5)])})
          , ("a member with no holds at all", pooled {holds = Nothing})
          , ("the hold without membership", pooled {member = Nothing})
          , ("a staking hold without a bond", idle {holds = Just (holdList [(0x59, 0, 5)])})
          , ("an unknown reason", pooled {holds = Just (holdList [(0x53, 0, 5), (0x60, 0, 6)])})
          , ("a storage deposit that others paid", pooled {holds = Just (holdList [(0x53, 0, 5), (0x5a, 1, 6)])})
          , ("another layout", pooled {holds = Just (BS.drop 1 (holdList [(0x53, 0, 5)]))})
          ]
          $ \(name, state) -> case (parts' (found state), reward (found state)) of
            ([Counted _ _, Counted _ _, Missing (Unrecognised _)], RewardUnknown (Unrecognised _)) -> pure ()
            other -> assertFailure (name <> ": " <> show other)
    , testCase "another chain answers with plausible zeros and is refused" $
        parts' (found idle {specName = "polkadot"}) @?= [Missing (Failed PolkadotRpc Malformed)]
    , testCase "values of another size, and a slash above the balance" $
        forM_ [pooled {bonded = Just (BS.replicate 31 0x55)}, pooled {unmigrated = 2}, pooled {slash = 200_000_000_001}] $ \state ->
          parts' (found state) @?= [Missing (Failed PolkadotRpc Malformed)]
    , testCase "each call of the batch matters" $
        forM_ [1 .. 8] $ \k -> do
          let p = fst (reading (failingCall k (network pooled)))
          assertBool ("call " <> show k <> ": " <> show p) (parts' p == [Missing (Failed PolkadotRpc ErrorAnswer)])
    , testCase "one request for the block and one for everything else" $
        length (snd (reading (network pooled))) @?= 2
    ]
  where
    controller = BS.replicate 32 0x55
    position ps r ns = Position (NE.fromList (map counted ps)) r ns
    found state = fst (reading (network state))
    reading n = case parseDot Synthetic.dot of
      Right a -> recorded n (`readPolkadot` a)
      Left _ -> error "synthetic address refused"
