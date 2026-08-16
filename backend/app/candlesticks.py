"""Candlestick patterns, as explicit rules over OHLC.

Thirty-odd named formations, each a readable predicate rather than a library
call. TA-Lib would have covered most of them, but its definitions are opaque
C and its pattern set was fixed roughly fifteen years ago; when this app says
"hammer" the rule that fired should be inspectable in the same file.

**Every pattern here is a shape, not a signal.** That distinction carries the
whole module. A hammer is a small body with a long lower wick — nothing more.
Whether it means anything depends on where it appears, and the honest way to
answer that is measurement, which is why each pattern is registered with
`baserate.py` and reports its own hit rate on the instrument in front of you.
Given that the base-rate study found no edge in the classic indicator set, the
prior for these should be scepticism until a specific one earns otherwise.

**Context travels with the detection.** Each hit carries the trend it appeared
in, its volume against the 20-day average, and its position in the recent
range. A hammer in an uptrend is a different event from a hammer at the low of
a three-month decline, and the textbook only describes the second one.

One correction to the usual cheat sheets, which commonly list Tweezer Top on
both the bullish and bearish side: a tweezer *top* is bearish (matching highs
under pressure) and the bullish mirror is a tweezer *bottom*. Both are here,
each on its correct side.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date
from typing import Callable, Optional, Sequence

from pydantic import BaseModel

from app.market_data import Bar

BULLISH = "bullish"
BEARISH = "bearish"
NEUTRAL = "neutral"

#: A body at or under this share of the candle's range counts as a doji.
DOJI_BODY = 0.10
#: "Small body" for hammers, stars and spinning tops.
SMALL_BODY = 0.35
#: A shadow this long relative to the body makes a hammer or shooting star.
LONG_SHADOW_RATIO = 2.0
#: Shadow considered negligible, as a share of range.
TINY_SHADOW = 0.12
#: Marubozu: almost all body.
MARUBOZU_BODY = 0.90
#: Tolerance for "equal" highs or lows, as a share of range.
EQUAL_TOLERANCE = 0.10
#: Bars used to judge the prevailing trend into a pattern.
TREND_WINDOW = 10


class CandleContext(BaseModel):
    trend: str  # "uptrend" | "downtrend" | "range"
    volume_x_average: Optional[float] = None
    #: Where the bar sits in the last 60 sessions' range, 0 (low) to 100.
    range_position: Optional[float] = None


class CandleHit(BaseModel):
    key: str
    label: str
    direction: str
    #: How many candles the formation spans.
    candles: int
    index: int
    date: date
    description: str
    context: CandleContext


# -- candle geometry --------------------------------------------------------


@dataclass(frozen=True)
class _C:
    """One candle's derived geometry."""

    bar: Bar

    @property
    def body(self) -> float:
        return abs(self.bar.close - self.bar.open)

    @property
    def span(self) -> float:
        # Guard a zero range: a bar that never moved would divide by zero in
        # every ratio below.
        return max(self.bar.high - self.bar.low, 1e-9)

    @property
    def upper(self) -> float:
        return self.bar.high - max(self.bar.open, self.bar.close)

    @property
    def lower(self) -> float:
        return min(self.bar.open, self.bar.close) - self.bar.low

    @property
    def top(self) -> float:
        return max(self.bar.open, self.bar.close)

    @property
    def bottom(self) -> float:
        return min(self.bar.open, self.bar.close)

    @property
    def bull(self) -> bool:
        return self.bar.close > self.bar.open

    @property
    def bear(self) -> bool:
        return self.bar.close < self.bar.open

    @property
    def mid(self) -> float:
        return (self.bar.open + self.bar.close) / 2

    def body_pct(self) -> float:
        return self.body / self.span

    def is_doji(self) -> bool:
        return self.body_pct() <= DOJI_BODY


def _c(bars: Sequence[Bar], i: int) -> _C:
    return _C(bars[i])


# -- single-candle patterns -------------------------------------------------


def _hammer_shape(c: _C) -> bool:
    """Small body near the top, long lower wick, little or no upper wick."""
    return (
        c.body_pct() <= SMALL_BODY
        and c.lower >= LONG_SHADOW_RATIO * max(c.body, c.span * 0.05)
        and c.upper <= TINY_SHADOW * c.span
    )


def _star_shape(c: _C) -> bool:
    """Small body near the bottom, long upper wick — an inverted hammer."""
    return (
        c.body_pct() <= SMALL_BODY
        and c.upper >= LONG_SHADOW_RATIO * max(c.body, c.span * 0.05)
        and c.lower <= TINY_SHADOW * c.span
    )


