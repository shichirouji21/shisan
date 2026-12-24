-- | The accounting core: what was read about each coin, what it adds up to,
-- and what is missing. Everything here is a calculation over immutable data.
module Shisan.Report
  ( -- * What an adapter reads
    Position (..)
  , Part (..)
  , Reward (..)
  , counted
  , rewarded
  , unread
    -- * Marks and problems
  , Mark (..)
  , Problem (..)
  , problemText
    -- * One coin
  , Figure (..)
  , Holding (..)
  , holding
  , Price (..)
  , Row (..)
    -- * The whole report
  , View (..)
  , Total (..)
  , Gap (..)
  , total
  , contribution
  , inView
  , exitStatus
  ) where

import Data.List (nub)
import Data.List.NonEmpty (NonEmpty (..))
import qualified Data.List.NonEmpty as NE
import Data.Set (Set)
import qualified Data.Set as Set
import Data.Text (Text)
import Data.Time (UTCTime)

import Shisan.Fetch (Failure, Provider, failureText, providerName)

-- | What an adapter found for one address. The parts are disjoint: each base
-- unit the address owns is in exactly one of them. The reward is a remark on
-- the holding, never a further part of it.
data Position a = Position
  { parts :: ![Part a]
  , reward :: !(Reward a)
  , notes :: ![Text]
  }
  deriving stock (Eq, Show, Functor)

data Part a
  = Counted !(Set Mark) !a
  | -- | A part that the adapter is responsible for and could not establish.
    Missing !Problem
  deriving stock (Eq, Show, Functor)

data Reward a
  = Reward !(Set Mark) !a
  | RewardUnknown !Problem
  | -- | The position carries no staking reward by its nature.
    NotApplicable
  deriving stock (Eq, Show, Functor)

counted :: a -> Part a
counted = Counted Set.empty

rewarded :: a -> Reward a
rewarded = Reward Set.empty

-- | Nothing about the position could be read.
unread :: Problem -> Position a
unread p = Position [Missing p] (RewardUnknown p) []

-- | Why a figure needs a second look. Each has a sign in the table and a line
-- in the legend.
data Mark
  = -- | Computed from the configured @staked_principal@.
    FromPrincipal
  | -- | Assumes that a partial withdrawal took principal first.
    PrincipalFirst
  | -- | Includes an amount that may turn out lower.
    UpperBound
  | -- | Priced with an old quote.
    StaleQuote
  deriving stock (Eq, Ord, Show, Enum, Bounded)

-- | Why a figure is unavailable. The texts are written in this program; none
-- comes from a provider or from the configuration.
data Problem
  = Failed !Provider !Failure
  | -- | A position form that is not supported or not recognised.
    Unrecognised !Text
  | -- | @staked_principal@ is missing or does not fit the position.
    Principal !Text
  | -- | The market source has no usable price.
    NoPrice !Text
  | -- | No exchange rate; it affects every row alike.
    NoRate !Failure
  deriving stock (Eq, Ord, Show)

problemText :: Problem -> Text
problemText p = case p of
  Failed source failure -> providerName source <> " " <> failureText failure
  Unrecognised t -> t
  Principal t -> t
  NoPrice t -> t
  NoRate failure -> "no exchange rate: the Frankfurter service " <> failureText failure

-- | A known quantity or value, with the marks it carries.
data Figure = Figure
  { marks :: !(Set Mark)
  , amount :: !Rational
  }
  deriving stock (Eq, Show)

data Holding
  = Whole !Figure
  | -- | The sum of the parts that were read, and what is missing.
    Partial !Figure !(NonEmpty Problem)
  | Unknown !(NonEmpty Problem)
  deriving stock (Eq, Show)

-- | Add up the parts. The sum is whole only if no part is missing. When
-- nothing but zeros could be read beside a missing part there is no partial
-- figure to show, since a zero would be mistaken for an empty holding.
holding :: [Part Rational] -> Holding
holding ps = case NE.nonEmpty (nub [p | Missing p <- ps]) of
  Nothing -> Whole known
  Just problems
    | amount known > 0 -> Partial known problems
    | otherwise -> Unknown problems
  where
    known = Figure (Set.unions [m | Counted m _ <- ps]) (sum [a | Counted _ a <- ps])

-- | The price of one coin in the currency of the report.
data Price = Price
  { priceMarks :: !(Set Mark)
  , unitPrice :: !Rational
  , quotedAt :: !UTCTime
  }
  deriving stock (Eq, Show)

data Row = Row
  { ticker :: !Text
  , held :: !Holding
  , earned :: !(Reward Rational)
  , price :: !(Either Problem Price)
  , remarks :: ![Text]
  }
  deriving stock (Eq, Show)

data View = Portfolio | Rewards
  deriving stock (Eq, Show, Enum, Bounded)

data Total = Total
  { known :: !(Maybe Figure)
    -- ^ the sum of the known values; 'Nothing' when no value is known
  , gaps :: ![Gap]
  }
  deriving stock (Eq, Show)

-- | A reason why the total is incomplete, and the coin it concerns; a gap
-- without a coin concerns every row.
data Gap = Gap !(Maybe Text) !Problem
  deriving stock (Eq, Show)

-- | Whether the view has a line for the row.
inView :: View -> Row -> Bool
inView Portfolio _ = True
inView Rewards row = earned row /= NotApplicable

-- | The value a row adds to the total of the view, and what keeps that value
-- from being complete.
contribution :: View -> Row -> (Maybe Figure, [Problem])
contribution view row
  | not (inView view row) = (Nothing, [])
  | otherwise = (valued =<< quantity, missing <> either pure (const []) (price row))
  where
    (quantity, missing) = case view of
      Portfolio -> case held row of
        Whole f -> (Just f, [])
        Partial f ps -> (Just f, NE.toList ps)
        Unknown ps -> (Nothing, NE.toList ps)
      Rewards -> case earned row of
        Reward m a -> (Just (Figure m a), [])
        RewardUnknown p -> (Nothing, [p])
        NotApplicable -> (Nothing, [])
    valued f = case price row of
      Right p -> Just (Figure (marks f <> priceMarks p) (amount f * unitPrice p))
      Left _ -> Nothing

-- | The total of a view. It is complete exactly when it has no gaps.
total :: View -> [Row] -> Total
total view rows = Total sumOfKnown (nub (concatMap rowGaps rows))
  where
    values = [f | row <- rows, Just f <- [fst (contribution view row)]]
    sumOfKnown = case values of
      [] | any (inView view) rows -> Nothing
      _ -> Just (Figure (Set.unions (map marks values)) (sum (map amount values)))
    rowGaps row = [Gap (concerned row p) p | p <- snd (contribution view row)]
    concerned row p = case p of
      NoRate _ -> Nothing
      _ -> Just (ticker row)

-- | 0 for a complete total, 3 for an incomplete one.
exitStatus :: Total -> Int
exitStatus t = if null (gaps t) then 0 else 3
