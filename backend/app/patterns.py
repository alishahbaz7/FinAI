"""Candlestick pattern recognition, computed locally from OHLC bars.

Same principle as indicators.py: a pattern you can trace back to the
geometry that produced it can be argued with, and a vendor's "Hammer
detected" badge cannot. Every match here carries the measurements behind
it — body, shadows, and how they compare to recent volatility.

Three deliberate choices shape this module:

**Context names the pattern, not the shape.** A small body with a long
lower shadow is a Hammer in a downtrend and a Hanging Man in an uptrend —
identical geometry, opposite meaning. Detecting the shape and then naming
it by the trend it interrupts is not an implementation shortcut; it is the
actual rule, and a detector that ignores prior trend will happily report a
"bullish reversal" in the middle of a rally.

**Sizes are measured against recent volatility, never in rupees.** A body
of 5 means something on a 50-rupee stock and nothing on a 5000-rupee one,
so thresholds are fractions of the bar's own range and multiples of ATR.

**A pattern is a hypothesis until the next bar votes.** Each match reports
a trigger level and whether the following bar closed through it, so an
unconfirmed pattern reads as pending rather than as a signal. The pattern
on the most recent bar is always pending — there is no next bar yet.

Thresholds are module constants rather than magic numbers so they can be
argued with; the defaults follow Nison's descriptions and the classic
5%/10%-of-range conventions.
"""

from dataclasses import dataclass, replace
from datetime import date
from typing import Callable, Optional, Sequence

from app.indicators import atr
from app.market_data import Bar

BULLISH = "bullish"
BEARISH = "bearish"
NEUTRAL = "neutral"

REVERSAL = "reversal"
CONTINUATION = "continuation"
INDECISION = "indecision"
CONFIRMATION = "confirmation"

UPTREND = "uptrend"
DOWNTREND = "downtrend"
SIDEWAYS = "sideways"

# --- Geometry thresholds, as fractions of the bar's high-low range ---------
DOJI_BODY = 0.10          # body this small or smaller is "no body" (Q12)
MARUBOZU_BODY = 0.90      # body this large leaves effectively no shadows (Q9)
MARUBOZU_SHADOW = 0.05
SMALL_BODY = 0.35         # "small body" for stars and spinning tops
NEGLIGIBLE_SHADOW = 0.10
LONG_SHADOW = 0.60        # hammer/shooting-star shadow, share of range
SHADOW_TO_BODY = 2.0      # long shadow must be at least this many bodies

# --- Trend context --------------------------------------------------------
TREND_LOOKBACK = 10
# The total move a fitted trend must cover across its window to count as a
# trend at all, as a percentage of price. Below it the run into the pattern
# is flat, and a "reversal" has nothing to reverse.
#
# Expressed as a total rather than a per-bar rate on purpose: a per-bar
# threshold means the same trend reads differently on daily, weekly, and
# monthly bars, because a weekly bar covers five days of drift. Dividing by
# the window makes the test timeframe-independent, which matters because
# build_timeframes runs this over all three.
TREND_MIN_MOVE_PCT = 2.0

# A body smaller than this multiple of ATR is noise, whatever its shape.
MIN_BODY_ATR = 0.25
# A harami's inner candle must be this share of the outer body or less.
# "Smaller" is not enough: a body 95% of the previous one is not a pause.
HARAMI_BODY_SHARE = 0.5
VOLUME_WINDOW = 20
TWEEZER_TOLERANCE = 0.001  # highs/lows within 0.1% count as equal


@dataclass(frozen=True)
class Geometry:
    """One bar reduced to the measurements the patterns are defined in.

    Every ratio is a share of the bar's own range, so the same thresholds
    apply to a 50-rupee stock and a 5000-rupee one.
    """

    bar: Bar

    @property
    def body(self) -> float:
        return abs(self.bar.close - self.bar.open)

    @property
    def span(self) -> float:
        """High minus low. Named `span` because `range` is a builtin."""
        return self.bar.high - self.bar.low

    @property
    def upper_shadow(self) -> float:
        return self.bar.high - max(self.bar.open, self.bar.close)

    @property
    def lower_shadow(self) -> float:
        return min(self.bar.open, self.bar.close) - self.bar.low

    @property
    def body_top(self) -> float:
        return max(self.bar.open, self.bar.close)

    @property
    def body_bottom(self) -> float:
        return min(self.bar.open, self.bar.close)

    @property
    def midpoint(self) -> float:
        """Midpoint of the body — the level Piercing/Dark Cloud measure against."""
        return (self.bar.open + self.bar.close) / 2

    @property
    def is_bullish(self) -> bool:
        return self.bar.close > self.bar.open

    @property
    def is_bearish(self) -> bool:
        return self.bar.close < self.bar.open

    def _share(self, value: float) -> float:
        # A bar that opened, closed, and never moved has no range to divide
        # by. Treat its every ratio as zero rather than raising: a zero-range
        # bar is a real (if rare) print, usually a circuit-locked session.
        return 0.0 if self.span <= 0 else value / self.span

    @property
    def body_share(self) -> float:
        return self._share(self.body)

    @property
    def upper_share(self) -> float:
        return self._share(self.upper_shadow)

    @property
    def lower_share(self) -> float:
        return self._share(self.lower_shadow)

    def shadow_to_body(self, shadow: float) -> float:
        """How many bodies long a shadow is; inf for a bodyless candle."""
        return float("inf") if self.body <= 0 else shadow / self.body


