-- | The one place that talks to the network: HTTPS to a fixed list of hosts,
-- with a time limit and a size limit for each exchange.
--
-- Certificates are always verified against a bundle that the program reads
-- itself. Redirects are not followed and proxies from the environment are
-- ignored, so an address goes to the listed host and nowhere else.
module Shisan.Http
  ( Endpoint (..)
  , endpoint
  , Limits (..)
  , defaultLimits
  , certificateFiles
  , loadCertificates
  , newFetch
  , userAgent
  ) where

import Control.Exception (IOException, SomeAsyncException, SomeException, fromException, throwIO, try)
import Data.Aeson (encode)
import Data.ByteString (ByteString)
import qualified Data.ByteString as BS
import qualified Data.ByteString.Builder as B
import qualified Data.ByteString.Char8 as BC
import qualified Data.ByteString.Lazy as BL
import qualified Data.CaseInsensitive as CI
import qualified Data.Text as T
import qualified Data.Text.Encoding as TE
import Data.X509.CertificateStore (CertificateStore, listCertificates, readCertificateStore)
import Network.Connection (TLSSettings (..))
import Network.Connection.Internal (ConnectionContext (ConnectionContext))
import qualified Network.HTTP.Client as H
import qualified Network.HTTP.Client.TLS as HT
import Network.HTTP.Types (encodePathSegments, renderSimpleQuery, statusCode)
import Network.TLS (defaultSupported)
import System.Timeout (timeout)

import Shisan.Fetch
import Shisan.Version (versionText)

data Endpoint = Endpoint
  { tls :: !Bool
  , host :: !String
  , port :: !Int
  }
  deriving stock (Eq, Show)

-- | The host of each provider.
endpoint :: Provider -> Endpoint
endpoint p = Endpoint True name 443
  where
    name = case p of
      Mempool -> "mempool.space"
      CosmosHub -> "cosmos-rest.publicnode.com"
      Koios -> "api.koios.rest"
      SolanaRpc -> "api.mainnet.solana.com"
      Nodely -> "mainnet-api.4160.nodely.dev"
      EthereumRpc -> "ethereum-rpc.publicnode.com"
      PolkadotRpc -> "asset-hub-polkadot-rpc.n.dwellir.com"
      CoinPaprika -> "api.coinpaprika.com"
      Frankfurter -> "api.frankfurter.dev"

data Limits = Limits
  { exchangeMicros :: !Int
    -- ^ for a whole exchange, the body included
  , bodyBytes :: !Int
  }

-- | Fourteen seconds, so that a second attempt still fits into the time limit
-- of a run, and four megabytes.
defaultLimits :: Limits
defaultLimits = Limits 14_000_000 4_194_304

-- | Where a CA bundle is looked for: the file named by @SSL_CERT_FILE@, and
-- only that one when it is set; otherwise the usual system files.
certificateFiles :: Maybe String -> [FilePath]
certificateFiles fromEnvironment = case fromEnvironment of
  Just file | not (null file) -> [file]
  _ ->
    [ "/etc/ssl/cert.pem"
    , "/etc/ssl/certs/ca-certificates.crt"
    , "/etc/pki/tls/certs/ca-bundle.crt"
    ]

-- | The first file that yields certificates.
loadCertificates :: [FilePath] -> IO (Maybe CertificateStore)
loadCertificates files = case files of
  [] -> pure Nothing
  file : rest -> do
    loaded <- try (readCertificateStore file)
    case loaded of
      Right (Just store) | not (null (listCertificates store)) -> pure (Just store)
      Right _ -> loadCertificates rest
      Left (_ :: IOException) -> loadCertificates rest

userAgent :: ByteString
userAgent = "shisan/" <> TE.encodeUtf8 versionText

-- | A function that performs requests over shared connections. Without
-- certificates every request to a TLS endpoint fails before connecting.
newFetch :: Limits -> (Provider -> Endpoint) -> Maybe CertificateStore -> IO (Fetch IO)
newFetch limits endpointOf certificates = do
  manager <- H.newManager (H.managerSetProxy H.noProxy settings)
  pure (exchange manager)
  where
    settings = case certificates of
      Just store -> HT.mkManagerSettingsContext (Just (ConnectionContext store)) (TLSSettingsSimple False False False defaultSupported) Nothing
      Nothing -> H.defaultManagerSettings

    exchange manager request
      | tls target, Nothing <- certificates = pure (Left NoCertificates)
      | otherwise = do
          result <- timeout (exchangeMicros limits) (trySync (H.withResponse (prepared target request) manager receive))
          pure $ case result of
            Nothing -> Left TimedOut
            Just (Left e) -> Left (classify e)
            Just (Right r) -> r
      where
        target = endpointOf (provider request)

    prepared target request =
      H.defaultRequest
        { H.secure = tls target
        , H.host = BC.pack (host target)
        , H.port = port target
        , H.method = maybe "GET" (const "POST") (payload request)
        , H.path = BL.toStrict (B.toLazyByteString (encodePathSegments (path request)))
        , H.queryString = renderSimpleQuery True [(TE.encodeUtf8 k, TE.encodeUtf8 v) | (k, v) <- query request]
        , H.requestHeaders =
            [("User-Agent", userAgent), ("Accept", "application/json")]
              <> [("Content-Type", "application/json") | Just _ <- [payload request]]
              <> [(CI.mk (TE.encodeUtf8 k), TE.encodeUtf8 v) | (k, v) <- headers request]
        , H.requestBody = maybe mempty (H.RequestBodyLBS . encode) (payload request)
        , H.redirectCount = 0
        , H.cookieJar = Nothing
        , H.responseTimeout = H.responseTimeoutNone
        }

    receive response = go [] 0
      where
        go chunks size = do
          chunk <- H.brRead (H.responseBody response)
          let size' = size + BS.length chunk
          if BS.null chunk
            then
              pure . Right $
                Response
                  { status = statusCode (H.responseStatus response)
                  , responseHeaders = [(T.toLower (TE.decodeLatin1 (CI.original k)), TE.decodeLatin1 v) | (k, v) <- H.responseHeaders response]
                  , body = BS.concat (reverse chunks)
                  }
            else if size' > bodyBytes limits then pure (Left TooLarge) else go (chunk : chunks) size'

-- | The class of an exception. Its text is never used: it holds the request.
classify :: SomeException -> Failure
classify e = case fromException e of
  Just (H.HttpExceptionRequest _ H.ResponseTimeout) -> TimedOut
  Just (H.HttpExceptionRequest _ H.ConnectionTimeout) -> TimedOut
  _ -> Unreachable

-- | Catch what the action throws itself. An exception sent from outside, such
-- as the time limit or an interrupt, passes.
trySync :: IO a -> IO (Either SomeException a)
trySync action = do
  result <- try action
  case result of
    Left e | Just (_ :: SomeAsyncException) <- fromException e -> throwIO e
    _ -> pure result
