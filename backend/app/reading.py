"""Observations about an analysis, rather than more numbers inside it.

`analysis.py` produces four independent reads — momentum, structure,
patterns, and timeframe. This looks *across* them and says what their
combination implies, which is a different question and mostly a less
comfortable one: whether they agree, how many of the patterns actually had
the setup they need, and whether a move of the size on offer survives the
cost of trading it.

Everything here is derived from an analysis that has already been computed.
Nothing fetches, nothing re-derives, and nothing here is allowed to become a
verdict — an observation names a tension or a limit and stops.

The module exists because of a gap in how technical analysis is usually
taught. Course material is generous with recognition (here are thirty
patterns and what each one means) and silent on the two questions that
decide whether recognition is worth anything: how often does it work, and
does the edge survive costs. `baserate.py` answers the first, for indicator
and pattern setups alike. This answers the second for any symbol
immediately, on the stock's own average daily range.

What it still cannot tell you is reported as its own observation — and
derived from the registry rather than written down, so the disclosure cannot
outlive the gap it describes. See `_pattern_base_rates_available`.
"""

from dataclasses import dataclass
from typing import Optional, Sequence

from app.market_data import Bar
from app.models import (
    CandlestickPattern,
    IndicatorSeries,
    MarketStructure,
    Signal,
    TimeframeRead,
)

AGREEMENT = "agreement"
CONFLICT = "conflict"
QUALITY = "quality"
COST = "cost"
LIMIT = "limit"

# Which signals belong to which lens. The grouping is load bearing:
# agreement *within* a lens is much weaker evidence than agreement across
# lenses, because RSI, MACD, and the moving averages are all functions of
# the same closes. Three momentum signals lining up is closer to one
# observation counted three times than to three observations.
LENSES: dict[str, tuple[str, ...]] = {
    "Momentum": ("Trend vs 50-day", "50/200 crossover", "RSI (14)", "MACD", "Bollinger Bands"),
    "Volume": ("Volume", "Volume divergence"),
    "Structure": ("Trendline (support)", "Trendline (resistance)", "Channel"),
    "Timeframe": ("Weekly timeframe",),
}

# Notional used for the cost check. Order size only affects the percentage
# through per-order flat fees, so this is representative rather than exact
# for any particular order.
COST_NOTIONAL = 100_000.0

# Below this many tested patterns, a follow-through rate is noise with a
# percent sign on it.
MIN_FOLLOW_THROUGH_SAMPLE = 5


@dataclass(frozen=True)
class Observation:
    """One thing worth noticing about the analysis as a whole.

    `kind` drives presentation only. `detail` carries the numbers it was
    derived from, on the same principle as every signal: a reading that
    cannot be traced back to its inputs is not worth acting on.
    """

    key: str
    title: str
    detail: str
    kind: str
    value: Optional[float] = None


def _lens_direction(signals: Sequence[Signal], names: Sequence[str]) -> Optional[str]:
    """Net direction of one lens, or None when it has nothing to say."""
    members = [s for s in signals if s.name in names]
    bullish = sum(1 for s in members if s.direction == "bullish")
    bearish = sum(1 for s in members if s.direction == "bearish")
    if bullish == bearish:
        return None
    return "bullish" if bullish > bearish else "bearish"


def _lens_agreement(signals: Sequence[Signal]) -> Observation:
    reads = {name: _lens_direction(signals, members) for name, members in LENSES.items()}
    voted = {name: d for name, d in reads.items() if d is not None}

    if not voted:
        return Observation(
            "lenses",
            "No lens is taking a side",
            "Momentum, volume, structure, and the weekly timeframe are each balanced or "
            "undefined. That is a real state rather than a missing reading — it is what a "
            "market with nothing on offer looks like.",
            AGREEMENT,
        )

    bullish = [n for n, d in voted.items() if d == "bullish"]
    bearish = [n for n, d in voted.items() if d == "bearish"]
    shared = (
        "Agreement across independent lenses is worth more than agreement inside one: RSI, "
        "MACD, and the moving averages are all functions of the same closes, so three of them "
        "lining up is closer to one observation than to three."
    )

    if not bearish:
        return Observation(
            "lenses",
            f"All {len(bullish)} lenses that voted read bullish",
            f"{', '.join(bullish)} agree. {shared}",
            AGREEMENT,
            float(len(bullish)),
        )
    if not bullish:
        return Observation(
            "lenses",
            f"All {len(bearish)} lenses that voted read bearish",
            f"{', '.join(bearish)} agree. {shared}",
            AGREEMENT,
            float(len(bearish)),
        )

    return Observation(
        "lenses",
        "The lenses disagree",
        f"{', '.join(bullish)} read bullish while {', '.join(bearish)} read bearish. This is "
        f"the normal state, and the reason the lenses are kept apart rather than blended into "
        f"a score: an oscillator can sit oversold for weeks inside an intact downtrend, and a "
        f"trendline says nothing about whether a move is stretched. The disagreement is the "
        f"finding.",
        CONFLICT,
        float(len(bullish) - len(bearish)),
    )