@dataclass(frozen=True)
class PatternMatch:
    """One recognised pattern, with the numbers that recognised it.

    `index` points at the pattern's final bar, so a match is dated by when
    it completed. `confirmed` is None while the verdict is still pending —
    either the pattern sits on the last bar, or its trigger has not yet
    been tested.
    """

    name: str
    kind: str            # reversal | continuation | indecision | confirmation
    direction: str       # bullish | bearish | neutral
    index: int
    date: date
    bars_spanned: int
    detail: str
    context: str         # the prior trend the pattern appeared in
    context_agrees: bool
    trigger: Optional[float] = None
    confirmed: Optional[bool] = None
    volume_ratio: Optional[float] = None
    strength: float = 0.0


# =========================================================================
# Trend context
# =========================================================================


def trend_before(
    bars: Sequence[Bar], index: int, lookback: int = TREND_LOOKBACK
) -> tuple[str, float]:
    """Direction of the run leading *into* `index`, and its steepness.

    Steepness is the least-squares slope through the preceding closes,
    expressed as a percentage of the mean close per bar — so it is
    comparable across stocks at any price level. The pattern's own bars are
    excluded: a three-bar reversal must reverse something that happened
    before it started.
    """
    start = max(0, index - lookback)
    closes = [b.close for b in bars[start:index]]
    if len(closes) < 3:
        return SIDEWAYS, 0.0

    n = len(closes)
    mean_x = (n - 1) / 2
    mean_y = sum(closes) / n
    variance = sum((i - mean_x) ** 2 for i in range(n))
    if variance <= 0 or mean_y <= 0:
        return SIDEWAYS, 0.0
    covariance = sum((i - mean_x) * (closes[i] - mean_y) for i in range(n))
    slope_pct = (covariance / variance) / mean_y * 100

    # Scaled by the window actually available, so a truncated window near the
    # start of a series is not judged more leniently than a full one.
    flat = TREND_MIN_MOVE_PCT / max(n - 1, 1)
    if slope_pct > flat:
        return UPTREND, slope_pct
    if slope_pct < -flat:
        return DOWNTREND, slope_pct
    return SIDEWAYS, slope_pct


def _volume_ratio(bars: Sequence[Bar], index: int, window: int = VOLUME_WINDOW) -> Optional[float]:
    """Pattern-bar volume against its trailing average.

    Reported alongside every match rather than folded into it: volume tells
    you how many people took part, which is worth knowing separately from
    what shape the bar made.
    """
    start = max(0, index - window)
    baseline = [b.volume for b in bars[start:index]]
    if not baseline:
        return None
    average = sum(baseline) / len(baseline)
    if average <= 0:
        return None
    return bars[index].volume / average


def _atr_series(bars: Sequence[Bar], period: int = 14) -> list[Optional[float]]:
    return atr(
        [b.high for b in bars], [b.low for b in bars], [b.close for b in bars], period
    )


def _reference_atr(atr_values: Sequence[Optional[float]], index: int, bars: Sequence[Bar]) -> float:
    """ATR at `index`, falling back to the bar's own range early in a series.

    ATR is undefined for the first 14 bars. Rather than skip pattern
    detection there, fall back to the bar's own span — a weaker yardstick,
    but it keeps the first fortnight of a short history from being blind.
    """
    value = atr_values[index] if index < len(atr_values) else None
    if value is not None and value > 0:
        return value
    span = bars[index].high - bars[index].low
    return span if span > 0 else 1e-9


# =========================================================================
# Single-bar shapes
# =========================================================================


def _is_doji(g: Geometry) -> bool:
    return g.span > 0 and g.body_share <= DOJI_BODY


def _is_marubozu(g: Geometry) -> bool:
    return (
        g.body_share >= MARUBOZU_BODY
        and g.upper_share <= MARUBOZU_SHADOW
        and g.lower_share <= MARUBOZU_SHADOW
    )


def _is_spinning_top(g: Geometry) -> bool:
    """Small body with meaningful shadow on both sides — genuine indecision.

    Distinguished from a hammer by symmetry: a spinning top's shadows are
    comparable, a hammer's are lopsided.
    """
    if g.body_share > SMALL_BODY or _is_doji(g):
        return False
    if g.upper_share < 0.20 or g.lower_share < 0.20:
        return False
    longer = max(g.upper_shadow, g.lower_shadow)
    shorter = min(g.upper_shadow, g.lower_shadow)
    return longer <= 0 or shorter / longer >= 0.4


def _has_hammer_shape(g: Geometry) -> bool:
    """Long lower shadow, small body up near the high, little above it.

    The shape of both the Hammer and the Hanging Man (Q13/Q16 — the course
    gives them the same answer, which is the point).
    """
    return (
        g.lower_share >= LONG_SHADOW
        and g.upper_share <= NEGLIGIBLE_SHADOW
        and g.shadow_to_body(g.lower_shadow) >= SHADOW_TO_BODY
        and not _is_doji(g)
    )


def _has_inverted_shape(g: Geometry) -> bool:
    """Long upper shadow, small body down near the low — Inverted Hammer or
    Shooting Star (Q18/Q20)."""
    return (
        g.upper_share >= LONG_SHADOW
        and g.lower_share <= NEGLIGIBLE_SHADOW
        and g.shadow_to_body(g.upper_shadow) >= SHADOW_TO_BODY
        and not _is_doji(g)
    )


# =========================================================================
# Detectors
#
# Each takes the full bar series and the index of the pattern's final bar,
# and returns a match or None. They are registered in DETECTORS below,
# longest pattern first so that the more specific reading of a set of bars
# is preferred over a shorter one that also fits.
# =========================================================================

Detector = Callable[[Sequence[Bar], int, Sequence[Optional[float]]], Optional[PatternMatch]]


