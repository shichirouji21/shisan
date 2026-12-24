-- | Running the fetches at the same time under one time limit.
module Shisan.Gather (gather) where

import Control.Concurrent (forkIO, newEmptyMVar, putMVar, takeMVar)
import Control.Exception (SomeException, evaluate, throwIO, try)
import Control.Monad (zipWithM)
import Data.Foldable (for_, traverse_)
import Data.IORef (atomicWriteIORef, newIORef, readIORef)
import System.Timeout (timeout)

-- | Run the lanes side by side and the jobs of a lane one after another, and
-- return what was finished when every lane is done or the time is up. A job
-- without a result has 'Nothing'.
--
-- The limit holds even for a job that cannot be interrupted, such as a name
-- lookup inside the system library: nobody waits for its thread, only for its
-- result. An exception in a job is thrown here, in the caller's thread.
gather :: Int -> [[IO a]] -> IO [[Maybe a]]
gather micros lanes = do
  slots <- traverse (traverse (const (newIORef Nothing))) lanes
  finished <- zipWithM start lanes slots
  _ <- timeout (max 0 micros) (traverse_ takeMVar finished)
  traverse (traverse (\slot -> readIORef slot >>= traverse (either throwIO pure))) slots
  where
    start jobs refs = do
      done <- newEmptyMVar
      _ <- forkIO $ do
        for_ (zip jobs refs) $ \(job, ref) -> do
          result <- try (job >>= evaluate)
          atomicWriteIORef ref (Just (result :: Either SomeException _))
        putMVar done ()
      pure done