def _is_hammer(b, i, trend):  # bullish reversal, needs a decline into it
    return trend == "downtrend" and _hammer_shape(_c(b, i))


def _is_hanging_man(b, i, trend):  # same shape after a rise
    return trend == "uptrend" and _hammer_shape(_c(b, i))


def _is_inverted_hammer(b, i, trend):
    return trend == "downtrend" and _star_shape(_c(b, i))


def _is_shooting_star(b, i, trend):
    return trend == "uptrend" and _star_shape(_c(b, i))


def _is_dragonfly_doji(b, i, trend):
    c = _c(b, i)
    return c.is_doji() and c.lower >= 0.6 * c.span and c.upper <= TINY_SHADOW * c.span


def _is_gravestone_doji(b, i, trend):
    c = _c(b, i)
    return c.is_doji() and c.upper >= 0.6 * c.span and c.lower <= TINY_SHADOW * c.span


def _is_doji(b, i, trend):
    c = _c(b, i)
    return c.is_doji() and not _is_dragonfly_doji(b, i, trend) and not _is_gravestone_doji(b, i, trend)


def _is_marubozu(b, i, trend):
    return _c(b, i).body_pct() >= MARUBOZU_BODY


def _is_spinning_top(b, i, trend):
    c = _c(b, i)
    if c.body_pct() > SMALL_BODY or c.is_doji():
        return False
    # Both wicks meaningful and comparable — indecision, not a hammer.
    return (
        c.upper >= c.body
        and c.lower >= c.body
        and min(c.upper, c.lower) / max(c.upper, c.lower, 1e-9) >= 0.5
    )


def _is_bullish_spinning_top(b, i, trend):
    return _is_spinning_top(b, i, trend) and _c(b, i).bull


def _is_bearish_spinning_top(b, i, trend):
    return _is_spinning_top(b, i, trend) and _c(b, i).bear


# -- two-candle patterns ----------------------------------------------------


def _is_bullish_engulfing(b, i, trend):
    if i < 1:
        return False
    prev, cur = _c(b, i - 1), _c(b, i)
    return prev.bear and cur.bull and cur.bar.close >= prev.bar.open and cur.bar.open <= prev.bar.close


def _is_bearish_engulfing(b, i, trend):
    if i < 1:
        return False
    prev, cur = _c(b, i - 1), _c(b, i)
    return prev.bull and cur.bear and cur.bar.close <= prev.bar.open and cur.bar.open >= prev.bar.close


def _is_bullish_harami(b, i, trend):
    if i < 1:
        return False
    prev, cur = _c(b, i - 1), _c(b, i)
    return (
        prev.bear
        and cur.bull
        and cur.top <= prev.top
        and cur.bottom >= prev.bottom
        and prev.body > cur.body * 1.5
    )


def _is_bearish_harami(b, i, trend):
    if i < 1:
        return False
    prev, cur = _c(b, i - 1), _c(b, i)
    return (
        prev.bull
        and cur.bear
        and cur.top <= prev.top
        and cur.bottom >= prev.bottom
        and prev.body > cur.body * 1.5
    )


def _is_piercing_line(b, i, trend):
    if i < 1:
        return False
    prev, cur = _c(b, i - 1), _c(b, i)
    return (
        prev.bear
        and cur.bull
        and cur.bar.open < prev.bar.low
        and cur.bar.close > prev.mid
        and cur.bar.close < prev.bar.open
    )


def _is_dark_cloud_cover(b, i, trend):
    if i < 1:
        return False
    prev, cur = _c(b, i - 1), _c(b, i)
    return (
        prev.bull
        and cur.bear
        and cur.bar.open > prev.bar.high
        and cur.bar.close < prev.mid
        and cur.bar.close > prev.bar.open
    )


def _is_bullish_kicker(b, i, trend):
    """A gap up from a down candle, with no overlap at all — a regime change."""
    if i < 1:
        return False
    prev, cur = _c(b, i - 1), _c(b, i)
    return prev.bear and cur.bull and cur.bar.open > prev.bar.open and cur.bar.low > prev.bar.high


def _is_bearish_kicker(b, i, trend):
    if i < 1:
        return False
    prev, cur = _c(b, i - 1), _c(b, i)
    return prev.bull and cur.bear and cur.bar.open < prev.bar.open and cur.bar.high < prev.bar.low


def _is_tweezer_bottom(b, i, trend):
    if i < 1:
        return False
    prev, cur = _c(b, i - 1), _c(b, i)
    tolerance = EQUAL_TOLERANCE * max(prev.span, cur.span)
    return prev.bear and cur.bull and abs(prev.bar.low - cur.bar.low) <= tolerance