def _match(
    bars: Sequence[Bar],
    index: int,
    *,
    name: str,
    kind: str,
    direction: str,
    bars_spanned: int,
    detail: str,
    trigger: Optional[float],
    strength: float,
) -> PatternMatch:
    """Assemble a match, filling in trend context and volume for every one.

    `context_agrees` is the honest part: a Bearish Engulfing in a downtrend
    is still a Bearish Engulfing, but it has no top to reverse, and the
    caller deserves to know that without having to re-derive it.
    """
    context, slope = trend_before(bars, index - bars_spanned + 1)
    if direction == BULLISH:
        agrees = context == DOWNTREND
    elif direction == BEARISH:
        agrees = context == UPTREND
    else:
        agrees = True

    context_note = {
        UPTREND: f"after a rise of {slope:+.2f}%/bar",
        DOWNTREND: f"after a fall of {slope:+.2f}%/bar",
        SIDEWAYS: "in a flat stretch",
    }[context]

    return PatternMatch(
        name=name,
        kind=kind,
        direction=direction,
        index=index,
        date=bars[index].date,
        bars_spanned=bars_spanned,
        detail=detail,
        context=context_note,
        context_agrees=agrees,
        trigger=trigger,
        volume_ratio=_volume_ratio(bars, index),
        strength=max(0.0, min(1.0, strength)),
    )


# --- Four-bar ------------------------------------------------------------


def _three_line_strike(
    bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]
) -> Optional[PatternMatch]:
    """Three same-colour candles, then one that swallows all three whole.

    Counter-intuitively a *continuation* pattern, not a reversal: the
    engulfing bar is read as one round of profit-taking inside a trend that
    resumes. Listed on the cheat sheet under the direction of the three
    candles, not of the fourth.
    """
    if i < 3:
        return None
    a, b, c, d = (Geometry(bars[i - 3]), Geometry(bars[i - 2]), Geometry(bars[i - 1]), Geometry(bars[i]))

    rising = (
        a.is_bullish and b.is_bullish and c.is_bullish
        and b.bar.close > a.bar.close and c.bar.close > b.bar.close
    )
    if rising and d.is_bearish and d.bar.open > c.bar.close and d.bar.close < a.bar.open:
        return _match(
            bars, i,
            name="Bullish Three Line Strike",
            kind=CONTINUATION,
            direction=BULLISH,
            bars_spanned=4,
            detail=(
                f"Three rising candles to ₹{c.bar.close:,.2f}, then one bar erased all of "
                f"them (opened ₹{d.bar.open:,.2f}, closed ₹{d.bar.close:,.2f} below the "
                f"first open ₹{a.bar.open:,.2f}) — read as profit-taking inside an uptrend."
            ),
            trigger=c.bar.close,
            strength=0.55,
        )

    falling = (
        a.is_bearish and b.is_bearish and c.is_bearish
        and b.bar.close < a.bar.close and c.bar.close < b.bar.close
    )
    if falling and d.is_bullish and d.bar.open < c.bar.close and d.bar.close > a.bar.open:
        return _match(
            bars, i,
            name="Bearish Three Line Strike",
            kind=CONTINUATION,
            direction=BEARISH,
            bars_spanned=4,
            detail=(
                f"Three falling candles to ₹{c.bar.close:,.2f}, then one bar recovered all of "
                f"them (opened ₹{d.bar.open:,.2f}, closed ₹{d.bar.close:,.2f} above the "
                f"first open ₹{a.bar.open:,.2f}) — read as a bounce inside a downtrend."
            ),
            trigger=c.bar.close,
            strength=0.55,
        )
    return None


# --- Three-bar -----------------------------------------------------------


def _abandoned_baby(
    bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]
) -> Optional[PatternMatch]:
    """A doji marooned by gaps on both sides — the rarest of the star family.

    Checked before Morning/Evening Star because it is the stricter reading
    of the same three bars: it demands the middle bar's whole range clear
    both neighbours, shadows included.
    """
    if i < 2:
        return None
    first, middle, last = Geometry(bars[i - 2]), Geometry(bars[i - 1]), Geometry(bars[i])
    if not _is_doji(middle):
        return None

    if (
        first.is_bearish and last.is_bullish
        and middle.bar.high < first.bar.low
        and middle.bar.high < last.bar.low
    ):
        return _match(
            bars, i,
            name="Bullish Abandoned Baby",
            kind=REVERSAL,
            direction=BULLISH,
            bars_spanned=3,
            detail=(
                f"A doji at ₹{middle.bar.close:,.2f} gapped clear below both neighbours "
                f"(its high ₹{middle.bar.high:,.2f} under the prior low ₹{first.bar.low:,.2f} "
                f"and the next low ₹{last.bar.low:,.2f}) — selling exhausted in one session."
            ),
            trigger=first.bar.open,
            strength=0.9,
        )

    if (
        first.is_bullish and last.is_bearish
        and middle.bar.low > first.bar.high
        and middle.bar.low > last.bar.high
    ):
        return _match(
            bars, i,
            name="Bearish Abandoned Baby",
            kind=REVERSAL,
            direction=BEARISH,
            bars_spanned=3,
            detail=(
                f"A doji at ₹{middle.bar.close:,.2f} gapped clear above both neighbours "
                f"(its low ₹{middle.bar.low:,.2f} over the prior high ₹{first.bar.high:,.2f} "
                f"and the next high ₹{last.bar.high:,.2f}) — buying exhausted in one session."
            ),
            trigger=first.bar.open,
            strength=0.9,
        )
    return None


