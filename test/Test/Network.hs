-- | A network made of constructed answers.
module Test.Network
  ( Network
  , answer
  , ok
  , instead
  , at
  , recorded
  , rpc
  , rpcs
  , failingCall
  ) where

import Control.Monad.Trans.State.Strict (State, modify, runState)
import Data.Aeson (ToJSON (toJSON), Value (..), decodeStrict, encode, object, (.=))
import qualified Data.Aeson.KeyMap as KM
import Data.ByteString (ByteString)
import qualified Data.ByteString.Lazy as BL
import Data.Foldable (toList)
import Data.Text (Text)

import Shisan.Fetch

type Network = Request -> Either Failure Response

answer :: Int -> ByteString -> Either Failure Response
answer code content = Right (Response code [("x-cosmos-block-height", "34000001")] content)

ok :: ToJSON a => a -> Either Failure Response
ok = answer 200 . BL.toStrict . encode

-- | The network with some requests answered differently.
instead :: Network -> [(Request -> Bool, Either Failure Response)] -> Network
instead network changes request = case [r | (matches, r) <- changes, matches request] of
  r : _ -> r
  [] -> network request

-- | Requests whose path ends like this.
at :: Provider -> [Text] -> Request -> Bool
at p end request = provider request == p && reverse end == take (length end) (reverse (path request))

-- | Run an adapter on a network; also return its requests in order.
recorded :: Network -> (Fetch (State [Request]) -> State [Request] a) -> (a, [Request])
recorded network action = reverse <$> runState (action fetch) []
  where
    fetch request = network request <$ modify (request :)

-- | Answer JSON-RPC calls, one or a batch, by method and parameters. A batch
-- is answered in reverse, since no order is promised.
rpc :: (Text -> [Value] -> Either Value Value) -> Network
rpc respond = rpcs (\calls -> reverse [(i, respond m ps) | (i, m, ps) <- calls])

-- | Let one call of every batch be answered with an error.
failingCall :: Int -> Network -> Network
failingCall k network request = case (payload request, network request) of
  (Just (Array _), Right r) | Just (Array answers) <- decodeStrict (body r) -> ok (map broken (toList answers))
  (_, r) -> r
  where
    broken v = case v of
      Object o | KM.lookup "id" o == Just (toJSON k) -> Object (KM.insert "error" (String "PROVIDER-TEXT") (KM.delete "result" o))
      _ -> v

-- | The same with the whole batch in view: numbered answers for the numbered
-- calls.
rpcs :: ([(Value, Text, [Value])] -> [(Value, Either Value Value)]) -> Network
rpcs respond request = case payload request of
  Just (Array calls) -> ok (map reply (respond (map parsed (toList calls))))
  Just call -> ok (map reply (respond [parsed call]) !! 0)
  Nothing -> answer 404 "PROVIDER-TEXT"
  where
    parsed v = case v of
      Object o
        | Just (String "2.0") <- KM.lookup "jsonrpc" o
        , Just i <- KM.lookup "id" o
        , Just (String m) <- KM.lookup "method" o
        , Just (Array ps) <- KM.lookup "params" o ->
            (i, m, toList ps)
      _ -> error "not a JSON-RPC call"
    reply (i, r) = object (["jsonrpc" .= ("2.0" :: Text), "id" .= i] <> [either ("error" .=) ("result" .=) r])
