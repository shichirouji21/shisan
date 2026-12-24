-- | Small HTTP servers on the loopback interface.
module Test.Loopback
  ( Received (..)
  , withServer
  , withTlsServer
  , withGreeting
  , reply
  , closedPort
  , plainAt
  , Identity
  , newIdentity
  , trusting
  ) where

import Control.Concurrent (ThreadId, forkIO, killThread)
import Control.Exception (SomeException, bracket, finally, try)
import Control.Monad (forever, void)
import Crypto.Error (throwCryptoErrorIO)
import qualified Crypto.PubKey.Ed25519 as Ed25519
import qualified Data.ByteArray as BA
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import qualified Data.ByteString.Char8 as BC
import qualified Data.ByteString.Lazy as BL
import Data.Hourglass (Date (..), DateTime (..), Month (..), TimeOfDay (..))
import Data.IORef
import Data.String (fromString)
import Data.X509
import Data.X509.CertificateStore (CertificateStore, makeCertificateStore)
import Network.Socket
import qualified Network.Socket.ByteString as NSB
import qualified Network.TLS as TLS

import Shisan.Fetch (Provider)
import Shisan.Http (Endpoint (..))

-- | A request as it arrived.
data Received = Received
  { requestLine :: ByteString
  , headerLines :: [ByteString]
  , content :: ByteString
  }
  deriving stock (Show)

type Send = ByteString -> IO ()

-- | Serve on a free port; each connection gets one request answered by the
-- handler and is then closed. Returns what was received as well.
withServer :: (Received -> Send -> IO ()) -> (Int -> IORef [Received] -> IO a) -> IO a
withServer handler = serving (\conn -> pure (Just (NSB.recv conn 4096, NSB.sendAll conn, pure ()))) handler

-- | The same behind TLS with this certificate.
withTlsServer :: Identity -> (Received -> Send -> IO ()) -> (Int -> IORef [Received] -> IO a) -> IO a
withTlsServer (certificate, key) = serving $ \conn -> do
  context <- TLS.contextNew conn parameters
  shaken <- try (TLS.handshake context)
  pure $ case shaken of
    Left (_ :: SomeException) -> Nothing
    Right () -> Just (TLS.recvData context, TLS.sendData context . BL.fromStrict, void (try (TLS.bye context) :: IO (Either SomeException ())))
  where
    parameters =
      TLS.defaultParamsServer
        { TLS.serverShared = TLS.defaultShared {TLS.sharedCredentials = TLS.Credentials [(CertificateChain [certificate], PrivKeyEd25519 key)]}
        , TLS.serverSupported = TLS.defaultSupported
        }

-- | A server that speaks first, in no protocol the client knows.
withGreeting :: ByteString -> (Int -> IO a) -> IO a
withGreeting greeting use = serving (\conn -> Nothing <$ NSB.sendAll conn greeting) (\_ _ -> pure ()) (\number _ -> use number)

serving :: (Socket -> IO (Maybe (IO ByteString, Send, IO ()))) -> (Received -> Send -> IO ()) -> (Int -> IORef [Received] -> IO a) -> IO a
serving open handler use = bracket listening close $ \sock -> do
  received <- newIORef []
  children <- newIORef ([] :: [ThreadId])
  acceptor <- forkIO . forever $ do
    (conn, _) <- accept sock
    child <- forkIO (void (try (serve received conn `finally` close conn) :: IO (Either SomeException ())))
    modifyIORef' children (child :)
  number <- socketPort sock
  use (fromIntegral number) received `finally` (killThread acceptor >> readIORef children >>= mapM_ killThread)
  where
    serve received conn =
      open conn >>= mapM_ (\(receive, send, end) -> do
        request <- readRequest receive
        atomicModifyIORef' received (\rs -> (rs <> [request], ()))
        handler request send
        end)

listening :: IO Socket
listening = do
  sock <- socket AF_INET Stream defaultProtocol
  bind sock (SockAddrInet 0 (tupleToHostAddress (127, 0, 0, 1)))
  listen sock 64
  pure sock

readRequest :: IO ByteString -> IO Received
readRequest receive = go BS.empty
  where
    go buffer = case BS.breakSubstring "\r\n\r\n" buffer of
      (top, rest) | not (BS.null rest) -> do
        let ls = filter (not . BS.null) (map (BC.filter (/= '\r')) (BC.lines top))
            size = sum [n | l <- ls, Just v <- [BS.stripPrefix "content-length:" (BC.map lower l)], Just (n, _) <- [BC.readInt (BC.dropWhile (== ' ') v)]]
        Received (BS.concat (take 1 ls)) (drop 1 ls) <$> whole size (BS.drop 4 rest)
      _ -> receive >>= \chunk -> if BS.null chunk then pure (Received buffer [] "") else go (buffer <> chunk)
    whole size have
      | BS.length have >= size = pure have
      | otherwise = receive >>= \chunk -> if BS.null chunk then pure have else whole size (have <> chunk)
    lower c = if c >= 'A' && c <= 'Z' then toEnum (fromEnum c + 32) else c

-- | A complete response.
reply :: Int -> [ByteString] -> ByteString -> ByteString
reply status extra text =
  BS.intercalate "\r\n" (["HTTP/1.1 " <> BC.pack (show status) <> " Status", "Content-Length: " <> BC.pack (show (BS.length text)), "Connection: close"] <> extra <> ["", text])

-- | A port on which nothing listens.
closedPort :: IO Int
closedPort = bracket listening close (fmap fromIntegral . socketPort)

-- | Send every provider's requests to this port, without TLS.
plainAt :: Int -> Provider -> Endpoint
plainAt number _ = Endpoint False "127.0.0.1" number

-- ---------------------------------------------------------------------------
-- Certificates made for one test run

type Identity = (SignedCertificate, Ed25519.SecretKey)

-- | A self-signed certificate for this host name. The key is derived from a
-- constant: it protects nothing but a test server on the loopback interface.
newIdentity :: ByteString -> IO Identity
newIdentity name = do
  key <- throwCryptoErrorIO (Ed25519.secretKey (BS.take 32 (name <> BS.replicate 32 0x5a)))
  let public = Ed25519.toPublic key
      subject = DistinguishedName [([2, 5, 4, 3], fromString (BC.unpack name))]
      algorithm = SignatureALG_IntrinsicHash PubKeyALG_Ed25519
      certificate =
        Certificate
          { certVersion = 2
          , certSerial = 1
          , certSignatureAlg = algorithm
          , certIssuerDN = subject
          , certValidity = (DateTime (Date 2020 January 1) midnight, DateTime (Date 2100 January 1) midnight)
          , certSubjectDN = subject
          , certPubKey = PubKeyEd25519 public
          , certExtensions = Extensions (Just [extensionEncode False (ExtSubjectAltName [AltNameDNS (BC.unpack name)])])
          }
      midnight = TimeOfDay 0 0 0 0
      sign bytes = (BA.convert (Ed25519.sign key public bytes), algorithm, ())
  pure (fst (objectToSignedExact sign certificate), key)

trusting :: [Identity] -> CertificateStore
trusting = makeCertificateStore . map fst