def _star(bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]) -> Optional[PatternMatch]:
    """Morning and Evening Star, and their Doji variants (Q25–Q28).

    Three bars: a decisive candle, a small-bodied pause that holds clear of
    the first body, then a candle back in the opposite direction that
    closes past the first body's midpoint. The middle bar's body — not its
    shadows — must clear the first, which is what separates this from the
    stricter Abandoned Baby above.
    """
    if i < 2:
        return None
    first, middle, last = Geometry(bars[i - 2]), Geometry(bars[i - 1]), Geometry(bars[i])
    reference = _reference_atr(atrs, i, bars)

    if middle.body_share > SMALL_BODY:
        return None
    # The outer candles carry the pattern; a pair of doji-sized ones is noise.
    if first.body < MIN_BODY_ATR * reference or last.body < MIN_BODY_ATR * reference:
        return None

    doji_middle = _is_doji(middle)

    if (
        first.is_bearish and last.is_bullish
        and middle.body_top < first.bar.close
        and last.bar.close > first.midpoint
    ):
        name = "Morning Doji Star" if doji_middle else "Morning Star"
        return _match(
            bars, i,
            name=name,
            kind=REVERSAL,
            direction=BULLISH,
            bars_spanned=3,
            detail=(
                f"Sell-off to ₹{first.bar.close:,.2f}, a {'doji' if doji_middle else 'small-bodied'} "
                f"pause below it, then a close at ₹{last.bar.close:,.2f} back above the first "
                f"body's midpoint ₹{first.midpoint:,.2f}."
            ),
            trigger=first.bar.open,
            strength=0.8 if doji_middle else 0.7,
        )

    if (
        first.is_bullish and last.is_bearish
        and middle.body_bottom > first.bar.close
        and last.bar.close < first.midpoint
    ):
        name = "Evening Doji Star" if doji_middle else "Evening Star"
        return _match(
            bars, i,
            name=name,
            kind=REVERSAL,
            direction=BEARISH,
            bars_spanned=3,
            detail=(
                f"Rally to ₹{first.bar.close:,.2f}, a {'doji' if doji_middle else 'small-bodied'} "
                f"pause above it, then a close at ₹{last.bar.close:,.2f} back below the first "
                f"body's midpoint ₹{first.midpoint:,.2f}."
            ),
            trigger=first.bar.open,
            strength=0.8 if doji_middle else 0.7,
        )
    return None


def _three_soldiers_or_crows(
    bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]
) -> Optional[PatternMatch]:
    """Three White Soldiers / Three Black Crows (Q29, Q30).

    Three full-bodied candles marching the same way, each opening inside
    the previous body and closing beyond it, each finishing near its
    extreme. Classified by context: the course's answer key calls Three
    White Soldiers a bullish *reversal*, which holds when it lifts off a
    downtrend — inside an existing uptrend the same three bars are
    continuation, so that is what gets reported.
    """
    if i < 2:
        return None
    a, b, c = Geometry(bars[i - 2]), Geometry(bars[i - 1]), Geometry(bars[i])
    reference = _reference_atr(atrs, i, bars)
    if any(g.body < MIN_BODY_ATR * reference for g in (a, b, c)):
        return None

    context, _ = trend_before(bars, i - 2)

    if (
        a.is_bullish and b.is_bullish and c.is_bullish
        and b.bar.close > a.bar.close and c.bar.close > b.bar.close
        and a.bar.open < b.bar.open <= a.bar.close
        and b.bar.open < c.bar.open <= b.bar.close
        and b.upper_share <= 0.25 and c.upper_share <= 0.25
    ):
        return _match(
            bars, i,
            name="Three White Soldiers",
            kind=CONTINUATION if context == UPTREND else REVERSAL,
            direction=BULLISH,
            bars_spanned=3,
            detail=(
                f"Three full bullish bodies in a row, ₹{a.bar.open:,.2f} → "
                f"₹{c.bar.close:,.2f} ({(c.bar.close / a.bar.open - 1) * 100:+.1f}%), each "
                f"opening inside the last body and closing near its high."
            ),
            trigger=c.bar.close,
            strength=0.75,
        )

    if (
        a.is_bearish and b.is_bearish and c.is_bearish
        and b.bar.close < a.bar.close and c.bar.close < b.bar.close
        and a.bar.open > b.bar.open >= a.bar.close
        and b.bar.open > c.bar.open >= b.bar.close
        and b.lower_share <= 0.25 and c.lower_share <= 0.25
    ):
        return _match(
            bars, i,
            name="Three Black Crows",
            kind=CONTINUATION if context == DOWNTREND else REVERSAL,
            direction=BEARISH,
            bars_spanned=3,
            detail=(
                f"Three full bearish bodies in a row, ₹{a.bar.open:,.2f} → "
                f"₹{c.bar.close:,.2f} ({(c.bar.close / a.bar.open - 1) * 100:+.1f}%), each "
                f"opening inside the last body and closing near its low."
            ),
            trigger=c.bar.close,
            strength=0.75,
        )
    return None


