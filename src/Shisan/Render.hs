-- | The report as text: a calculation from the report, the width available
-- and the style. Nothing here measures a terminal or writes anything.
module Shisan.Render
  ( Style (..)
  , Report (..)
  , render
  ) where

import Data.List (nub, transpose)
import Data.List.NonEmpty (toList)
import Data.Maybe (catMaybes)
import Data.Set (Set)
import qualified Data.Set as Set
import Data.Text (Text)
import qualified Data.Text as T
import Data.Time (UTCTime, defaultTimeLocale, formatTime, utctDay)

import Shisan.Cli (Currency, currencyCode, minorUnits, usd)
import Shisan.Decimal
import Shisan.Market (Rate (..))
import Shisan.Report

data Style = Style
  { colour :: !Bool
  , width :: !(Maybe Int)
    -- ^ columns of the terminal; 'Nothing' when the output is not one
  }
  deriving stock (Eq, Show)

data Report = Report
  { view :: !View
  , currency :: !Currency
  , rows :: ![Row]
  , rate :: !(Maybe Rate)
    -- ^ the exchange rate that was used, if one was needed and known
  }
  deriving stock (Eq, Show)

-- ---------------------------------------------------------------------------
-- Styled text

data Ink = Plain | Header | Strong | Alarm | Faint
  deriving stock (Eq, Show)

data Span = Span !Ink !Text

type Line = [Span]

spanWidth :: Line -> Int
spanWidth spans = sum [T.length t | Span _ t <- spans]

paint :: Bool -> Line -> Text
paint coloured spans = T.concat [if coloured then escape ink t else t | Span ink t <- spans]
  where
    escape ink t = case code ink of
      Nothing -> t
      Just c -> "\ESC[" <> c <> "m" <> t <> "\ESC[0m"
    code ink = case ink of
      Plain -> Nothing
      Header -> Just "1;32"
      Strong -> Just "1"
      Alarm -> Just "1;33"
      Faint -> Just "2"

plain, faint :: Text -> Line
plain t = [Span Plain t]
faint t = [Span Faint t]

-- ---------------------------------------------------------------------------
-- Figures

-- | A table cell: what is written, and the marks after it. Marks have their
-- own place so that they do not push the digits out of line.
data Cell = Cell !Line !Text

sign :: Mark -> Text
sign m = case m of
  FromPrincipal -> "*"
  PrincipalFirst -> "†"
  UpperBound -> "‡"
  StaleQuote -> "~"

legend :: Mark -> Text
legend m =
  sign m <> " " <> case m of
    FromPrincipal -> "computed from your staked_principal; it is only as right as that figure"
    PrincipalFirst -> "counts a partial unstake as principal first; set staked_principal if you have withdrawn rewards"
    UpperBound -> "includes a pending exit at its highest possible amount"
    StaleQuote -> "uses a price quote that is more than an hour old"

signs :: Set Mark -> Text
signs = T.concat . map sign . Set.toAscList

figureCell :: (Rational -> Text) -> Figure -> Cell
figureCell write f = Cell (plain (write (amount f))) (signs (marks f))

unavailable, notApplicable :: Cell
unavailable = Cell [Span Alarm "unavailable"] ""
notApplicable = Cell (faint "n/a") ""

partly :: Cell -> Cell
partly (Cell t m) = Cell (t <> [Span Alarm " partial"]) m

quantityCell, rewardCell, priceCell :: Row -> Cell
quantityCell row = case held row of
  Whole f -> figureCell showAmount f
  Partial f _ -> partly (figureCell showAmount f)
  Unknown _ -> unavailable
rewardCell row = case earned row of
  Reward m a -> figureCell showAmount (Figure m a)
  RewardUnknown _ -> unavailable
  NotApplicable -> notApplicable
priceCell row = case price row of
  Right p -> figureCell showPrice (Figure (priceMarks p) (unitPrice p))
  Left _ -> unavailable

valueCell :: Report -> Row -> Cell
valueCell report row = case contribution (view report) row of
  (Just f, []) -> figureCell money f
  (Just f, _) -> partly (figureCell money f)
  (Nothing, _) -> unavailable
  where
    money = showMoney (minorUnits (currency report))

-- ---------------------------------------------------------------------------
-- Layout

data Column = Column !Text !(Row -> Cell)

-- | The columns after the coin. In both views the values, and with them the
-- total, stand in the column after 'merged' others.
columns :: Report -> [Column]
columns report = case view report of
  Portfolio -> [Column "amount" quantityCell, unit, value, Column "reward" rewardCell]
  Rewards -> [Column "reward" rewardCell, unit, value]
  where
    code = currencyCode (currency report)
    unit = Column ("price " <> code) priceCell
    value = Column ("value " <> code) (valueCell report)

-- | How many columns the label of the total spans.
merged :: Int
merged = 3

render :: Style -> Report -> Text
render style report
  | null shown = "No configured coin has a staking reward to report.\n"
  | otherwise = T.unlines (map (paint (colour style)) (body <> [[]] <> below report shown sums))
  where
    shown = filter (inView (view report)) (rows report)
    sums = total (view report) (rows report)
    table = tabular report shown sums
    body = case width style of
      Just w | maximum (map spanWidth table) > w -> stacked report shown sums
      _ -> table

totalSpans :: Report -> Total -> (Line, Line)
totalSpans report sums = (label, figure)
  where
    label = Span Strong "total" : [Span Alarm " INCOMPLETE" | not (null (gaps sums))]
    figure = case known sums of
      Nothing -> [Span Alarm "unavailable"]
      Just f -> [Span Strong (showMoney (minorUnits (currency report)) (amount f) <> signs (marks f))]

