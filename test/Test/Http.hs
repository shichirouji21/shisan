-- | The real HTTP implementation against servers on the loopback interface,
-- alone and under the whole program.
module Test.Http (tests) where

import Control.Concurrent (threadDelay)
import Control.Exception (uninterruptibleMask_)
import Control.Monad (forM_, forever)
import Data.Aeson (decodeStrict)
import qualified Data.ByteString as BS
import Data.ByteString (ByteString)
import qualified Data.ByteString.Char8 as BC
import Data.IORef
import Data.List (sort)
import Data.Text (Text)
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Data.Word (Word64)
import GHC.Clock (getMonotonicTimeNSec)
import Network.HTTP.Types (decodePath)
import Test.Tasty (TestTree, testGroup)
import Test.Tasty.HUnit (assertBool, testCase, (@?=))

import Shisan.App (World (..), realWorld, run)
import Shisan.Fetch
import Shisan.Http
import Test.Failures (wholeConfiguration)
import Test.Loopback
import Test.Support
import qualified Test.Synthetic as Synthetic

tests :: TestTree
tests =
  testGroup
    "HTTP on the loopback interface"
    [ testGroup "one exchange" exchanges
    , testGroup "TLS" tlsTests
    , testGroup "the whole program" wholeProgram
    , testGroup "the time limit of a run" limits
    ]

limitsOf :: Int -> Limits
limitsOf ms = Limits (ms * 1000) 100_000

fetchFrom :: Int -> IO (Fetch IO)
fetchFrom number = newFetch (limitsOf 700) (plainAt number) Nothing

sample :: Request
sample = get Mempool ["api", "address", "a b/c"] [("q", "x&y")]

exchanges :: [TestTree]
exchanges =
  [ testCase "a GET with nothing that identifies the user" $
      withServer (\_ send -> send (reply 200 ["X-Name: v"] "hello")) $ \number received -> do
        fetch <- fetchFrom number
        r <- fetch sample >>= right
        (status r, header "x-name" r, body r) @?= (200, Just "v", "hello")
        [q] <- readIORef received
        requestLine q @?= "GET /api/address/a%20b%2Fc?q=x%26y HTTP/1.1"
        sort (map (BC.takeWhile (/= ':')) (headerLines q)) @?= ["Accept", "Accept-Encoding", "Host", "User-Agent"]
        assertBool "user agent" ("User-Agent: shisan/1.0.0" `elem` headerLines q)
  , testCase "a POST carries its JSON" $
      withServer (\_ send -> send (reply 200 [] "{}")) $ \number received -> do
        fetch <- fetchFrom number
        _ <- fetch (post SolanaRpc [] "query") >>= right
        [q] <- readIORef received
        (requestLine q, content q) @?= ("POST / HTTP/1.1", "\"query\"")
        sort (map (BC.takeWhile (/= ':')) (headerLines q)) @?= ["Accept", "Accept-Encoding", "Content-Length", "Content-Type", "Host", "User-Agent"]
  , testCase "every status comes back as an answer" $
      forM_ [404, 429, 500] $ \n ->
        withServer (\_ send -> send (reply n [] "text")) $ \number _ -> do
          fetch <- fetchFrom number
          fmap status <$> fetch sample >>= (@?= Right n)
  , testCase "a redirect is not followed" $
      withServer (\_ send -> send (reply 302 ["Location: /elsewhere"] "")) $ \number received -> do
        fetch <- fetchFrom number
        r <- fetch sample >>= right
        succeeded r @?= Left (BadStatus 302)
        length <$> readIORef received >>= (@?= 1)
  , testCase "a closed port" $ do
      fetch <- closedPort >>= fetchFrom
      failureOf fetch >>= (@?= Just Unreachable)
  , testCase "a connection that closes without an answer" $
      withServer (\_ _ -> pure ()) $ \number _ -> fetchFrom number >>= failureOf >>= (@?= Just Unreachable)
  , testCase "no answer at all" $
      withServer (\_ _ -> threadDelay 5_000_000) $ \number _ -> do
        fetch <- fetchFrom number
        (failure, ms) <- timed (failureOf fetch)
        failure @?= Just TimedOut
        assertBool (show ms) (ms < 2000)
  , testCase "headers in time and then a body that trickles" $
      withServer (\_ send -> send "HTTP/1.1 200 OK\r\nContent-Length: 1000\r\n\r\n" >> forever (send "x" >> threadDelay 50_000)) $ \number _ -> do
        fetch <- fetchFrom number
        (failure, ms) <- timed (failureOf fetch)
        failure @?= Just TimedOut
        assertBool (show ms) (ms < 2000)
  , testCase "a body beyond the size limit" $
      withServer (\_ send -> send "HTTP/1.1 200 OK\r\n\r\n" >> forever (send (BS.replicate 10_000 0x78))) $ \number _ ->
        fetchFrom number >>= failureOf >>= (@?= Just TooLarge)
  , testCase "a compressed body counts at its full size" $
      -- 200,000 zero bytes in gzip
      withServer (\_ send -> send (reply 200 ["Content-Encoding: gzip"] gzipBomb)) $ \number _ ->
        fetchFrom number >>= failureOf >>= (@?= Just TooLarge)
  , testCase "one more attempt after a broken exchange, none after an answer" $ do
      count <- newIORef (0 :: Int)
      let first r _ = atomicModifyIORef' count (\n -> (n + 1, n)) >>= \n -> pure (if n == 0 then r else answer 200 "late")
          attempts r = writeIORef count 0 >> retrying (first r) sample >>= \x -> (,) (either (const Nothing) (Just . status) x) <$> readIORef count
      attempts (Left TimedOut) >>= (@?= (Just 200, 2))
      attempts (Left Unreachable) >>= (@?= (Just 200, 2))
      attempts (answer 429 "") >>= (@?= (Just 429, 1))
      attempts (answer 500 "") >>= (@?= (Just 500, 1))
      attempts (Left TooLarge) >>= (@?= (Nothing, 1))
  ]
  where
    failureOf fetch = either Just (const Nothing) <$> fetch sample