def _is_tweezer_top(b, i, trend):
    if i < 1:
        return False
    prev, cur = _c(b, i - 1), _c(b, i)
    tolerance = EQUAL_TOLERANCE * max(prev.span, cur.span)
    return prev.bull and cur.bear and abs(prev.bar.high - cur.bar.high) <= tolerance


# -- three-candle patterns --------------------------------------------------


def _star_core(b, i, bullish: bool, require_doji: bool, require_gaps: bool) -> bool:
    """Shared skeleton for morning/evening stars and abandoned babies."""
    if i < 2:
        return False
    first, mid, last = _c(b, i - 2), _c(b, i - 1), _c(b, i)

    if bullish:
        if not (first.bear and last.bull):
            return False
        if last.bar.close <= first.mid:
            return False
        if mid.top >= first.bottom:  # the middle candle must gap down
            return False
        if require_gaps and mid.bar.high >= last.bar.low:
            return False
    else:
        if not (first.bull and last.bear):
            return False
        if last.bar.close >= first.mid:
            return False
        if mid.bottom <= first.top:
            return False
        if require_gaps and mid.bar.low <= last.bar.high:
            return False

    if require_doji:
        return mid.is_doji()
    return mid.body_pct() <= SMALL_BODY


def _is_morning_star(b, i, trend):
    return _star_core(b, i, True, require_doji=False, require_gaps=False)


def _is_evening_star(b, i, trend):
    return _star_core(b, i, False, require_doji=False, require_gaps=False)


def _is_morning_doji_star(b, i, trend):
    return _star_core(b, i, True, require_doji=True, require_gaps=False)


def _is_evening_doji_star(b, i, trend):
    return _star_core(b, i, False, require_doji=True, require_gaps=False)


def _is_bullish_abandoned_baby(b, i, trend):
    return _star_core(b, i, True, require_doji=True, require_gaps=True)


def _is_bearish_abandoned_baby(b, i, trend):
    return _star_core(b, i, False, require_doji=True, require_gaps=True)


def _is_three_white_soldiers(b, i, trend):
    if i < 2:
        return False
    a, m, z = _c(b, i - 2), _c(b, i - 1), _c(b, i)
    return (
        a.bull and m.bull and z.bull
        and m.bar.close > a.bar.close and z.bar.close > m.bar.close
        # Each opens inside the previous body: a march, not three gaps.
        and a.bottom <= m.bar.open <= a.top
        and m.bottom <= z.bar.open <= m.top
        and min(a.body_pct(), m.body_pct(), z.body_pct()) >= 0.5
    )


def _is_three_black_crows(b, i, trend):
    if i < 2:
        return False
    a, m, z = _c(b, i - 2), _c(b, i - 1), _c(b, i)
    return (
        a.bear and m.bear and z.bear
        and m.bar.close < a.bar.close and z.bar.close < m.bar.close
        and a.bottom <= m.bar.open <= a.top
        and m.bottom <= z.bar.open <= m.top
        and min(a.body_pct(), m.body_pct(), z.body_pct()) >= 0.5
    )


def _is_three_inside_up(b, i, trend):
    """A bullish harami confirmed by a third candle closing above it."""
    return i >= 2 and _is_bullish_harami(b, i - 1, trend) and _c(b, i).bar.close > _c(b, i - 1).bar.close


def _is_three_inside_down(b, i, trend):
    return i >= 2 and _is_bearish_harami(b, i - 1, trend) and _c(b, i).bar.close < _c(b, i - 1).bar.close


def _is_three_outside_up(b, i, trend):
    """A bullish engulfing confirmed by a third candle closing higher."""
    return i >= 2 and _is_bullish_engulfing(b, i - 1, trend) and _c(b, i).bar.close > _c(b, i - 1).bar.close


def _is_three_outside_down(b, i, trend):
    return i >= 2 and _is_bearish_engulfing(b, i - 1, trend) and _c(b, i).bar.close < _c(b, i - 1).bar.close


# -- four-candle patterns ---------------------------------------------------


def _is_bullish_three_line_strike(b, i, trend):
    """Three rising candles, then one bearish bar swallowing all of them.

    Counter-intuitively a *continuation* pattern: the fourth candle gives
    back the run and is treated as a shakeout rather than a reversal.
    """
    if i < 3:
        return False
    a, m, z, strike = _c(b, i - 3), _c(b, i - 2), _c(b, i - 1), _c(b, i)
    return (
        a.bull and m.bull and z.bull
        and m.bar.close > a.bar.close and z.bar.close > m.bar.close
        and strike.bear
        and strike.bar.open > z.bar.close
        and strike.bar.close < a.bar.open
    )