-- | The table with borders. The label of the total spans the columns before
-- the values.
tabular :: Report -> [Row] -> Total -> [Line]
tabular report shown sums =
  [ rule "╭" "╮" (const "┬")
  , bordered (zipWith3 pad sides widths [[Span Header h] | h <- headings])
  , rule "├" "┤" (const "┼")
  ]
    <> [bordered (zipWith3 pad sides widths cells) | cells <- body]
    <> [ rule "├" "┤" (\i -> if i < merged then "┴" else "┼")
       , bordered (pad L labelWidth label : pad R (widths !! merged) figure : [pad R w [] | w <- drop (merged + 1) widths])
       , rule "╰" "╯" (\i -> if i < merged then "─" else "┴")
       ]
  where
    cols = columns report
    sides = L : repeat R
    headings = "coin" : [h | Column h _ <- cols]
    (label, figure) = totalSpans report sums
    -- the marks of a column share one width, so that its digits line up
    body = transpose ([[Span Strong (ticker row)] | row <- shown] : [aligned [cell row | row <- shown] | Column _ cell <- cols])
    aligned cells =
      let room = maximum (map (\(Cell _ m) -> T.length m) cells)
      in [t <> plain (T.justifyLeft room ' ' m) | Cell t m <- cells]
    natural = [maximum (T.length h : map spanWidth column) | (h, column) <- zip headings (transpose body)]
    widths = widen [if i == merged then max w (spanWidth figure) else w | (i, w) <- zip [0 ..] natural]
    -- the label needs the room of the columns it spans
    widen ws =
      let short = spanWidth label - spanned ws
      in if short > 0 then case ws of w : rest -> (w + short) : rest; [] -> [] else ws
    spanned ws = sum (take merged ws) + 3 * (merged - 1)
    labelWidth = spanned widths
    -- a horizontal line; @joint i@ is the sign after the i-th column
    rule left right joint =
      faint (left <> T.concat (zipWith (<>) [T.replicate (w + 2) "─" | w <- widths] (map joint [1 .. length cols] <> [right])))
    bordered cells = faint "│" <> concat [plain " " <> c <> plain " " <> faint "│" | c <- cells]

data Side = L | R

pad :: Side -> Int -> Line -> Line
pad side w spans = case side of
  L -> spans <> fill
  R -> fill <> spans
  where
    fill = plain (T.replicate (w - spanWidth spans) " ")

-- | For a terminal that is too narrow for the table: one block for each coin
-- and the total at the end.
stacked :: Report -> [Row] -> Total -> [Line]
stacked report shown sums =
  concat [[Span Strong (ticker row)] : [field h (cell row) | Column h cell <- cols] | row <- shown]
    <> [label, plain "  " <> figure <> plain (" " <> currencyCode (currency report))]
  where
    cols = columns report
    (label, figure) = totalSpans report sums
    room = maximum [T.length h | Column h _ <- cols]
    field h (Cell t m) = faint ("  " <> T.justifyLeft room ' ' h <> "  ") <> t <> plain m

-- ---------------------------------------------------------------------------
-- Below the table

-- | One line for each gap and each remark, the legend of the marks in use,
-- and where the prices and the rate come from.
below :: Report -> [Row] -> Total -> [Line]
below report shown sums =
  [Span Alarm "! " : plain (about t <> problemText p) | Gap t p <- gaps sums]
    <> [plain ("- " <> t) | t <- nub (otherProblems <> concatMap remarked shown)]
    <> [plain (legend m) | m <- Set.toAscList used]
    <> catMaybes [faint . quoteTimes <$> times, faint . rateLine <$> rate report]
    <> [faint "Powered by CoinPaprika" | Just _ <- [times]]
  where
    about = maybe "" (<> ": ")
    remarked row = [ticker row <> ": " <> t | Just t <- map (noteIn (view report)) (remarks row)]
    -- in the portfolio view an unknown reward is explained without being a gap
    otherProblems =
      [ ticker row <> " reward: " <> problemText p
      | view report == Portfolio
      , row <- shown
      , RewardUnknown p <- [earned row]
      , p `notElem` heldProblems row
      ]
    heldProblems row = case held row of
      Whole _ -> []
      Partial _ ps -> toList ps
      Unknown ps -> toList ps
    used = Set.unions (concatMap rowMarks shown)
    rowMarks row =
      [either (const Set.empty) priceMarks (price row)]
        <> [m | Reward m _ <- [earned row]]
        <> case (view report, held row) of
          (Portfolio, Whole f) -> [marks f]
          (Portfolio, Partial f _) -> [marks f]
          _ -> []
    times = case [quotedAt p | row <- shown, Right p <- [price row]] of
      [] -> Nothing
      ts -> Just (minimum ts, maximum ts)
    rateLine r =
      "1 " <> currencyCode usd <> " = " <> showPrice (rateValue r) <> " " <> currencyCode (currency report)
        <> ", ECB reference rate of " <> T.pack (show (rateDay r)) <> " via Frankfurter"

quoteTimes :: (UTCTime, UTCTime) -> Text
quoteTimes (oldest, newest)
  | minute oldest == minute newest = "Prices of " <> minute oldest <> " UTC"
  | utctDay oldest == utctDay newest = "Prices of " <> minute oldest <> " to " <> T.takeEnd 5 (minute newest) <> " UTC"
  | otherwise = "Prices of " <> minute oldest <> " to " <> minute newest <> " UTC"
  where
    minute = T.pack . formatTime defaultTimeLocale "%Y-%m-%d %H:%M"