def _three_inside_or_outside(
    bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]
) -> Optional[PatternMatch]:
    """The cheat sheet's CONFIRMATIONS row.

    Three Inside Up/Down is a Harami whose third bar follows through;
    Three Outside Up/Down is an Engulfing whose third bar follows through.
    Reported as their own patterns because a confirmed two-bar reversal is
    a materially stronger read than an unconfirmed one — which is the whole
    reason that row exists on the sheet.
    """
    if i < 2:
        return None
    a, b, c = Geometry(bars[i - 2]), Geometry(bars[i - 1]), Geometry(bars[i])

    # Same first-candle requirement as the two-bar patterns these confirm:
    # a confirmation of nothing is nothing.
    if a.body < MIN_BODY_ATR * _reference_atr(atrs, i, bars):
        return None

    def small_inside(inner: Geometry) -> bool:
        return inner.body <= HARAMI_BODY_SHARE * a.body

    harami_up = (
        a.is_bearish and b.is_bullish and small_inside(b)
        and b.body_top <= a.bar.open and b.body_bottom >= a.bar.close
    )
    if harami_up and c.is_bullish and c.bar.close > a.bar.open:
        return _match(
            bars, i,
            name="Three Inside Up",
            kind=CONFIRMATION,
            direction=BULLISH,
            bars_spanned=3,
            detail=(
                f"A bullish harami inside ₹{a.bar.close:,.2f}–₹{a.bar.open:,.2f}, then a close "
                f"at ₹{c.bar.close:,.2f} clear above the first candle's open — the harami "
                f"confirmed."
            ),
            trigger=a.bar.open,
            strength=0.8,
        )

    harami_down = (
        a.is_bullish and b.is_bearish and small_inside(b)
        and b.body_top <= a.bar.close and b.body_bottom >= a.bar.open
    )
    if harami_down and c.is_bearish and c.bar.close < a.bar.open:
        return _match(
            bars, i,
            name="Three Inside Down",
            kind=CONFIRMATION,
            direction=BEARISH,
            bars_spanned=3,
            detail=(
                f"A bearish harami inside ₹{a.bar.open:,.2f}–₹{a.bar.close:,.2f}, then a close "
                f"at ₹{c.bar.close:,.2f} clear below the first candle's open — the harami "
                f"confirmed."
            ),
            trigger=a.bar.open,
            strength=0.8,
        )

    engulf_up = (
        a.is_bearish and b.is_bullish
        and b.bar.open <= a.bar.close and b.bar.close >= a.bar.open
    )
    if engulf_up and c.is_bullish and c.bar.close > b.bar.close:
        return _match(
            bars, i,
            name="Three Outside Up",
            kind=CONFIRMATION,
            direction=BULLISH,
            bars_spanned=3,
            detail=(
                f"A bullish engulfing of ₹{a.bar.close:,.2f}–₹{a.bar.open:,.2f}, then a higher "
                f"close at ₹{c.bar.close:,.2f} — the engulfing confirmed."
            ),
            trigger=b.bar.close,
            strength=0.85,
        )

    engulf_down = (
        a.is_bullish and b.is_bearish
        and b.bar.open >= a.bar.close and b.bar.close <= a.bar.open
    )
    if engulf_down and c.is_bearish and c.bar.close < b.bar.close:
        return _match(
            bars, i,
            name="Three Outside Down",
            kind=CONFIRMATION,
            direction=BEARISH,
            bars_spanned=3,
            detail=(
                f"A bearish engulfing of ₹{a.bar.open:,.2f}–₹{a.bar.close:,.2f}, then a lower "
                f"close at ₹{c.bar.close:,.2f} — the engulfing confirmed."
            ),
            trigger=b.bar.close,
            strength=0.85,
        )
    return None


# --- Two-bar -------------------------------------------------------------


def _kicker(bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]) -> Optional[PatternMatch]:
    """A gap straight through the previous open, with no overlap at all.

    The most abrupt two-bar reversal on the sheet: price does not merely
    engulf the prior candle, it refuses to trade in its range. In India
    that usually means an overnight event — results, a policy change, a
    block deal — so the gap itself is the information.
    """
    if i < 1:
        return None
    a, b = Geometry(bars[i - 1]), Geometry(bars[i])

    if a.is_bearish and b.is_bullish and b.bar.open >= a.bar.open and b.bar.low > a.bar.close:
        gap_pct = (b.bar.open / a.bar.open - 1) * 100
        return _match(
            bars, i,
            name="Bullish Kicker",
            kind=REVERSAL,
            direction=BULLISH,
            bars_spanned=2,
            detail=(
                f"Gapped up through the previous open, ₹{a.bar.open:,.2f} → ₹{b.bar.open:,.2f} "
                f"({gap_pct:+.1f}%), and never traded back into the prior body."
            ),
            trigger=b.bar.close,
            strength=0.9,
        )

    if a.is_bullish and b.is_bearish and b.bar.open <= a.bar.open and b.bar.high < a.bar.close:
        gap_pct = (b.bar.open / a.bar.open - 1) * 100
        return _match(
            bars, i,
            name="Bearish Kicker",
            kind=REVERSAL,
            direction=BEARISH,
            bars_spanned=2,
            detail=(
                f"Gapped down through the previous open, ₹{a.bar.open:,.2f} → ₹{b.bar.open:,.2f} "
                f"({gap_pct:+.1f}%), and never traded back into the prior body."
            ),
            trigger=b.bar.close,
            strength=0.9,
        )
    return None


def _engulfing(bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]) -> Optional[PatternMatch]:
    """Bullish/Bearish Engulfing (Q21, Q22): the second body swallows the first."""
    if i < 1:
        return None
    a, b = Geometry(bars[i - 1]), Geometry(bars[i])
    reference = _reference_atr(atrs, i, bars)
    if b.body < MIN_BODY_ATR * reference:
        return None

    if (
        a.is_bearish and b.is_bullish
        and b.bar.open <= a.bar.close and b.bar.close >= a.bar.open
        and b.body > a.body
    ):
        return _match(
            bars, i,
            name="Bullish Engulfing",
            kind=REVERSAL,
            direction=BULLISH,
            bars_spanned=2,
            detail=(
                f"The second candle's body (₹{b.bar.open:,.2f}–₹{b.bar.close:,.2f}) swallows the "
                f"first (₹{a.bar.close:,.2f}–₹{a.bar.open:,.2f}) — {b.body / a.body:.1f}× its size."
            ),
            trigger=b.bar.close,
            strength=min(1.0, 0.55 + 0.15 * (b.body / reference)),
        )

    if (
        a.is_bullish and b.is_bearish
        and b.bar.open >= a.bar.close and b.bar.close <= a.bar.open
        and b.body > a.body
    ):
        return _match(
            bars, i,
            name="Bearish Engulfing",
            kind=REVERSAL,
            direction=BEARISH,
            bars_spanned=2,
            detail=(
                f"The second candle's body (₹{b.bar.open:,.2f}–₹{b.bar.close:,.2f}) swallows the "
                f"first (₹{a.bar.open:,.2f}–₹{a.bar.close:,.2f}) — {b.body / a.body:.1f}× its size."
            ),
            trigger=b.bar.close,
            strength=min(1.0, 0.55 + 0.15 * (b.body / reference)),
        )
    return None