def _timeframe_alignment(timeframes: Sequence[TimeframeRead]) -> Optional[Observation]:
    readable = [t for t in timeframes if t.bars >= 3]
    if len(readable) < 2:
        return None

    trends = {t.label: t.trend for t in readable}
    listing = ", ".join(f"{k} {v}" for k, v in trends.items())

    if len(set(trends.values())) == 1:
        return Observation(
            "timeframes",
            f"Every timeframe reads {next(iter(trends.values()))}",
            f"{listing}. Nothing here is a counter-trend position, which removes one common "
            f"way to be right about direction and still lose — being right on the wrong "
            f"horizon.",
            AGREEMENT,
        )

    daily, weekly = trends.get("Daily"), trends.get("Weekly")
    if daily and weekly and daily != weekly:
        return Observation(
            "timeframes",
            "The daily read fights its weekly parent",
            f"Daily is {daily} while weekly is {weekly}. Acting on the daily signal here is a "
            f"counter-trend trade whether or not it was meant as one. That does not make it "
            f"wrong — it makes it a different trade, usually needing a tighter stop and a "
            f"shorter horizon than the daily chart alone suggests.",
            CONFLICT,
        )

    return Observation(
        "timeframes",
        "The timeframes are not aligned",
        f"{listing}. Where the horizons split, the longer one usually sets the context and "
        f"the shorter one the timing.",
        CONFLICT,
    )


def _pattern_setups(patterns: Sequence[CandlestickPattern]) -> Optional[Observation]:
    directional = [p for p in patterns if p.direction != "neutral"]
    if not directional:
        return None

    supported = [p for p in directional if p.context_agrees]
    unsupported = len(directional) - len(supported)

    return Observation(
        "setups",
        f"{len(supported)} of {len(directional)} patterns had the trend they need",
        f"A reversal pattern needs something to reverse. {unsupported} of the patterns found "
        f"here formed without the prior trend that gives them meaning — the shape is real, the "
        f"setup is not. That is the ordinary case rather than an unusual one, and it is the "
        f"whole difference between this and a screener that shows a badge for every shape it "
        f"recognises. The same candle is a Hammer after a decline and a Hanging Man after a "
        f"rise; only the trend separates them.",
        QUALITY,
        round(len(supported) / len(directional) * 100, 1),
    )


def _follow_through(
    patterns: Sequence[CandlestickPattern], bars: Sequence[Bar]
) -> Optional[Observation]:
    """How often the next session did what the pattern implied.

    Deliberately *not* presented as an edge. It is a one-session outcome
    with no matched baseline and a sample in the tens, and the up-day rate
    quoted beside it measures something different. The honest version needs
    a multi-session horizon against an unconditional base rate with a
    significance test — which `baserate.py` does for indicator setups and
    does not yet do for patterns.

    Saying that out loud is the point. A win rate without a baseline is the
    easiest way to fool yourself, and quoting one silently would reproduce
    exactly the gap this module exists to close.
    """
    tested = [p for p in patterns if p.confirmed is not None and p.direction != "neutral"]
    if len(tested) < MIN_FOLLOW_THROUGH_SAMPLE or len(bars) < 2:
        return None

    confirmed = sum(1 for p in tested if p.confirmed)
    rate = confirmed / len(tested) * 100
    up_rate = sum(1 for a, b in zip(bars, bars[1:]) if b.close > a.close) / (len(bars) - 1) * 100

    return Observation(
        "follow_through",
        f"{confirmed} of {len(tested)} patterns saw the next session follow through",
        f"That is {rate:.0f}%. For scale, {up_rate:.0f}% of all sessions in this window closed "
        f"higher than the one before. The two are not the same test — following through means "
        f"closing past a pattern-specific trigger, not merely closing up — so read this as a "
        f"sanity check and not an edge. A real edge needs a multi-session horizon measured "
        f"against a matched baseline and tested for significance, on a sample far larger than "
        f"{len(tested)}.",
        LIMIT,
        round(rate, 1),
    )


def _level_proximity(structure: MarketStructure, last_close: float) -> Optional[Observation]:
    zones = structure.levels
    if not zones or not last_close:
        return None

    nearest = min(zones, key=lambda z: abs(z.distance_pct))
    flipped = [z for z in zones if z.flipped]

    detail = (
        f"The closest is a {nearest.kind} zone at ₹{nearest.price:,.2f}, "
        f"{abs(nearest.distance_pct):.1f}% away, tested {nearest.touches}×. Levels are areas "
        f"rather than decimals — a price turned back six times is one level tested six times, "
        f"not six levels, which is what an unclustered list of swing highs reports."
    )
    if flipped:
        detail += (
            f" {len(flipped)} zone{'s' if len(flipped) != 1 else ''} here changed polarity: "
            f"broken, then held from the other side. That is the same level playing the "
            f"opposite role, and it tends to be watched more closely than one that has only "
            f"ever done a single job."
        )

    return Observation(
        "levels",
        f"Nearest level is {abs(nearest.distance_pct):.1f}% away",
        detail,
        QUALITY,
        round(nearest.distance_pct, 2),
    )


