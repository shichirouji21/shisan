module Test.Solana (tests) where

import Data.Aeson (Value (Null))
import qualified Data.ByteString as BS
import qualified Data.Set as Set
import Data.Text (Text)
import qualified Data.Text as T
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertBool, assertFailure, testCase, (@?=))

import Shisan.Address (SolAddress, parseSol, solFromBytes, solText)
import Shisan.Chain.Solana
import Shisan.Config (StakeAccounts (..))
import Shisan.Fetch
import Shisan.Report
import Test.Fake.Solana
import Test.Support
import Test.Synthetic

tests :: TestTree
tests =
  testGroup
    "Solana"
    [ testCase "the wallet and all lamports of its stake accounts" $
        -- rent reserves and an undelegated rest are inside the accounts
        parts' (found staking Nothing) @?= map counted [2_000_000_000, 15_003_627_480]
    , testCase "the reward is what the stake is worth above the principal" $
        reward (found staking (Just 15_003_127_480)) @?= Reward (Set.singleton FromPrincipal) 500_000
    , testCase "without a principal the reward is unavailable and the holding known" $ do
        let p = found staking Nothing
        reward p @?= RewardUnknown principalWanted
        assertBool "whole" (null [() | Missing _ <- parts' p])
    , testCase "a principal that is exact, or too high" $ do
        reward (found staking (Just 15_003_627_480)) @?= Reward (Set.singleton FromPrincipal) 0
        let p = found staking (Just 15_003_627_481)
        (reward p, length (parts' p)) @?= (RewardUnknown belowPrincipal, 2)
    , testCase "a withdrawal together with the principal lowers the stake, not the holding" $ do
        let after = withAccounts [(sol, (2_000_500_000, system, "")), (solStake1, (10_002_282_880, stakeProgram, stakeAccount 2 wallet)), (solStake2, (5_000_844_600, stakeProgram, stakeAccount 1 wallet))]
            p = found after (Just 15_003_127_480)
        (sum [a | Counted _ a <- parts' p], reward p) @?= (17_003_627_480, Reward (Set.singleton FromPrincipal) 0)
    , testCase "no stake accounts: a known zero, but not beside a principal" $ do
        let none = staking {discovery = Right []}
        parts' (found none Nothing) @?= map counted [2_000_000_000, 0]
        reward (found none Nothing) @?= rewarded 0
        parts' (found none (Just 1)) @?= [counted 2_000_000_000, counted 0, Missing noStake]
        reward (found none (Just 1)) @?= RewardUnknown noStake
    , testCase "a wallet that does not exist on chain holds nothing" $
        parts' (found (staking {discovery = Right [], accounts = []}) Nothing) @?= map counted [0, 0]
    , testCase "an account that closed after it was listed counts as nothing" $
        parts' (found (withAccounts (take 2 (accounts staking))) Nothing) @?= map counted [2_000_000_000, 10_002_782_880]
    , testCase "a refused listing leaves the wallet and suggests naming the accounts" $ do
        let p = found staking {discovery = Left Null} Nothing
        parts' p @?= [counted 2_000_000_000, Missing (NoDiscovery ErrorAnswer)]
        reward p @?= RewardUnknown (NoDiscovery ErrorAnswer)
        assertContains "staking_address" (problemText (NoDiscovery ErrorAnswer))
    , testCase "named accounts are read without a listing, and the row says so" $ do
        let (p, requests) = reading (network staking {discovery = Left Null}) (Named [address solStake2]) Nothing
        parts' p @?= map counted [2_000_000_000, 5_000_844_600]
        (length requests, length (notes p)) @?= (1, 1)
    , testCase "a named account must be a stake account under this wallet" $
        mapM_
          ( \a -> case parts' (fst (reading (network (withAccounts (take 1 (accounts staking) <> [(solStake1, b) | Just b <- [a]]))) (Named [address solStake1]) Nothing)) of
              [Counted _ 2_000_000_000, Missing (Unrecognised _)] -> pure ()
              other -> assertFailure (show other)
          )
          [ Nothing
          , Just (5, system, "")
          , Just (5, stakeProgram, stakeAccount 2 (BS.replicate 32 0x34))
          , Just (5, stakeProgram, stakeAccount 0 wallet)
          , Just (5, stakeProgram, BS.take 60 (stakeAccount 2 wallet))
          ]
    , testCase "an address that is not a wallet" $ case parts' (found (withAccounts ((sol, (7, stakeProgram, stakeAccount 2 wallet)) : drop 1 (accounts staking))) Nothing) of
        Missing (Unrecognised _) : _ -> pure ()
        other -> assertFailure (show other)
    , testCase "a hundred accounts fit into one call; more are read as well" $ do
        let many = [solText a | n <- [1 .. 150], Just a <- [solFromBytes (BS.replicate 31 0x40 <> BS.pack [n])]]
            state = State (Right many) ((sol, (1, system, "")) : [(a, (10, stakeProgram, stakeAccount 2 wallet)) | a <- many])
            (p, requests) = reading (network state) Discovered Nothing
        (parts' p, length requests) @?= (map counted [1, 1500], 3)
    , testCase "malformed answers" $
        mapM_
          (\b -> parts' (fst (reading (instead (network staking) [(isAccounts, answer 200 b)]) Discovered Nothing)) @?= [Missing (Failed SolanaRpc Malformed)])
          [ "{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{\"value\":[]}}"
          , "{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{\"value\":[null,null,{\"lamports\":-1,\"owner\":\"x\",\"data\":[\"\",\"base64\"]}]}}"
          , "{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{\"value\":[null,null,{\"lamports\":1.5,\"owner\":\"x\",\"data\":[\"\",\"base64\"]}]}}"
          , "{\"jsonrpc\":\"2.0\",\"id\":2,\"result\":{\"value\":[null,null,null]}}"
          , "{\"jsonrpc\":\"2.0\",\"id\":1}"
          ]
    ]
  where
    found state principal = fst (reading (network state) Discovered principal)
    withAccounts as = staking {accounts = as}
    reading n selection principal = recorded n (\fetch -> readSolana fetch (address sol) selection principal)
    isAccounts r = "getMultipleAccounts" `T.isInfixOf` T.pack (show (payload r))

address :: Text -> SolAddress
address = either (error "synthetic address refused") id . parseSol