gzipBomb :: ByteString
gzipBomb = BS.pack ([0x1f, 0x8b, 8, 0, 0, 0, 0, 0, 0, 3] <> stored 65535 <> stored 65535 <> final 1)
  where
    -- stored deflate blocks; the decoder must stop long before the checksum
    stored n = [0] <> lengths n <> replicate n 0
    final n = [1] <> lengths n <> replicate n 0
    lengths n = [fromIntegral (n `mod` 256), fromIntegral (n `div` 256), 255 - fromIntegral (n `mod` 256), 255 - fromIntegral (n `div` 256)]

tlsTests :: [TestTree]
tlsTests =
  [ testCase "a trusted certificate for the right name" $ do
      identity <- newIdentity "localhost"
      status' identity [identity] >>= (@?= Right 200)
  , testCase "an untrusted certificate" $ do
      identity <- newIdentity "localhost"
      other <- newIdentity "other.example"
      status' identity [other] >>= (@?= Left Unreachable)
  , testCase "a trusted certificate for another name" $ do
      other <- newIdentity "other.example"
      status' other [other] >>= (@?= Left Unreachable)
  , testCase "a server that does not speak TLS" $
      withGreeting (reply 200 [] "{}") $ \number -> do
        identity <- newIdentity "localhost"
        fetch <- newFetch (limitsOf 3000) (\_ -> Endpoint True "localhost" number) (Just (trusting [identity]))
        fmap status <$> fetch sample >>= (@?= Left Unreachable)
  , testCase "without certificates nothing is contacted" $
      withServer (\_ send -> send (reply 200 [] "{}")) $ \number received -> do
        fetch <- newFetch (limitsOf 3000) (\_ -> Endpoint True "localhost" number) Nothing
        fmap status <$> fetch sample >>= (@?= Left NoCertificates)
        length <$> readIORef received >>= (@?= 0)
  , testCase "the certificate file named by the environment is the only one used" $ do
      certificateFiles (Just "/x.pem") @?= ["/x.pem"]
      assertBool "system files" (length (certificateFiles Nothing) == 3 && certificateFiles (Just "") == certificateFiles Nothing)
  , testCase "every provider is reached over TLS on port 443" $
      forM_ [minBound .. maxBound] $ \p -> (tls (endpoint p), port (endpoint p)) @?= (True, 443)
  ]
  where
    status' identity trusted =
      withTlsServer identity (\_ send -> send (reply 200 [] "{}")) $ \number _ -> do
        fetch <- newFetch (limitsOf 3000) (\_ -> Endpoint True "localhost" number) (Just (trusting trusted))
        fmap status <$> fetch sample

