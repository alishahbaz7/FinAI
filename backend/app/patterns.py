"""Chart patterns as explicit rules over swing pivots.

Three tiers, built bottom-up, because the layering is what keeps this
falsifiable:

1. **Pivots** — swing highs and lows from an ATR-scaled ZigZag.
2. **Patterns** — double tops/bottoms, head and shoulders, triangles and
   wedges, each a stated rule over a pivot sequence.
3. **Regime** — trend or range, and how volatile, since almost every pattern's
   behaviour is conditional on it.

**The threshold is ATR-scaled, not a fixed percentage.** A 3% swing is noise
in a ₹40 smallcap and a major reversal in HDFCBANK. A fixed threshold silently
finds hundreds of patterns in one and none in the other, which looks like a
difference in the stocks and is really a bug in the tool.

**Every pattern reports which pivots formed it.** When this says "ascending
triangle" you can click through to the five points and the rule that fired.
A pattern detector you cannot audit is indistinguishable from one that is
wrong, and chart patterns attract enough credulity already.

A deliberate omission: nothing here emits a recommendation. The base-rate
engine measured twelve classic setups across five major symbols and found
essentially no edge, so a detector that said "bullish — buy" would be
asserting something the evidence in this same codebase contradicts. These
report geometry. What it is worth is a separate question, answered by
`baserate.py`.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date
from typing import Literal, Optional, Sequence

from pydantic import BaseModel

from app.indicators import atr
from app.market_data import Bar

#: Swing threshold as a multiple of ATR. Below ~1.5 the ZigZag chases noise;
#: above ~4 it only sees multi-month structure.
DEFAULT_ATR_MULTIPLE = 2.0
#: Tolerance for calling two pivots "equal" (a double top's two peaks),
#: again in ATR units rather than percent.
LEVEL_TOLERANCE_ATR = 0.75
#: Patterns need room; below this there aren't enough swings to form one.
MIN_BARS = 60
#: A triangle's closing range must be at most this fraction of its opening
#: range. Converging is the whole definition; without the test, any two
#: swings that happen to lean toward each other qualify.
CONVERGENCE_RATIO = 0.7

#: Which description wins when two patterns cover the same swings. Equal
#: extremes are a far more specific claim than "these edges converge", so a
#: double bottom outranks the descending triangle that shares its pivots, and
#: a head and shoulders outranks the double top inside it.
SPECIFICITY = {
    "head_and_shoulders": 3,
    "inverse_head_and_shoulders": 3,
    "double_top": 2,
    "double_bottom": 2,
    "ascending_triangle": 1,
    "descending_triangle": 1,
    "symmetrical_triangle": 1,
}

PivotKind = Literal["high", "low"]


class Pivot(BaseModel):
    index: int
    date: date
    price: float
    kind: PivotKind


class Pattern(BaseModel):
    key: str
    label: str
    #: "bullish" / "bearish" describe the pattern's textbook implication, not
    #: a prediction and explicitly not advice — see the module docstring.
    direction: str
    description: str
    confidence: float
    start_date: date
    end_date: date
    pivots: list[Pivot]
    #: The level whose break would confirm the pattern.
    trigger_level: Optional[float] = None
    #: The level whose break would invalidate it. A pattern that cannot be
    #: proven wrong is not a pattern.
    invalidation_level: Optional[float] = None


class Regime(BaseModel):
    trend: str  # "uptrend" | "downtrend" | "range"
    strength: float  # 0..1, from regression fit quality
    volatility: str  # "quiet" | "normal" | "elevated"
    atr_pct: float
    note: str


class PatternReport(BaseModel):
    symbol: str
    as_of: date
    regime: Regime
    pivots: list[Pivot]
    patterns: list[Pattern]
    note: str


# -- tier 1: pivots ---------------------------------------------------------


def _atr_series(bars: Sequence[Bar], period: int = 14) -> list[Optional[float]]:
    return atr(
        [b.high for b in bars], [b.low for b in bars], [b.close for b in bars], period
    )


def find_pivots(
    bars: Sequence[Bar], atr_multiple: float = DEFAULT_ATR_MULTIPLE
) -> list[Pivot]:
    """Swing highs and lows via an ATR-scaled ZigZag.

    Walks forward tracking the running extreme, and commits a pivot only once
    price has retraced by the threshold. Committing on the retrace rather than
    at the extreme is what stops the same swing being re-labelled on every new
    bar.
    """
    if len(bars) < 3:
        return []

    atrs = _atr_series(bars)
    fallback = statistics.fmean(
        [b.high - b.low for b in bars[: min(len(bars), 20)]] or [1.0]
    )

    def threshold(i: int) -> float:
        value = atrs[i] if i < len(atrs) and atrs[i] is not None else None
        return (value or fallback) * atr_multiple

    pivots: list[Pivot] = []
    direction: Optional[PivotKind] = None
    extreme_index = 0
    extreme_price = bars[0].close

    for i in range(1, len(bars)):
        bar = bars[i]
        limit = threshold(i)

        if direction != "high" and bar.high >= extreme_price + limit:
            # A low is confirmed: price has risen far enough from it.
            if direction == "low" or direction is None:
                pivots.append(
                    Pivot(
                        index=extreme_index,
                        date=bars[extreme_index].date,
                        price=round(bars[extreme_index].low, 2),
                        kind="low",
                    )
                )
            direction = "high"
            extreme_index, extreme_price = i, bar.high
        elif direction != "low" and bar.low <= extreme_price - limit:
            if direction == "high" or direction is None:
                pivots.append(
                    Pivot(
                        index=extreme_index,
                        date=bars[extreme_index].date,
                        price=round(bars[extreme_index].high, 2),
                        kind="high",
                    )
                )
            direction = "low"
            extreme_index, extreme_price = i, bar.low
        elif direction == "high" and bar.high > extreme_price:
            extreme_index, extreme_price = i, bar.high
        elif direction == "low" and bar.low < extreme_price:
            extreme_index, extreme_price = i, bar.low

    # Alternate strictly; a run of same-kind pivots means the walk above
    # tracked an extension, and only the outermost one is a real turn.
    cleaned: list[Pivot] = []
    for pivot in pivots:
        if cleaned and cleaned[-1].kind == pivot.kind:
            better = (
                pivot.price > cleaned[-1].price
                if pivot.kind == "high"
                else pivot.price < cleaned[-1].price
            )
            if better:
                cleaned[-1] = pivot
            continue
        cleaned.append(pivot)
    return cleaned


# -- tier 3: regime ---------------------------------------------------------


def classify_regime(bars: Sequence[Bar]) -> Regime:
    """Trend or range, and how volatile — the context every pattern needs."""
    window = list(bars[-120:]) if len(bars) >= 120 else list(bars)
    closes = [b.close for b in window]
    n = len(closes)

    mean_x = (n - 1) / 2
    mean_y = statistics.fmean(closes)
    sxy = sum((i - mean_x) * (y - mean_y) for i, y in enumerate(closes))
    sxx = sum((i - mean_x) ** 2 for i in range(n)) or 1.0
    slope = sxy / sxx
    intercept = mean_y - slope * mean_x

    ss_res = sum((y - (slope * i + intercept)) ** 2 for i, y in enumerate(closes))
    ss_tot = sum((y - mean_y) ** 2 for y in closes) or 1.0
    r_squared = max(0.0, 1 - ss_res / ss_tot)

    total_move = slope * (n - 1) / (closes[0] or 1) * 100

    if r_squared >= 0.5 and abs(total_move) >= 5:
        trend = "uptrend" if slope > 0 else "downtrend"
    else:
        trend = "range"

    atrs = [a for a in _atr_series(bars) if a is not None]
    latest_atr = atrs[-1] if atrs else 0.0
    atr_pct = latest_atr / closes[-1] * 100 if closes[-1] else 0.0
    if atrs:
        rank = sum(1 for a in atrs if a <= latest_atr) / len(atrs)
    else:
        rank = 0.5
    volatility = "quiet" if rank < 0.33 else "elevated" if rank > 0.67 else "normal"

    note = (
        f"{trend.capitalize()} over the last {n} sessions "
        f"(fit {r_squared:.2f}, move {total_move:+.1f}%), {volatility} volatility "
        f"at {atr_pct:.1f}% ATR."
    )
    return Regime(
        trend=trend,
        strength=round(r_squared, 2),
        volatility=volatility,
        atr_pct=round(atr_pct, 2),
        note=note,
    )


# -- tier 2: patterns -------------------------------------------------------


def _tolerance(bars: Sequence[Bar]) -> float:
    atrs = [a for a in _atr_series(bars) if a is not None]
    latest = atrs[-1] if atrs else (bars[-1].close * 0.02 if bars else 1.0)
    return latest * LEVEL_TOLERANCE_ATR


def _similar(a: float, b: float, tolerance: float) -> bool:
    return abs(a - b) <= tolerance


def _double(bars: Sequence[Bar], pivots: list[Pivot], tolerance: float) -> list[Pattern]:
    """Two comparable extremes separated by a counter-swing."""
    found: list[Pattern] = []
    for i in range(len(pivots) - 2):
        first, middle, second = pivots[i], pivots[i + 1], pivots[i + 2]
        if first.kind != second.kind or middle.kind == first.kind:
            continue
        if not _similar(first.price, second.price, tolerance):
            continue

        depth = abs(middle.price - (first.price + second.price) / 2)
        if depth < tolerance:
            continue  # the counter-swing is too shallow to be structure

        top = first.kind == "high"
        found.append(
            Pattern(
                key="double_top" if top else "double_bottom",
                label="Double top" if top else "Double bottom",
                direction="bearish" if top else "bullish",
                description=(
                    f"Two {'highs' if top else 'lows'} within a tolerance of each other "
                    f"({first.price:,.2f} and {second.price:,.2f}) around a "
                    f"{'trough' if top else 'peak'} at {middle.price:,.2f}."
                ),
                confidence=round(
                    min(0.9, 0.5 + (1 - abs(first.price - second.price) / (tolerance or 1)) * 0.4),
                    2,
                ),
                start_date=first.date,
                end_date=second.date,
                pivots=[first, middle, second],
                trigger_level=middle.price,
                invalidation_level=max(first.price, second.price)
                if top
                else min(first.price, second.price),
            )
        )
    return found


def _head_and_shoulders(
    bars: Sequence[Bar], pivots: list[Pivot], tolerance: float
) -> list[Pattern]:
    """Three extremes, the middle one dominant, shoulders roughly level."""
    found: list[Pattern] = []
    for i in range(len(pivots) - 4):
        window = pivots[i : i + 5]
        left, trough1, head, trough2, right = window
        if left.kind != head.kind or trough1.kind == head.kind:
            continue

        top = head.kind == "high"
        if top:
            if not (head.price > left.price and head.price > right.price):
                continue
        else:
            if not (head.price < left.price and head.price < right.price):
                continue

        if not _similar(left.price, right.price, tolerance * 1.5):
            continue
        if not _similar(trough1.price, trough2.price, tolerance * 2):
            continue

        neckline = (trough1.price + trough2.price) / 2
        found.append(
            Pattern(
                key="head_and_shoulders" if top else "inverse_head_and_shoulders",
                label="Head and shoulders" if top else "Inverse head and shoulders",
                direction="bearish" if top else "bullish",
                description=(
                    f"Shoulders at {left.price:,.2f} and {right.price:,.2f} around a "
                    f"{'head' if top else 'low'} at {head.price:,.2f}; "
                    f"neckline near {neckline:,.2f}."
                ),
                confidence=round(
                    min(0.85, 0.45 + (1 - abs(left.price - right.price) / (tolerance * 1.5 or 1)) * 0.4),
                    2,
                ),
                start_date=left.date,
                end_date=right.date,
                pivots=list(window),
                trigger_level=round(neckline, 2),
                invalidation_level=head.price,
            )
        )
    return found


def _triangles(bars: Sequence[Bar], pivots: list[Pivot], tolerance: float) -> list[Pattern]:
    """Converging or flat-edged ranges over the last four pivots."""
    found: list[Pattern] = []
    for i in range(len(pivots) - 3):
        window = pivots[i : i + 4]
        highs = [p for p in window if p.kind == "high"]
        lows = [p for p in window if p.kind == "low"]
        if len(highs) < 2 or len(lows) < 2:
            continue

        high_flat = _similar(highs[0].price, highs[1].price, tolerance)
        low_flat = _similar(lows[0].price, lows[1].price, tolerance)
        highs_falling = highs[1].price < highs[0].price - tolerance
        lows_rising = lows[1].price > lows[0].price + tolerance

        # A triangle is *convergence*, not merely one edge moving. Without
        # this the sliding window fires on almost every swing pair: a random
        # walk produced 62 "patterns" before it was added.
        opening_range = abs(highs[0].price - lows[0].price)
        closing_range = abs(highs[1].price - lows[1].price)
        if opening_range <= 0 or closing_range > opening_range * CONVERGENCE_RATIO:
            continue

        if high_flat and lows_rising:
            key, label, direction = "ascending_triangle", "Ascending triangle", "bullish"
            trigger, invalidation = highs[1].price, lows[1].price
        elif low_flat and highs_falling:
            key, label, direction = "descending_triangle", "Descending triangle", "bearish"
            trigger, invalidation = lows[1].price, highs[1].price
        elif highs_falling and lows_rising:
            key, label, direction = "symmetrical_triangle", "Symmetrical triangle", "neutral"
            trigger, invalidation = highs[1].price, lows[1].price
        else:
            continue

        found.append(
            Pattern(
                key=key,
                label=label,
                direction=direction,
                description=(
                    f"Highs {highs[0].price:,.2f} → {highs[1].price:,.2f}, "
                    f"lows {lows[0].price:,.2f} → {lows[1].price:,.2f}."
                ),
                confidence=0.6,
                start_date=window[0].date,
                end_date=window[-1].date,
                pivots=list(window),
                trigger_level=round(trigger, 2),
                invalidation_level=round(invalidation, 2),
            )
        )
    return found


def detect(bars: Sequence[Bar], atr_multiple: float = DEFAULT_ATR_MULTIPLE) -> list[Pattern]:
    pivots = find_pivots(bars, atr_multiple)
    if len(pivots) < 3:
        return []
    tolerance = _tolerance(bars)
    patterns = (
        _double(bars, pivots, tolerance)
        + _head_and_shoulders(bars, pivots, tolerance)
        + _triangles(bars, pivots, tolerance)
    )
    return sorted(_dedupe(patterns), key=lambda p: p.end_date, reverse=True)


def _span(pattern: Pattern) -> tuple[int, int]:
    indices = [p.index for p in pattern.pivots]
    return min(indices), max(indices)


def _dedupe(patterns: Sequence[Pattern]) -> list[Pattern]:
    """Keep one pattern per stretch of chart.

    Detectors slide a window across the pivot list, so a single real structure
    surfaces repeatedly with slightly different endpoints. Overlapping
    candidates collapse to one.

    Ordering is by specificity before confidence, deliberately. The same five
    swings can satisfy a head and shoulders, a double top and a triangle at
    once; reporting all three describes one structure three times, and
    reporting the vaguest of them is the worst outcome of the three.
    """
    ordered = sorted(
        patterns,
        key=lambda p: (-SPECIFICITY.get(p.key, 0), -p.confidence, p.start_date),
    )
    kept: list[Pattern] = []
    for candidate in ordered:
        lo, hi = _span(candidate)
        if any(lo <= k_hi and k_lo <= hi for k_lo, k_hi in map(_span, kept)):
            continue
        kept.append(candidate)
    return kept


def report(
    symbol: str, bars: Sequence[Bar], atr_multiple: float = DEFAULT_ATR_MULTIPLE
) -> PatternReport:
    if len(bars) < MIN_BARS:
        raise ValueError(
            f"{len(bars)} bars is too few to read structure from — need {MIN_BARS}."
        )

    pivots = find_pivots(bars, atr_multiple)
    patterns = detect(bars, atr_multiple)
    regime = classify_regime(bars)

    if not patterns:
        note = (
            f"No completed patterns in {len(pivots)} swings. That is the normal "
            "case — most of the time a chart is not forming anything nameable."
        )
    else:
        note = (
            f"{len(patterns)} pattern(s) across {len(pivots)} swings. Geometry only: "
            "check the base rates before treating any of them as a signal."
        )

    return PatternReport(
        symbol=symbol.upper(),
        as_of=bars[-1].date,
        regime=regime,
        pivots=pivots,
        patterns=patterns,
        note=note,
    )