def _harami(bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]) -> Optional[PatternMatch]:
    """Harami (Q23, Q24): a small body wholly inside the previous one.

    The inverse of engulfing — the trend candle is followed by one that
    cannot extend it. Signals a *potential* reversal, i.e. loss of
    momentum, which is why the sheet also lists a confirmation row for it.
    """
    if i < 1:
        return None
    a, b = Geometry(bars[i - 1]), Geometry(bars[i])
    if a.body <= 0:
        return None

    # Both bounds matter. The first candle has to be a real trend candle —
    # two indecisive bars in a row are not a harami, they are a quiet week —
    # and the second has to be genuinely *small*, not merely a shade
    # narrower. Without these, any inside bar qualifies and a random series
    # produces a harami every few sessions, which buries the ones that mean
    # something.
    if a.body < MIN_BODY_ATR * _reference_atr(atrs, i, bars):
        return None
    if b.body > HARAMI_BODY_SHARE * a.body:
        return None

    inside_down_candle = a.is_bearish and b.body_top <= a.bar.open and b.body_bottom >= a.bar.close
    inside_up_candle = a.is_bullish and b.body_top <= a.bar.close and b.body_bottom >= a.bar.open

    if inside_down_candle and b.is_bullish:
        return _match(
            bars, i,
            name="Bullish Harami",
            kind=REVERSAL,
            direction=BULLISH,
            bars_spanned=2,
            detail=(
                f"A small bullish body (₹{b.bar.open:,.2f}–₹{b.bar.close:,.2f}) sits wholly "
                f"inside the prior bearish body — {b.body / a.body:.0%} of its size. Selling "
                f"could not extend; not yet a reversal."
            ),
            trigger=a.bar.open,
            strength=0.45,
        )

    if inside_up_candle and b.is_bearish:
        return _match(
            bars, i,
            name="Bearish Harami",
            kind=REVERSAL,
            direction=BEARISH,
            bars_spanned=2,
            detail=(
                f"A small bearish body (₹{b.bar.open:,.2f}–₹{b.bar.close:,.2f}) sits wholly "
                f"inside the prior bullish body — {b.body / a.body:.0%} of its size. Buying "
                f"could not extend; not yet a reversal."
            ),
            trigger=a.bar.open,
            strength=0.45,
        )
    return None


def _piercing_or_dark_cloud(
    bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]
) -> Optional[PatternMatch]:
    """Piercing Line and Dark Cloud Cover — engulfing's partial cousins.

    The second candle opens beyond the first's close but only recovers past
    its midpoint, not past its open. Weaker than a full engulfing by
    construction, and reported as such.
    """
    if i < 1:
        return None
    a, b = Geometry(bars[i - 1]), Geometry(bars[i])

    if (
        a.is_bearish and b.is_bullish
        and b.bar.open < a.bar.close
        and a.midpoint < b.bar.close < a.bar.open
    ):
        recovered = (b.bar.close - a.bar.close) / a.body if a.body > 0 else 0.0
        return _match(
            bars, i,
            name="Piercing Line",
            kind=REVERSAL,
            direction=BULLISH,
            bars_spanned=2,
            detail=(
                f"Opened below the prior close at ₹{b.bar.open:,.2f}, then closed ₹{b.bar.close:,.2f} "
                f"— back through the midpoint ₹{a.midpoint:,.2f}, recovering {recovered:.0%} of the "
                f"prior body but not all of it."
            ),
            trigger=a.bar.open,
            strength=0.6,
        )

    if (
        a.is_bullish and b.is_bearish
        and b.bar.open > a.bar.close
        and a.bar.open < b.bar.close < a.midpoint
    ):
        given_back = (a.bar.close - b.bar.close) / a.body if a.body > 0 else 0.0
        return _match(
            bars, i,
            name="Dark Cloud Cover",
            kind=REVERSAL,
            direction=BEARISH,
            bars_spanned=2,
            detail=(
                f"Opened above the prior close at ₹{b.bar.open:,.2f}, then closed ₹{b.bar.close:,.2f} "
                f"— back through the midpoint ₹{a.midpoint:,.2f}, giving back {given_back:.0%} of the "
                f"prior body but not all of it."
            ),
            trigger=a.bar.open,
            strength=0.6,
        )
    return None


def _tweezer(bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]) -> Optional[PatternMatch]:
    """Tweezer Top/Bottom: two opposite candles rejecting the same level twice.

    Matched on the extreme rather than the body, because the point is that
    price probed a level on consecutive sessions and failed both times —
    the same logic as support/resistance, compressed into two bars.
    """
    if i < 1:
        return None
    a, b = Geometry(bars[i - 1]), Geometry(bars[i])

    def close_enough(x: float, y: float) -> bool:
        scale = max(abs(x), abs(y), 1e-9)
        return abs(x - y) / scale <= TWEEZER_TOLERANCE

    if a.is_bullish and b.is_bearish and close_enough(a.bar.high, b.bar.high):
        return _match(
            bars, i,
            name="Tweezer Top",
            kind=REVERSAL,
            direction=BEARISH,
            bars_spanned=2,
            detail=(
                f"Two sessions turned back from the same high (₹{a.bar.high:,.2f} then "
                f"₹{b.bar.high:,.2f}), the second closing down — a level rejected twice."
            ),
            trigger=b.bar.low,
            strength=0.5,
        )

    if a.is_bearish and b.is_bullish and close_enough(a.bar.low, b.bar.low):
        return _match(
            bars, i,
            name="Tweezer Bottom",
            kind=REVERSAL,
            direction=BULLISH,
            bars_spanned=2,
            detail=(
                f"Two sessions held the same low (₹{a.bar.low:,.2f} then ₹{b.bar.low:,.2f}), "
                f"the second closing up — a level defended twice."
            ),
            trigger=b.bar.high,
            strength=0.5,
        )
    return None