-- | Serve a constructed network with one server for each provider.
withProviders :: Network -> ((Provider -> Endpoint) -> IO a) -> IO a
withProviders network = withBehaviours (\p received send -> send (respond network p received))

-- | One server for each provider, with a behaviour for each.
withBehaviours :: (Provider -> Received -> (ByteString -> IO ()) -> IO ()) -> ((Provider -> Endpoint) -> IO a) -> IO a
withBehaviours behaviour use = go [minBound .. maxBound] []
  where
    go providers ports = case providers of
      [] -> use (\p -> maybe (error "no server") (`plainAt` p) (lookup p ports))
      p : rest -> withServer (behaviour p) (\number _ -> go rest ((p, number) : ports))

-- | The answer of a constructed network, as bytes.
respond :: Network -> Provider -> Received -> ByteString
respond network p received = case network (parsed p received) of
  Right (Response n hs b) -> reply n [TE.encodeUtf8 (k <> ": " <> v) | (k, v) <- hs] b
  Left _ -> reply 500 [] "PROVIDER-TEXT"

-- | The request as the program made it.
parsed :: Provider -> Received -> Request
parsed p received = (get p segments [(TE.decodeUtf8 k, maybe "" TE.decodeUtf8 v) | (k, v) <- parameters]) {payload = decodeStrict (content received)}
  where
    (segments, parameters) = decodePath (BC.takeWhile (/= ' ') (BC.drop 1 (BC.dropWhile (/= ' ') (requestLine received))))

-- | Run the program over real HTTP with the server's behaviour; nothing it
-- prints may hold an address or provider text.
overHttp :: Int -> (Received -> (ByteString -> IO ()) -> IO ()) -> [Text] -> IO (Int, Text, Integer)
overHttp micros behaviour args =
  withServer behaviour $ \number _ -> do
    fetch <- fetchFrom number
    (world, output) <- fakeWorld wholeConfiguration fetch
    (result, ms) <- timed (run world {runMicros = micros} args)
    (o, e) <- output
    assertNoLeak (o <> e)
    pure (result, o <> e, ms)

wholeProgram :: [TestTree]
wholeProgram =
  [ testCase "an ordinary run" $ withProviders ordinary $ \endpoints -> do
      fetch <- newFetch (Limits 5_000_000 4_194_304) endpoints Nothing
      (world, output) <- fakeWorld wholeConfiguration fetch
      result <- run world ["--currency", "DKK"]
      (o, e) <- output
      (result, e) @?= (0, "")
      -- the same text as on the constructed network
      direct <- runWith ordinary wholeConfiguration ["--currency", "DKK"]
      o @?= out direct
  ]
    <> [ testCase ("no address and no provider text after " <> name) $
          forM_ [[], ["--rewards"]] $ \args -> do
            (result, text, _) <- overHttp 1_500_000 behaviour args
            result @?= 3
            assertContains "INCOMPLETE" text
       | (name, behaviour) <- behaviours
       ]
    <> [ testCase "no address after a refused connection" $ do
          fetch <- closedPort >>= fetchFrom
          leakFree fetch 3
       , testCase "no address after a TLS failure" $
          withGreeting "PROVIDER-TEXT" $ \number -> do
            identity <- newIdentity "localhost"
            fetch <- newFetch (limitsOf 700) (\_ -> Endpoint True "localhost" number) (Just (trusting [identity]))
            leakFree fetch 3
       , testCase "no address in the message for an unexpected exception" $
          leakFree (\_ -> ioError (userError (T.unpack Synthetic.btcSegwit <> " PROVIDER-TEXT"))) 4
       ]
  where
    behaviours =
      [ ("no answer", \_ _ -> threadDelay 5_000_000)
      , ("HTTP 429", echoing 429)
      , ("HTTP 500", echoing 500)
      , ("a redirect", \q send -> send (reply 302 ["Location: http://127.0.0.1:1/" <> BC.filter (/= ' ') (requestLine q)] ""))
      , ("malformed JSON", echoing 200)
      , ("a JSON error text", \q send -> send (reply 200 [] ("{\"error\":\"PROVIDER-TEXT " <> BC.filter (/= '"') (requestLine q) <> "\"}")))
      ]
    echoing n q send = send (reply n [] ("PROVIDER-TEXT " <> requestLine q <> content q))
    leakFree fetch expected = do
      (world, output) <- fakeWorld wholeConfiguration fetch
      result <- run world []
      (o, e) <- output
      result @?= expected
      assertNoLeak (o <> e)