def _cost_hurdle(bars: Sequence[Bar], indicators: IndicatorSeries) -> Optional[Observation]:
    """What a round trip costs, against what this stock actually moves.

    The question the course material never asks. A setup with a median
    half-percent move is not an opportunity if getting in and out costs a
    quarter of a percent — and on a stock whose average session spans one
    percent, that is a quarter of the day's whole range.
    """
    from app.sim.charges import round_trip

    atr = next((v for v in reversed(indicators.atr_14) if v is not None), None)
    last_close = bars[-1].close
    if not atr or not last_close or atr <= 0:
        return None

    atr_pct = atr / last_close * 100
    quantity = max(1.0, round(COST_NOTIONAL / last_close))

    try:
        costs = round_trip(
            product="CNC",
            quantity=quantity,
            buy_price=last_close,
            sell_price=last_close,
        )
    except Exception:
        # A cost model that cannot price this particular trade must not take
        # the whole reading down with it.
        return None

    hurdle = costs.breakeven_move_pct
    share_of_range = hurdle / atr_pct if atr_pct else 0.0

    return Observation(
        "cost",
        f"A round trip must clear {hurdle:.2f}% before it earns anything",
        f"Delivery charges on roughly ₹{COST_NOTIONAL:,.0f} of this stock come to "
        f"₹{costs.total_charges:,.2f}, so price has to move {hurdle:.2f}% just to break even. "
        f"An average session here spans {atr_pct:.2f}% (ATR-14), which puts one round trip at "
        f"{share_of_range:.0%} of a typical day's range. Any signal whose expected move is "
        f"smaller than that is a losing trade taken correctly.",
        COST,
        round(hurdle, 3),
    )


def _pattern_base_rates_available() -> bool:
    """Does the base-rate engine actually cover candlestick patterns?

    Asked of the registry rather than hard-coded, because the alternative is
    a disclaimer with a delayed fuse: the moment someone wires pattern base
    rates in, a fixed string would carry on insisting they do not exist. A
    stated limitation that cannot notice it has been fixed is a lie waiting
    for its trigger, so the capability is queried at the point of claiming
    it is missing.
    """
    try:
        from app import baserate

        return any(s.get("family") == "pattern" for s in baserate.available_setups())
    except Exception:
        # If the registry cannot be read, claim nothing rather than claim
        # wrongly in either direction.
        return False


def _standing_limits() -> Observation:
    """What the analysis cannot do, derived from what is wired rather than
    asserted in prose. See `_pattern_base_rates_available`."""
    gaps = ["No verdict: no buy, sell, hold, target, or score."]

    if _pattern_base_rates_available():
        gaps.append(
            "Pattern base rates are measured — how often each of these has worked on this "
            "stock, against an unconditional baseline and tested for significance — but they "
            "live on the base-rate view rather than in this reading, because they need years "
            "of history where this chart needs months."
        )
    else:
        gaps.append(
            "No base rates for candlestick patterns, so it cannot say how often any of these "
            "has actually worked on this stock."
        )

    gaps.append(
        "No peer or sector context, so nothing here is comparable across industries."
    )
    gaps.append(
        "And no corporate-action handling, so a bonus issue or split inside this window would "
        "read as a fall in price that never happened."
    )

    return Observation(
        "limits",
        "What this analysis deliberately does not tell you",
        " ".join(gaps),
        LIMIT,
    )


def build_reading(
    bars: Sequence[Bar],
    signals: Sequence[Signal],
    indicators: IndicatorSeries,
    structure: MarketStructure,
    patterns: Sequence[CandlestickPattern],
    timeframes: Sequence[TimeframeRead],
) -> list[Observation]:
    """Observations across the four lenses, most load-bearing first.

    Ordered so the tensions come before the housekeeping: whether the lenses
    agree, whether the horizons agree, whether the patterns had their setup.
    The cost hurdle and the standing limits sit last because they hold
    regardless of what the chart is doing, and burying the disagreements
    underneath them would be the wrong way round.
    """
    if not bars:
        return []

    candidates = [
        _lens_agreement(signals),
        _timeframe_alignment(timeframes),
        _pattern_setups(patterns),
        _follow_through(patterns, bars),
        _level_proximity(structure, bars[-1].close),
        _cost_hurdle(bars, indicators),
        _standing_limits(),
    ]
    return [o for o in candidates if o is not None]