def _is_bearish_three_line_strike(b, i, trend):
    if i < 3:
        return False
    a, m, z, strike = _c(b, i - 3), _c(b, i - 2), _c(b, i - 1), _c(b, i)
    return (
        a.bear and m.bear and z.bear
        and m.bar.close < a.bar.close and z.bar.close < m.bar.close
        and strike.bull
        and strike.bar.open < z.bar.close
        and strike.bar.close > a.bar.open
    )


# -- registry ---------------------------------------------------------------


@dataclass(frozen=True)
class CandlePattern:
    key: str
    label: str
    direction: str
    candles: int
    description: str
    #: (bars, index, trend) -> bool
    test: Callable[[Sequence[Bar], int, str], bool]


PATTERNS: tuple[CandlePattern, ...] = (
    # Single
    CandlePattern("hammer", "Hammer", BULLISH, 1, "Small body, long lower wick, after a decline.", _is_hammer),
    CandlePattern("inverted_hammer", "Inverted Hammer", BULLISH, 1, "Small body, long upper wick, after a decline.", _is_inverted_hammer),
    CandlePattern("dragonfly_doji", "Dragonfly Doji", BULLISH, 1, "Open and close at the high, long lower wick.", _is_dragonfly_doji),
    CandlePattern("bullish_spinning_top", "Bullish Spinning Top", NEUTRAL, 1, "Small green body between two wicks — indecision.", _is_bullish_spinning_top),
    CandlePattern("hanging_man", "Hanging Man", BEARISH, 1, "Hammer shape, but after a rise.", _is_hanging_man),
    CandlePattern("shooting_star", "Shooting Star", BEARISH, 1, "Small body, long upper wick, after a rise.", _is_shooting_star),
    CandlePattern("bearish_spinning_top", "Bearish Spinning Top", NEUTRAL, 1, "Small red body between two wicks — indecision.", _is_bearish_spinning_top),
    CandlePattern("gravestone_doji", "Gravestone Doji", BEARISH, 1, "Open and close at the low, long upper wick.", _is_gravestone_doji),
    CandlePattern("doji", "Doji", NEUTRAL, 1, "Open and close all but equal — balance.", _is_doji),
    CandlePattern("marubozu", "Marubozu", NEUTRAL, 1, "All body, no wicks — one side in control throughout.", _is_marubozu),
    # Double
    CandlePattern("bullish_kicker", "Bullish Kicker", BULLISH, 2, "Gap up from a red candle with no overlap.", _is_bullish_kicker),
    CandlePattern("bullish_engulfing", "Bullish Engulfing", BULLISH, 2, "Green body swallowing the previous red one.", _is_bullish_engulfing),
    CandlePattern("bullish_harami", "Bullish Harami", BULLISH, 2, "Small green body inside a large red one.", _is_bullish_harami),
    CandlePattern("piercing_line", "Piercing Line", BULLISH, 2, "Opens below the prior low, closes past its midpoint.", _is_piercing_line),
    CandlePattern("tweezer_bottom", "Tweezer Bottom", BULLISH, 2, "Two matching lows, red then green.", _is_tweezer_bottom),
    CandlePattern("bearish_kicker", "Bearish Kicker", BEARISH, 2, "Gap down from a green candle with no overlap.", _is_bearish_kicker),
    CandlePattern("bearish_engulfing", "Bearish Engulfing", BEARISH, 2, "Red body swallowing the previous green one.", _is_bearish_engulfing),
    CandlePattern("bearish_harami", "Bearish Harami", BEARISH, 2, "Small red body inside a large green one.", _is_bearish_harami),
    CandlePattern("dark_cloud_cover", "Dark Cloud Cover", BEARISH, 2, "Opens above the prior high, closes below its midpoint.", _is_dark_cloud_cover),
    CandlePattern("tweezer_top", "Tweezer Top", BEARISH, 2, "Two matching highs, green then red.", _is_tweezer_top),
    # Triple
    CandlePattern("morning_star", "Morning Star", BULLISH, 3, "Red, a small gapped-down body, then a strong green.", _is_morning_star),
    CandlePattern("morning_doji_star", "Morning Doji Star", BULLISH, 3, "Morning star whose middle candle is a doji.", _is_morning_doji_star),
    CandlePattern("bullish_abandoned_baby", "Bullish Abandoned Baby", BULLISH, 3, "Doji isolated by gaps on both sides, then a green candle.", _is_bullish_abandoned_baby),
    CandlePattern("three_white_soldiers", "Three White Soldiers", BULLISH, 3, "Three strong green candles, each opening inside the last.", _is_three_white_soldiers),
    CandlePattern("evening_star", "Evening Star", BEARISH, 3, "Green, a small gapped-up body, then a strong red.", _is_evening_star),
    CandlePattern("evening_doji_star", "Evening Doji Star", BEARISH, 3, "Evening star whose middle candle is a doji.", _is_evening_doji_star),
    CandlePattern("bearish_abandoned_baby", "Bearish Abandoned Baby", BEARISH, 3, "Doji isolated by gaps on both sides, then a red candle.", _is_bearish_abandoned_baby),
    CandlePattern("three_black_crows", "Three Black Crows", BEARISH, 3, "Three strong red candles, each opening inside the last.", _is_three_black_crows),
    # Confirmations
    CandlePattern("three_inside_up", "Three Inside Up", BULLISH, 3, "Bullish harami confirmed by a higher close.", _is_three_inside_up),
    CandlePattern("three_outside_up", "Three Outside Up", BULLISH, 3, "Bullish engulfing confirmed by a higher close.", _is_three_outside_up),
    CandlePattern("three_inside_down", "Three Inside Down", BEARISH, 3, "Bearish harami confirmed by a lower close.", _is_three_inside_down),
    CandlePattern("three_outside_down", "Three Outside Down", BEARISH, 3, "Bearish engulfing confirmed by a lower close.", _is_three_outside_down),
    # Four
    CandlePattern("bullish_three_line_strike", "Bullish Three Line Strike", BULLISH, 4, "Three green candles, then one red giving it all back.", _is_bullish_three_line_strike),
    CandlePattern("bearish_three_line_strike", "Bearish Three Line Strike", BEARISH, 4, "Three red candles, then one green giving it all back.", _is_bearish_three_line_strike),
)

