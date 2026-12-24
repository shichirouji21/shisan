module Test.Algorand (tests) where

import qualified Data.ByteString as BS
import qualified Data.Set as Set
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertFailure, testCase, (@?=))

import Shisan.Address (parseAlgo)
import Shisan.Chain.Algorand
import Shisan.Fetch
import Shisan.Report
import Test.Fake.Algorand
import Test.Support
import Test.Synthetic

tests :: TestTree
tests =
  testGroup
    "Algorand"
    [ testCase "the account and its balance in each pool" $
        -- credited rewards are inside the balances, pending ones inside the amount
        parts' (found staking Nothing) @?= map counted [1_000_000, 600_000_000]
    , testCase "without a principal: credited rewards as far as they are still there" $
        reward (found staking Nothing) @?= Reward (Set.singleton PrincipalFirst) 120_000_000
    , testCase "with a principal: the difference, up to what was ever credited" $ do
        reward (found staking (Just 590_000_000)) @?= Reward (Set.singleton FromPrincipal) 10_000_000
        reward (found staking (Just 600_000_000)) @?= Reward (Set.singleton FromPrincipal) 0
        reward (found staking (Just 450_000_000)) @?= Reward (Set.singleton FromPrincipal) 150_000_000
    , testCase "a principal out of range, in each direction, leaves the holding known" $ do
        reward (found staking (Just 600_000_001)) @?= RewardUnknown belowPrincipal
        case found staking (Just 449_999_999) of
          p | RewardUnknown (Principal t) <- reward p -> do
            assertContains "too low" t
            parts' p @?= map counted [1_000_000, 600_000_000]
          p -> assertFailure (show p)
    , testCase "rewards withdrawn in part disappear once a principal is set" $ do
        -- 400 deposited, 20 credited, 20 taken out again
        let state = one (ledger [(me, 400_000_000, 20_000_000, 0, 5)])
        reward (found state Nothing) @?= Reward (Set.singleton PrincipalFirst) 20_000_000
        reward (found state (Just 400_000_000)) @?= Reward (Set.singleton FromPrincipal) 0
    , testCase "a pool's reward token is mentioned" $ do
        length (notes (found staking Nothing)) @?= 1
        notes (found (one (ledger [(me, 5, 1, 0, 5)])) Nothing) @?= []
    , testCase "never staked, or left every pool: a known zero, but not beside a principal" $
        mapM_
          ( \state -> do
              (parts' (found state Nothing), reward (found state Nothing)) @?= (map counted [1_000_000, 0], rewarded 0)
              (parts' (found state (Just 1)), reward (found state (Just 1))) @?= ([counted 1_000_000, Missing noStake], RewardUnknown noStake)
          )
          [idle, idle {registered = Just (registryBox [])}]
    , testCase "no box in a registry that does not exist proves nothing" $
        parts' (fst (reading (instead (network idle) [(\r -> path r == ["v2", "applications", "2714516089"], answer 404 "{\"message\":\"application does not exist\"}")]) Nothing))
          @?= [Missing (Failed Nodely (BadStatus 404))]
    , testCase "the answer must be about the registry itself" $
        parts' (fst (reading (instead (network idle) [(\r -> path r == ["v2", "applications", "2714516089"], answer 200 "{\"id\":5}")]) Nothing))
          @?= [Missing (Failed Nodely Malformed)]
    , testCase "another 404 is not an absent box" $
        parts' (fst (reading (instead (network staking) [(at Nodely ["box"], answer 404 "{\"message\":\"PROVIDER-TEXT\"}")]) Nothing)) @?= [Missing (Failed Nodely (BadStatus 404))]
    , testCase "a listed pool without an entry for the account" $
        mapM_
          (\entries -> case parts' (found (one (ledger entries)) Nothing) of [Missing (Unrecognised _)] -> pure (); unexpected -> assertFailure (show unexpected))
          [[(other, 5, 0, 0, 0)], [(me, 5, 0, 0, 0), (me, 6, 0, 0, 0)]]
    , testCase "boxes of another size or shape" $
        mapM_
          (\state -> parts' (found state Nothing) @?= [Missing (Failed Nodely Malformed)])
          [ staking {registered = Just (BS.take 143 (registryBox []))}
          , staking {registered = Just (registryBox [(7, 0, 3001)])}
          , staking {registered = Just (registryBox [(7, 1, 3001), (7, 2, 3001)])}
          , one (BS.drop 1 (ledger []))
          , staking {ledgers = []}
          ]
    , testCase "every box is read at the round of the account" $
        [r | (_, requests) <- [reading (network staking) Nothing], q <- requests, ("round", r) <- query q] @?= replicate 3 "68000000"
    ]
  where
    found state principal = fst (reading (network state) principal)
    one content = staking {registered = Just (registryBox [(7, 1, 3001)]), ledgers = [("3001", content)]}
    reading n principal = case parseAlgo algo of
      Right a -> recorded n (\fetch -> readAlgorand fetch a principal)
      Left _ -> error "synthetic address refused"
