-- | What the program asks of the network, as data: the providers, a request,
-- an answer, and the ways an exchange can fail. The function that performs a
-- request is an argument of everything that needs one, so every adapter runs
-- against constructed answers in the tests.
module Shisan.Fetch
  ( Provider (..)
  , providerName
  , Request (..)
  , get
  , post
  , Response (..)
  , header
  , Failure (..)
  , failureText
  , Fetch
  , retrying
    -- * Reading an answer
  , Reading
  , ask
  , succeeded
  , json
  , askJson
  , malformed
  , decodeResult
  , Call (..)
  , askRpc
  , askRpcs
  ) where

import Control.Monad ((>=>))
import Control.Monad.Trans.Class (lift)
import Control.Monad.Trans.Except (ExceptT, except, throwE)
import Data.Aeson (Object, Value, eitherDecodeStrict, object, toJSON, withArray, withObject, (.:), (.=))
import Data.Aeson.Types (Parser, explicitParseField, parseEither)
import qualified Data.Aeson.KeyMap as KM
import Data.ByteString (ByteString)
import Data.Foldable (toList)
import Data.List (sort, sortOn)
import Data.Text (Text)
import qualified Data.Text as T

data Provider
  = Mempool
  | CosmosHub
  | Koios
  | SolanaRpc
  | Nodely
  | EthereumRpc
  | PolkadotRpc
  | CoinPaprika
  | Frankfurter
  deriving stock (Eq, Ord, Show, Enum, Bounded)

providerName :: Provider -> Text
providerName p = case p of
  Mempool -> "mempool.space"
  CosmosHub -> "PublicNode (Cosmos Hub)"
  Koios -> "Koios"
  SolanaRpc -> "Solana public RPC"
  Nodely -> "Nodely (Algorand)"
  EthereumRpc -> "PublicNode (Ethereum)"
  PolkadotRpc -> "Dwellir (Polkadot Asset Hub)"
  CoinPaprika -> "CoinPaprika"
  Frankfurter -> "Frankfurter"

-- | A read-only request. Without a body it is a GET; with one it is a POST of
-- that JSON, which is how JSON-RPC and Koios take their queries. It has no
-- 'Show' instance because it can hold a configured address.
data Request = Request
  { provider :: !Provider
  , path :: ![Text]
  , query :: ![(Text, Text)]
  , headers :: ![(Text, Text)]
  , payload :: !(Maybe Value)
  }
  deriving stock (Eq, Ord)

get :: Provider -> [Text] -> [(Text, Text)] -> Request
get p segments q = Request p segments q [] Nothing

post :: Provider -> [Text] -> Value -> Request
post p segments v = Request p segments [] [] (Just v)

data Response = Response
  { status :: !Int
  , responseHeaders :: ![(Text, Text)]
    -- ^ names in lower case
  , body :: !ByteString
  }

header :: Text -> Response -> Maybe Text
header name = lookup name . responseHeaders

data Failure
  = TimedOut
  | -- | Name resolution, connection or TLS failure, or a broken exchange.
    Unreachable
  | RateLimited
  | -- | Any other status than the ones the caller understands.
    BadStatus !Int
  | -- | An error answer inside a successful HTTP exchange.
    ErrorAnswer
  | -- | Not the shape, unit or identity that was asked for.
    Malformed
  | TooLarge
  | -- | This machine has no usable certificate bundle.
    NoCertificates
  | -- | The run's overall deadline passed first.
    OutOfTime
  deriving stock (Eq, Ord, Show)

-- | The class of the failure and what to do next.
failureText :: Failure -> Text
failureText f = case f of
  TimedOut -> "did not answer in time; try again"
  Unreachable -> "could not be reached; check the connection and try again"
  RateLimited -> "is limiting requests; wait a few minutes and try again"
  BadStatus n -> "answered with HTTP status " <> T.pack (show n) <> "; try again later"
  ErrorAnswer -> "answered with an error; try again later"
  Malformed -> "sent an answer this version does not understand; try again later or look for a newer version"
  TooLarge -> "sent more data than expected; try again later"
  NoCertificates -> "was not contacted: no trusted certificates found; set SSL_CERT_FILE to a CA bundle"
  OutOfTime -> "had not answered when the time limit of the run passed; try again"

type Fetch m = Request -> m (Either Failure Response)

-- | Repeat an exchange once when it timed out or broke. An answer, whatever
-- it says, is never asked for again.
retrying :: Monad m => Fetch m -> Fetch m
retrying fetch request = fetch request >>= \r -> case r of
  Left TimedOut -> fetch request
  Left Unreachable -> fetch request
  _ -> pure r

-- | Steps that stop at the first failure.
type Reading m = ExceptT Failure m

ask :: Monad m => Fetch m -> Request -> Reading m Response
ask fetch request = lift (fetch request) >>= except

-- | The body of a successful answer.
succeeded :: Response -> Either Failure ByteString
succeeded r = case status r of
  200 -> Right (body r)
  429 -> Left RateLimited
  n -> Left (BadStatus n)

-- | Decode JSON strictly: what the parser does not accept is malformed, and
-- the parser's own message, which can quote the answer, is dropped.
json :: (Value -> Parser a) -> ByteString -> Either Failure a
json parser = either (const (Left Malformed)) Right . (eitherDecodeStrict >=> parseEither parser)

askJson :: Monad m => Fetch m -> Request -> (Value -> Parser a) -> Reading m a
askJson fetch request parser = ask fetch request >>= except . (succeeded >=> json parser)

malformed :: Monad m => Reading m a
malformed = throwE Malformed

-- | A JSON-RPC 2.0 call.
data Call = Call {method :: !Text, params :: ![Value]}

askRpc :: Monad m => Fetch m -> Provider -> [Text] -> Call -> (Value -> Parser a) -> Reading m a
askRpc fetch p segments call parser =
  askJson fetch (post p segments (rpcBody 1 call)) only >>= except >>= except . decodeResult parser
  where
    only = withObject "JSON-RPC answer" $ \o -> rpcAnswer o >>= \(i, r) -> if i == 1 then pure r else fail "another call's answer"

-- | Several calls in one request. The answers are matched by their
-- identifiers, since their order is not promised; each call has exactly one.
-- An error answer to one call leaves the others usable.
askRpcs :: Monad m => Fetch m -> Provider -> [Text] -> [Call] -> Reading m [Either Failure Value]
askRpcs fetch p segments calls = do
  answers <- askJson fetch (post p segments (toJSON (zipWith rpcBody [1 ..] calls))) $
    withArray "JSON-RPC answers" (traverse (withObject "JSON-RPC answer" rpcAnswer) . toList)
  if sort (map fst answers) == [1 .. length calls]
    then pure (map snd (sortOn fst answers))
    else malformed

rpcBody :: Int -> Call -> Value
rpcBody i call = object ["jsonrpc" .= ("2.0" :: Text), "id" .= i, "method" .= method call, "params" .= params call]

-- | The identifier and the result of an answer. An error object is an error
-- answer even though it arrived with HTTP status 200.
rpcAnswer :: Object -> Parser (Int, Either Failure Value)
rpcAnswer o = (,) <$> o .: "id" <*> if KM.member "error" o then pure (Left ErrorAnswer) else Right <$> explicitParseField pure o "result"

-- | Decode the result of one call.
decodeResult :: (Value -> Parser a) -> Value -> Either Failure a
decodeResult parser = either (const (Left Malformed)) Right . parseEither parser