PATTERNS_BY_KEY = {p.key: p for p in PATTERNS}


# -- context and detection --------------------------------------------------


def trend_at(bars: Sequence[Bar], index: int, window: int = TREND_WINDOW) -> str:
    """Direction into a bar, judged on the closes before it.

    A hammer only means what the books say when a decline preceded it, so the
    trend is measured on bars *before* the pattern, never including it.
    """
    start = max(0, index - window)
    closes = [b.close for b in bars[start:index]]
    if len(closes) < 3:
        return "range"
    change = (closes[-1] - closes[0]) / closes[0] * 100 if closes[0] else 0.0
    if change <= -3:
        return "downtrend"
    if change >= 3:
        return "uptrend"
    return "range"


def _context(bars: Sequence[Bar], index: int, trend: str) -> CandleContext:
    window = bars[max(0, index - 20) : index]
    volumes = [b.volume for b in window if b.volume]
    average = statistics.fmean(volumes) if volumes else None
    ratio = (
        round(bars[index].volume / average, 2)
        if average and average > 0 and bars[index].volume
        else None
    )

    recent = bars[max(0, index - 60) : index + 1]
    high = max(b.high for b in recent)
    low = min(b.low for b in recent)
    position = round((bars[index].close - low) / (high - low) * 100, 1) if high > low else None

    return CandleContext(trend=trend, volume_x_average=ratio, range_position=position)


def detect_at(bars: Sequence[Bar], index: int) -> list[CandleHit]:
    """Every pattern completing on bar `index`."""
    trend = trend_at(bars, index)
    context = _context(bars, index, trend)
    hits: list[CandleHit] = []
    for pattern in PATTERNS:
        try:
            fired = pattern.test(bars, index, trend)
        except (IndexError, ZeroDivisionError):
            fired = False
        if fired:
            hits.append(
                CandleHit(
                    key=pattern.key,
                    label=pattern.label,
                    direction=pattern.direction,
                    candles=pattern.candles,
                    index=index,
                    date=bars[index].date,
                    description=pattern.description,
                    context=context,
                )
            )
    return hits


def scan(bars: Sequence[Bar], since_index: int = 0) -> list[CandleHit]:
    """All pattern completions from `since_index` onward, oldest first."""
    hits: list[CandleHit] = []
    for index in range(max(since_index, 0), len(bars)):
        hits.extend(detect_at(bars, index))
    return hits


def latest(bars: Sequence[Bar], lookback: int = 10) -> list[CandleHit]:
    """Patterns completing in the last `lookback` sessions, newest first."""
    if not bars:
        return []
    start = max(0, len(bars) - lookback)
    return sorted(scan(bars, start), key=lambda h: h.index, reverse=True)