limits :: [TestTree]
limits =
  [ testCase "endless pages while every other provider hangs" $ do
      let behaviour q send
            | "/delegations/" `BS.isInfixOf` requestLine q = do
                n <- getMonotonicTimeNSec
                threadDelay 20_000
                send (reply 200 [] ("{\"delegation_responses\":[],\"pagination\":{\"next_key\":\"" <> BC.pack (show n) <> "\",\"total\":\"0\"}}"))
            | "/by_denom" `BS.isInfixOf` requestLine q = send (reply 200 ["x-cosmos-block-height: 5"] "{\"balance\":{\"denom\":\"uatom\",\"amount\":\"5\"}}")
            | otherwise = threadDelay 10_000_000
      (result, text, ms) <- overHttp 1_000_000 behaviour []
      bounded result text ms
  , testCase "a fetch that cannot be interrupted" $ do
      (world, output) <- fakeWorld wholeConfiguration (\_ -> uninterruptibleMask_ (threadDelay 4_000_000) >> pure (Left TimedOut))
      (result, ms) <- timed (run world {runMicros = 1_000_000} [])
      (o, _) <- output
      bounded result o ms
  , testCase "a rate source that never answers leaves time for the holdings" $ do
      -- the limits of the program, all a tenth as long
      let tenth = (`div` 10)
          behaviour p received send
            | p == Frankfurter = threadDelay 20_000_000
            | otherwise = threadDelay 100_000 >> send (respond ordinary p received)
      withBehaviours behaviour $ \endpoints -> do
        fetch <- newFetch defaultLimits {exchangeMicros = tenth (exchangeMicros defaultLimits)} endpoints Nothing
        (world, output) <- fakeWorld wholeConfiguration fetch
        (result, ms) <- timed (run world {runMicros = tenth (runMicros realWorld), rateMicros = tenth (rateMicros realWorld)} ["--currency", "DKK"])
        (o, e) <- output
        (result, e) @?= (3, "")
        -- every quantity is there, and the rate is the only gap
        amounts <- out <$> runWith (instead ordinary [((== Frankfurter) . provider, Left Unreachable)]) wholeConfiguration ["--currency", "DKK"]
        [l | l <- T.lines o, "│" `T.isPrefixOf` l] @?= [l | l <- T.lines amounts, "│" `T.isPrefixOf` l]
        length [() | l <- T.lines o, "! " `T.isPrefixOf` l] @?= 1
        assertContains "no exchange rate" o
        assertBool ("took " <> show ms <> " ms") (ms < 3300)
  , testCase "an exchange rate that cannot be interrupted leaves no time for the rest" $ do
      (world, output) <- fakeWorld wholeConfiguration (\_ -> uninterruptibleMask_ (threadDelay 4_000_000) >> pure (Left TimedOut))
      (result, ms) <- timed (run world {runMicros = 1_000_000} ["--currency", "DKK"])
      (o, _) <- output
      bounded result o ms
  ]
  where
    bounded result text ms = do
      result @?= 3
      assertContains "INCOMPLETE" text
      assertContains "the time limit of the run passed" text
      assertBool ("took " <> show ms <> " ms") (ms < 2500)

-- | The result and the milliseconds it took.
timed :: IO a -> IO (a, Integer)
timed action = do
  before <- getMonotonicTimeNSec
  result <- action
  after <- getMonotonicTimeNSec
  pure (result, toInteger ((after - before :: Word64) `div` 1_000_000))
