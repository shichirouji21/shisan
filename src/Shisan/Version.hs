-- | The version, taken from the Cabal file.
module Shisan.Version (versionText) where

import Data.Text (Text)
import qualified Data.Text as T
import Data.Version (showVersion)

import Paths_shisan (version)

versionText :: Text
versionText = T.pack (showVersion version)