# --- One-bar -------------------------------------------------------------


def _hammer_family(
    bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]
) -> Optional[PatternMatch]:
    """Hammer / Hanging Man / Inverted Hammer / Shooting Star.

    One shape test per pair; the prior trend picks the name. Q13–Q20 walk
    through exactly this: the geometry answers are identical within each
    pair, and only the market condition differs. A shape appearing in a
    flat stretch is reported under its bullish-context name with
    `context_agrees` false, rather than silently dropped.
    """
    g = Geometry(bars[i])
    context, _ = trend_before(bars, i)

    if _has_hammer_shape(g):
        multiple = g.shadow_to_body(g.lower_shadow)
        geometry = (
            f"Lower shadow ₹{g.lower_shadow:,.2f} is {multiple:.1f}× the body and "
            f"{g.lower_share:.0%} of the bar's range; almost nothing above."
        )
        if context == UPTREND:
            return _match(
                bars, i,
                name="Hanging Man",
                kind=REVERSAL, direction=BEARISH, bars_spanned=1,
                detail=f"{geometry} Appearing after a rise, an intraday collapse that was bought back is a warning, not comfort.",
                trigger=g.bar.low, strength=0.55,
            )
        return _match(
            bars, i,
            name="Hammer",
            kind=REVERSAL, direction=BULLISH, bars_spanned=1,
            detail=f"{geometry} Sellers drove it down and buyers took it back by the close.",
            trigger=g.bar.high, strength=0.65 if context == DOWNTREND else 0.35,
        )

    if _has_inverted_shape(g):
        multiple = g.shadow_to_body(g.upper_shadow)
        geometry = (
            f"Upper shadow ₹{g.upper_shadow:,.2f} is {multiple:.1f}× the body and "
            f"{g.upper_share:.0%} of the bar's range; almost nothing below."
        )
        if context == UPTREND:
            return _match(
                bars, i,
                name="Shooting Star",
                kind=REVERSAL, direction=BEARISH, bars_spanned=1,
                detail=f"{geometry} A rally that was sold into and gave back the whole day.",
                trigger=g.bar.low, strength=0.65,
            )
        return _match(
            bars, i,
            name="Inverted Hammer",
            kind=REVERSAL, direction=BULLISH, bars_spanned=1,
            detail=f"{geometry} Buyers pushed up and lost it, but the attempt itself follows a decline.",
            trigger=g.bar.high, strength=0.5 if context == DOWNTREND else 0.3,
        )
    return None


def _doji_family(bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]) -> Optional[PatternMatch]:
    """Doji, Dragonfly, Gravestone (Q11, Q12).

    A plain Doji is indecision and nothing more — direction NEUTRAL, which
    is the honest answer. Dragonfly and Gravestone are doji with all their
    range on one side, so they carry a direction the way a hammer does.
    """
    g = Geometry(bars[i])
    if not _is_doji(g):
        return None
    context, _ = trend_before(bars, i)

    if g.lower_share >= LONG_SHADOW and g.upper_share <= NEGLIGIBLE_SHADOW:
        return _match(
            bars, i,
            name="Dragonfly Doji",
            kind=REVERSAL, direction=BULLISH, bars_spanned=1,
            detail=(
                f"Opened and closed at ₹{g.bar.close:,.2f} after trading down to "
                f"₹{g.bar.low:,.2f} — the entire session's range ({g.lower_share:.0%} of it) "
                f"was below the close and every bit was recovered."
            ),
            trigger=g.bar.high, strength=0.6 if context == DOWNTREND else 0.35,
        )

    if g.upper_share >= LONG_SHADOW and g.lower_share <= NEGLIGIBLE_SHADOW:
        return _match(
            bars, i,
            name="Gravestone Doji",
            kind=REVERSAL, direction=BEARISH, bars_spanned=1,
            detail=(
                f"Opened and closed at ₹{g.bar.close:,.2f} after trading up to "
                f"₹{g.bar.high:,.2f} — the whole advance ({g.upper_share:.0%} of the range) "
                f"was given back before the bell."
            ),
            trigger=g.bar.low, strength=0.6 if context == UPTREND else 0.35,
        )

    return _match(
        bars, i,
        name="Doji",
        kind=INDECISION, direction=NEUTRAL, bars_spanned=1,
        detail=(
            f"Open and close effectively equal at ₹{g.bar.close:,.2f} ({g.body_share:.0%} of the "
            f"bar's range) after a ₹{g.span:,.2f} swing — buyers and sellers finished level."
        ),
        trigger=None, strength=0.3,
    )


def _marubozu(bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]) -> Optional[PatternMatch]:
    """Marubozu (Q9, Q10): body only, no shadows worth the name.

    One direction owned the entire session — it opened at one extreme and
    closed at the other. A continuation read, not a reversal: nothing about
    it suggests a turn.
    """
    g = Geometry(bars[i])
    if not _is_marubozu(g):
        return None
    reference = _reference_atr(atrs, i, bars)
    if g.body < MIN_BODY_ATR * reference:
        return None

    bullish = g.is_bullish
    move = (g.bar.close / g.bar.open - 1) * 100
    return _match(
        bars, i,
        name="Bullish Marubozu" if bullish else "Bearish Marubozu",
        kind=CONTINUATION,
        direction=BULLISH if bullish else BEARISH,
        bars_spanned=1,
        detail=(
            f"Body is {g.body_share:.0%} of the range with no shadows to speak of: opened "
            f"₹{g.bar.open:,.2f}, closed ₹{g.bar.close:,.2f} ({move:+.1f}%) — "
            f"{'buyers' if bullish else 'sellers'} held the session end to end "
            f"({g.body / reference:.1f}× ATR)."
        ),
        trigger=g.bar.close,
        strength=min(1.0, 0.5 + 0.2 * (g.body / reference)),
    )


def _spinning_top(bars: Sequence[Bar], i: int, atrs: Sequence[Optional[float]]) -> Optional[PatternMatch]:
    """Spinning Top: small body, comparable shadows both sides.

    Cousin of the doji — a wide day that settled nowhere. Neutral by
    construction; the cheat sheet does list bullish and bearish variants by
    body colour, which is recorded in the detail but not dressed up as a
    direction.
    """
    g = Geometry(bars[i])
    if not _is_spinning_top(g):
        return None
    colour = "bullish" if g.is_bullish else "bearish" if g.is_bearish else "flat"
    return _match(
        bars, i,
        name="Spinning Top",
        kind=INDECISION, direction=NEUTRAL, bars_spanned=1,
        detail=(
            f"A {colour}-bodied candle worth only {g.body_share:.0%} of a ₹{g.span:,.2f} range, "
            f"with shadows {g.upper_share:.0%} above and {g.lower_share:.0%} below — a wide "
            f"session that settled nowhere."
        ),
        trigger=None, strength=0.3,
    )


# Longest patterns first: four bars beat three, three beat two, two beat
# one. The first detector to match a bar owns it, so the most specific
# reading of a stretch of bars wins over a shorter one that also fits.
DETECTORS: tuple[Detector, ...] = (
    _three_line_strike,
    _abandoned_baby,
    _three_inside_or_outside,
    _star,
    _three_soldiers_or_crows,
    _kicker,
    _engulfing,
    _piercing_or_dark_cloud,
    _harami,
    _tweezer,
    _hammer_family,
    _doji_family,
    _marubozu,
    _spinning_top,
)


# =========================================================================
# Confirmation and entry point
# =========================================================================


def _confirm(bars: Sequence[Bar], match: PatternMatch) -> PatternMatch:
    """Did the bar after the pattern close through its trigger?

    A candlestick is a statement about who won one session, and the next
    session is the earliest test of whether that mattered. Left as None
    when there is no next bar — the newest pattern is always pending, and
    saying so is more useful than treating it as a signal.
    """
    if match.trigger is None or match.index + 1 >= len(bars):
        return match
    following = bars[match.index + 1].close
    if match.direction == BULLISH:
        confirmed = following > match.trigger
    elif match.direction == BEARISH:
        confirmed = following < match.trigger
    else:
        return match
    return replace(match, confirmed=confirmed)


def detect(
    bars: Sequence[Bar],
    *,
    lookback: Optional[int] = 90,
    atr_period: int = 14,
) -> list[PatternMatch]:
    """Every pattern in the last `lookback` bars, newest first.

    Scanning is bar-by-bar with the detectors tried longest-first, so each
    bar contributes at most one pattern and a three-bar reading is never
    shadowed by the two-bar one inside it. Trend context and ATR are always
    computed from the *full* series, so narrowing the lookback changes what
    is reported, never how it was measured.
    """
    if not bars:
        return []

    atrs = _atr_series(bars, atr_period)
    start = 0 if lookback is None else max(0, len(bars) - lookback)

    found: list[PatternMatch] = []
    for i in range(start, len(bars)):
        for detector in DETECTORS:
            match = detector(bars, i, atrs)
            if match is not None:
                found.append(_confirm(bars, match))
                break

    return list(reversed(found))


def summarize(matches: Sequence[PatternMatch], recent: Optional[int] = None) -> str:
    """A sentence about the patterns found, or an honest silence.

    Counts confirmation separately from direction, because "three bullish
    patterns, none confirmed" and "three bullish patterns, all confirmed"
    are different situations that a single bullish/bearish tally would
    report identically.

    Describes the whole set it is given by default. Summarising a subset
    while the caller displays a different subset produces two numbers on
    one screen that disagree for no visible reason; `recent` is there for
    a caller that genuinely wants a shorter window and will say so.
    """
    if not matches:
        return "No recognised candlestick patterns in this window."

    window = list(matches if recent is None else matches[:recent])
    bullish = [m for m in window if m.direction == BULLISH]
    bearish = [m for m in window if m.direction == BEARISH]
    neutral = [m for m in window if m.direction == NEUTRAL]
    confirmed = [m for m in window if m.confirmed is True]
    pending = [m for m in window if m.confirmed is None]
    contested = [m for m in window if not m.context_agrees and m.direction != NEUTRAL]

    split = f"{len(bullish)} bullish, {len(bearish)} bearish"
    if neutral:
        split += f", {len(neutral)} neutral"
    parts = [f"{len(window)} pattern{'s' if len(window) != 1 else ''} found: {split}."]
    if confirmed:
        parts.append(f"{len(confirmed)} saw the next session close through its trigger.")
    if pending:
        parts.append(f"{len(pending)} still unconfirmed.")
    if contested:
        parts.append(
            f"{len(contested)} appeared without the prior trend a reversal needs — "
            "the shape is there, the setup is not."
        )
    return " ".join(parts)
