"""Turn price bars into indicator series and a readable set of signals.

Deliberately stops short of a verdict. Indicators disagree constantly, and
collapsing them into one "BUY" hides exactly the information worth having —
so this reports each signal with the number behind it, counts how they
split, and names the disagreement when there is one. What to do about it
stays with the reader.

Four lenses are assembled here, kept separate because they fail in
different ways: momentum indicators (indicators.py), chart shape
(structure.py), candlestick patterns (patterns.py), and the same series
read at a higher timeframe. An oscillator can sit oversold for weeks inside
an intact downtrend; a trendline says nothing about whether a move is
stretched; a pattern is one session's argument. Reporting them as one blend
would hide precisely the disagreements worth seeing.
"""

from typing import Optional, Sequence

from app import patterns as candles
from app import reading as read_across
from app import structure as struct
from app.indicators import (
    atr,
    bollinger_bands,
    ema,
    latest,
    macd,
    obv,
    rsi,
    sma,
    support_resistance,
)
from app.market_data import Bar
from app.models import (
    CandlestickPattern,
    ChannelRead,
    IndicatorSeries,
    LevelRead,
    MarketStructure,
    Observation,
    PriceBar,
    Signal,
    SignalSummary,
    StockAnalysis,
    TimeframeRead,
    TrendlineRead,
)

BULLISH = "bullish"
BEARISH = "bearish"
NEUTRAL = "neutral"

RSI_OVERBOUGHT = 70.0
RSI_OVERSOLD = 30.0

# Divergence needs enough bars for "the previous high" to mean something.
DIVERGENCE_WINDOW = 40
# A leg drawing less than this share of the previous leg's volume is a
# material fall in participation rather than ordinary variation.
DIVERGENCE_FADE = 0.5
# The earlier leg must have accumulated at least this share of its own
# traded volume in one direction before a comparison against it means
# anything.
DIVERGENCE_MIN_BASELINE = 0.2
# About a quarter of sessions: far enough back to be interesting, near
# enough that a pattern still has bearing on the current setup.
PATTERN_LOOKBACK = 90


def _round(value: Optional[float], dp: int = 2) -> Optional[float]:
    return None if value is None else round(value, dp)


def _round_series(series: Sequence[Optional[float]], dp: int = 2) -> list[Optional[float]]:
    return [None if v is None else round(v, dp) for v in series]


def build_indicators(bars: Sequence[Bar]) -> IndicatorSeries:
    closes = [b.close for b in bars]
    highs = [b.high for b in bars]
    lows = [b.low for b in bars]

    macd_result = macd(closes)
    bands = bollinger_bands(closes)

    return IndicatorSeries(
        sma_50=_round_series(sma(closes, 50)),
        sma_200=_round_series(sma(closes, 200)),
        ema_20=_round_series(ema(closes, 20)),
        rsi_14=_round_series(rsi(closes, 14)),
        macd=_round_series(macd_result["macd"], 4),
        macd_signal=_round_series(macd_result["signal"], 4),
        macd_histogram=_round_series(macd_result["histogram"], 4),
        bb_upper=_round_series(bands["upper"]),
        bb_middle=_round_series(bands["middle"]),
        bb_lower=_round_series(bands["lower"]),
        atr_14=_round_series(atr(highs, lows, closes, 14)),
        obv=_round_series(obv(closes, [b.volume for b in bars]), 0),
    )


def build_signals(
    bars: Sequence[Bar],
    indicators: IndicatorSeries,
    structure: Optional[MarketStructure] = None,
) -> list[Signal]:
    signals: list[Signal] = []
    last_close = bars[-1].close

    signals.append(_trend_signal(last_close, indicators))
    signals.append(_moving_average_cross_signal(indicators))
    signals.append(_rsi_signal(indicators))
    signals.append(_macd_signal(indicators))
    signals.append(_bollinger_signal(last_close, indicators))
    signals.append(_volume_signal(bars))
    signals.append(_divergence_signal(bars, indicators))
    if structure is not None:
        signals.extend(_structure_signals(structure))
    signals.append(_higher_timeframe_signal(bars))

    return [s for s in signals if s is not None]


def _trend_signal(last_close: float, indicators: IndicatorSeries) -> Signal:
    sma50 = latest(indicators.sma_50)
    if sma50 is None:
        return Signal(
            name="Trend vs 50-day",
            direction=NEUTRAL,
            detail="Not enough history yet — needs 50 sessions.",
        )
    gap_pct = (last_close - sma50) / sma50 * 100
    direction = BULLISH if gap_pct > 0 else BEARISH
    return Signal(
        name="Trend vs 50-day",
        direction=direction,
        detail=f"Price is {abs(gap_pct):.1f}% {'above' if gap_pct > 0 else 'below'} its 50-day average of ₹{sma50:,.2f}.",
        value=_round(gap_pct),
    )


def _moving_average_cross_signal(indicators: IndicatorSeries) -> Signal:
    sma50 = latest(indicators.sma_50)
    sma200 = latest(indicators.sma_200)
    if sma50 is None or sma200 is None:
        return Signal(
            name="50/200 crossover",
            direction=NEUTRAL,
            detail="Not enough history yet — needs 200 sessions.",
        )
    if sma50 > sma200:
        return Signal(
            name="50/200 crossover",
            direction=BULLISH,
            detail=f"50-day (₹{sma50:,.2f}) sits above the 200-day (₹{sma200:,.2f}) — a longer-term uptrend.",
            value=_round(sma50 - sma200),
        )
    return Signal(
        name="50/200 crossover",
        direction=BEARISH,
        detail=f"50-day (₹{sma50:,.2f}) sits below the 200-day (₹{sma200:,.2f}) — a longer-term downtrend.",
        value=_round(sma50 - sma200),
    )


def _rsi_signal(indicators: IndicatorSeries) -> Signal:
    value = latest(indicators.rsi_14)
    if value is None:
        return Signal(name="RSI (14)", direction=NEUTRAL, detail="Not enough history yet.")

    # Overbought/oversold describe stretch, not direction of the next move —
    # the wording avoids implying a trade.
    if value >= RSI_OVERBOUGHT:
        return Signal(
            name="RSI (14)",
            direction=BEARISH,
            detail=f"RSI {value:.1f} is in overbought territory (above {RSI_OVERBOUGHT:.0f}) — stretched after a run up.",
            value=value,
        )
    if value <= RSI_OVERSOLD:
        return Signal(
            name="RSI (14)",
            direction=BULLISH,
            detail=f"RSI {value:.1f} is in oversold territory (below {RSI_OVERSOLD:.0f}) — stretched after a sell-off.",
            value=value,
        )
    return Signal(
        name="RSI (14)",
        direction=NEUTRAL,
        detail=f"RSI {value:.1f} sits in the neutral band ({RSI_OVERSOLD:.0f}–{RSI_OVERBOUGHT:.0f}).",
        value=value,
    )


def _macd_signal(indicators: IndicatorSeries) -> Signal:
    macd_value = latest(indicators.macd)
    signal_value = latest(indicators.macd_signal)
    if macd_value is None or signal_value is None:
        return Signal(name="MACD", direction=NEUTRAL, detail="Not enough history yet.")

    difference = macd_value - signal_value
    direction = BULLISH if difference > 0 else BEARISH
    return Signal(
        name="MACD",
        direction=direction,
        detail=f"MACD {macd_value:.2f} is {'above' if difference > 0 else 'below'} its signal line {signal_value:.2f}.",
        value=_round(difference, 4),
    )


def _bollinger_signal(last_close: float, indicators: IndicatorSeries) -> Signal:
    upper = latest(indicators.bb_upper)
    lower = latest(indicators.bb_lower)
    if upper is None or lower is None:
        return Signal(name="Bollinger Bands", direction=NEUTRAL, detail="Not enough history yet.")

    if last_close >= upper:
        return Signal(
            name="Bollinger Bands",
            direction=BEARISH,
            detail=f"Close ₹{last_close:,.2f} is at or above the upper band ₹{upper:,.2f} — extended.",
            value=_round(last_close - upper),
        )
    if last_close <= lower:
        return Signal(
            name="Bollinger Bands",
            direction=BULLISH,
            detail=f"Close ₹{last_close:,.2f} is at or below the lower band ₹{lower:,.2f} — extended.",
            value=_round(last_close - lower),
        )
    width = upper - lower
    position = (last_close - lower) / width * 100 if width > 0 else 50.0
    return Signal(
        name="Bollinger Bands",
        direction=NEUTRAL,
        detail=f"Close sits {position:.0f}% of the way up the band, inside normal range.",
        value=_round(position),
    )


def _volume_signal(bars: Sequence[Bar], window: int = 20) -> Signal:
    if len(bars) < window + 1:
        return Signal(name="Volume", direction=NEUTRAL, detail="Not enough history yet.")

    recent = bars[-1]
    baseline = [b.volume for b in bars[-(window + 1) : -1]]
    average = sum(baseline) / len(baseline) if baseline else 0.0
    if average <= 0:
        return Signal(name="Volume", direction=NEUTRAL, detail="No volume reported for this security.")

    ratio = recent.volume / average
    rose = recent.close >= recent.open

    # Volume confirms whichever way the bar closed; on its own it says nothing.
    if ratio >= 1.5:
        return Signal(
            name="Volume",
            direction=BULLISH if rose else BEARISH,
            detail=f"Last session traded {ratio:.1f}× its 20-day average volume on a {'up' if rose else 'down'} bar.",
            value=_round(ratio),
        )
    return Signal(
        name="Volume",
        direction=NEUTRAL,
        detail=f"Last session traded {ratio:.1f}× its 20-day average volume — unremarkable.",
        value=_round(ratio),
    )


def _divergence_signal(
    bars: Sequence[Bar], indicators: IndicatorSeries, window: int = DIVERGENCE_WINDOW
) -> Signal:
    """Price against participation, over the last two halves of a window.

    Divergence is the one thing OBV is for: if price makes a higher high
    while OBV does not, the second advance drew less volume than the first,
    and the move is thinner than the chart alone suggests. Read as a
    caution about the current trend rather than a call for a reversal —
    divergence can persist for a long time before anything happens, which
    is why the wording stops at "thinning".
    """
    if len(bars) < window:
        return Signal(
            name="Volume divergence",
            direction=NEUTRAL,
            detail=f"Not enough history yet — needs {window} sessions.",
        )

    obv_series = [v for v in indicators.obv if v is not None]
    if len(obv_series) < window:
        return Signal(name="Volume divergence", direction=NEUTRAL, detail="No volume reported.")

    half = window // 2
    recent = bars[-half:]
    earlier = bars[-window:-half]

    # Compare how *fast* OBV accumulated in each half, not its level. OBV is
    # a running total, so in any advance its latest reading is its highest —
    # comparing levels would find divergence nowhere and report none
    # everywhere. The gain across each half is the participation each leg
    # actually drew.
    span = obv_series[-window:]
    earlier_gain = span[half - 1] - span[0]
    recent_gain = span[-1] - span[half - 1]

    # The comparison is a ratio, so it needs a baseline worth dividing by.
    # When a leg's up-volume and down-volume roughly cancel, its net
    # accumulation is near zero and the ratio against it is arbitrarily
    # large or small — noise dressed as a finding. Require the earlier leg
    # to have shown real net one-way accumulation first.
    window_volume = sum(b.volume for b in bars[-window:])
    baseline = DIVERGENCE_MIN_BASELINE * window_volume / 2
    if abs(earlier_gain) < baseline:
        return Signal(
            name="Volume divergence",
            direction=NEUTRAL,
            detail=(
                "The earlier leg accumulated no clear net volume either way, so there is "
                "nothing for the current leg to diverge from."
            ),
        )

    price_high_now = max(b.high for b in recent)
    price_high_before = max(b.high for b in earlier)
    price_low_now = min(b.low for b in recent)
    price_low_before = min(b.low for b in earlier)

    if (
        price_high_now > price_high_before
        and earlier_gain > 0
        and recent_gain < earlier_gain * DIVERGENCE_FADE
    ):
        return Signal(
            name="Volume divergence",
            direction=BEARISH,
            detail=(
                f"Price made a higher high (₹{price_high_before:,.2f} → ₹{price_high_now:,.2f}) "
                f"but on-balance volume added only {recent_gain / earlier_gain:.0%} of what it "
                f"added on the previous leg — the advance is thinning."
            ),
            value=_round(recent_gain / earlier_gain * 100),
        )
    if (
        price_low_now < price_low_before
        and earlier_gain < 0
        and recent_gain > earlier_gain * DIVERGENCE_FADE
    ):
        return Signal(
            name="Volume divergence",
            direction=BULLISH,
            detail=(
                f"Price made a lower low (₹{price_low_before:,.2f} → ₹{price_low_now:,.2f}) "
                f"but on-balance volume shed only {recent_gain / earlier_gain:.0%} of what it "
                f"shed on the previous leg — the decline is thinning."
            ),
            value=_round(recent_gain / earlier_gain * 100),
        )
    return Signal(
        name="Volume divergence",
        direction=NEUTRAL,
        detail="Price and on-balance volume are moving together — no divergence.",
    )


def _structure_signals(structure: MarketStructure) -> list[Signal]:
    """Trendline and channel reads, from the fitted shapes.

    Only the trendline on the side that is currently intact is reported as
    directional: a broken support line is news, but an untested resistance
    line twenty percent overhead is not a signal about today.
    """
    signals: list[Signal] = []

    for line in (structure.support_trendline, structure.resistance_trendline):
        if line is None or line.touches < 3:
            continue
        side = "support" if line.kind == "support" else "resistance"
        if line.broken:
            # Q36: a break "with significant volume" is the one that counts.
            # Reporting the multiple — and saying plainly when it was light —
            # lets the reader discount a break the chart alone would sell.
            ratio = line.break_volume_ratio
            if ratio is None:
                volume = ""
            elif ratio >= 1.5:
                volume = f" on {ratio:.1f}× average volume, heavy enough to take seriously"
            elif ratio < 1.0:
                volume = f" on only {ratio:.1f}× average volume — light for a break"
            else:
                volume = f" on {ratio:.1f}× average volume, unremarkable"

            signals.append(Signal(
                name=f"Trendline ({side})",
                direction=BEARISH if side == "support" else BULLISH,
                detail=(
                    f"The {line.touches}-touch {side} line broke on "
                    f"{line.break_date:%d %b %Y}{volume}. A broken line usually starts acting "
                    f"as the opposite — see the levels panel."
                ),
                value=line.current_value,
            ))
        else:
            signals.append(Signal(
                name=f"Trendline ({side})",
                direction=BULLISH if side == "support" else BEARISH,
                detail=(
                    f"An intact {side} line with {line.touches} touches sits at "
                    f"₹{line.current_value:,.2f}, {abs(line.distance_pct):.1f}% "
                    f"{'below' if line.distance_pct > 0 else 'above'} the close, sloping "
                    f"{line.slope_pct_per_bar:+.2f}%/session."
                ),
                value=line.current_value,
            ))

    channel = structure.channel
    if channel is not None:
        if channel.direction == "ascending":
            direction = BULLISH
        elif channel.direction == "descending":
            direction = BEARISH
        else:
            direction = NEUTRAL
        signals.append(Signal(
            name="Channel",
            direction=direction,
            detail=(
                f"An {channel.direction} channel {channel.width_pct:.1f}% wide, sloping "
                f"{channel.slope_pct_per_bar:+.2f}%/session. Price sits "
                f"{channel.position_pct:.0f}% of the way up it "
                f"(₹{channel.lower_now:,.2f}–₹{channel.upper_now:,.2f})."
            ),
            value=channel.position_pct,
        ))
    return signals


def _higher_timeframe_signal(bars: Sequence[Bar]) -> Signal:
    """Does the weekly chart agree with the daily one? (Q39, Q40)

    A daily signal against its weekly trend is a counter-trend trade
    whether or not it was meant as one, and that is worth saying out loud.
    Weekly bars are rolled up from the same dailies, so a disagreement here
    is always about the market rather than about two data sources.
    """
    weekly = struct.resample(bars, "W")
    if len(weekly) < 12:
        return Signal(
            name="Weekly timeframe",
            direction=NEUTRAL,
            detail="Not enough history yet — needs about a quarter of weekly bars.",
        )

    daily_trend, daily_slope = candles.trend_before(bars, len(bars), lookback=20)
    weekly_trend, weekly_slope = candles.trend_before(weekly, len(weekly), lookback=12)

    direction = (
        BULLISH if weekly_trend == candles.UPTREND
        else BEARISH if weekly_trend == candles.DOWNTREND
        else NEUTRAL
    )
    agreement = (
        "agrees with the daily read"
        if daily_trend == weekly_trend
        else f"disagrees with the daily read ({daily_trend}, {daily_slope:+.2f}%/session)"
    )
    return Signal(
        name="Weekly timeframe",
        direction=direction,
        detail=(
            f"On weekly bars the trend is {weekly_trend} at {weekly_slope:+.2f}%/week over "
            f"{min(len(weekly), 12)} weeks — it {agreement}."
        ),
        value=_round(weekly_slope),
    )


def build_structure(bars: Sequence[Bar]) -> MarketStructure:
    """Fitted trendlines, a channel, and clustered level zones."""
    support = struct.trendline(bars, "support")
    resistance = struct.trendline(bars, "resistance")

    def read(line) -> Optional[TrendlineRead]:
        if line is None:
            return None
        return TrendlineRead(
            kind=line.kind,
            slope_pct_per_bar=line.slope_pct_per_bar,
            touches=line.touches,
            from_date=line.from_date,
            to_date=line.to_date,
            from_value=line.from_value,
            current_value=line.current_value,
            distance_pct=line.distance_pct,
            broken=line.broken,
            break_date=line.break_date,
            break_volume_ratio=line.break_volume_ratio,
        )

    found = struct.channel(bars)
    return MarketStructure(
        support_trendline=read(support),
        resistance_trendline=read(resistance),
        channel=None if found is None else ChannelRead(**found.__dict__),
        levels=[
            LevelRead(
                price=z.price,
                kind=z.kind,
                touches=z.touches,
                first_touch=z.first_touch,
                last_touch=z.last_touch,
                distance_pct=z.distance_pct,
                flipped=z.flipped,
                note=z.note,
            )
            for z in struct.level_zones(bars)
        ],
    )


def build_patterns(
    matches: Sequence[candles.PatternMatch],
) -> list[CandlestickPattern]:
    return [
        CandlestickPattern(
            name=m.name,
            kind=m.kind,
            direction=m.direction,
            date=m.date,
            bars_spanned=m.bars_spanned,
            detail=m.detail,
            context=m.context,
            context_agrees=m.context_agrees,
            trigger=_round(m.trigger),
            confirmed=m.confirmed,
            volume_ratio=_round(m.volume_ratio),
            strength=round(m.strength, 2),
        )
        for m in matches
    ]


def build_timeframes(bars: Sequence[Bar]) -> list[TimeframeRead]:
    """The same series read daily, weekly, and monthly (Q39, Q40).

    Rolled up from one set of dailies so the three can only disagree about
    the market. A monthly read on four years of data is three or four data
    points' worth of trend, so the bar count travels with it.
    """
    specs = (
        ("Daily", bars, 20),
        ("Weekly", struct.resample(bars, "W"), 12),
        ("Monthly", struct.resample(bars, "M"), 6),
    )

    out: list[TimeframeRead] = []
    for label, series, lookback in specs:
        if len(series) < 3:
            out.append(TimeframeRead(
                label=label,
                bars=len(series),
                trend=candles.SIDEWAYS,
                detail=f"Only {len(series)} bars at this timeframe — too few to read.",
            ))
            continue
        trend, slope = candles.trend_before(series, len(series), lookback=lookback)
        unit = {"Daily": "session", "Weekly": "week", "Monthly": "month"}[label]
        out.append(TimeframeRead(
            label=label,
            bars=len(series),
            trend=trend,
            detail=(
                f"{trend.capitalize()} at {slope:+.2f}% per {unit} over the last "
                f"{min(len(series), lookback)} {unit}s."
            ),
        ))
    return out


def summarize(signals: Sequence[Signal]) -> SignalSummary:
    bullish = sum(1 for s in signals if s.direction == BULLISH)
    bearish = sum(1 for s in signals if s.direction == BEARISH)
    neutral = sum(1 for s in signals if s.direction == NEUTRAL)

    if bullish and bearish:
        note = (
            f"{bullish} bullish and {bearish} bearish — the indicators disagree. "
            "Read the individual signals rather than the count."
        )
    elif bullish and not bearish:
        note = f"{bullish} bullish, none bearish — indicators currently agree."
    elif bearish and not bullish:
        note = f"{bearish} bearish, none bullish — indicators currently agree."
    else:
        note = "No directional signal either way."

    return SignalSummary(bullish=bullish, bearish=bearish, neutral=neutral, note=note)


def analyse(
    symbol: str,
    bars: Sequence[Bar],
    name: Optional[str] = None,
    resolved_via: Optional[str] = None,
) -> StockAnalysis:
    if not bars:
        raise ValueError(f"no price history available for {symbol}")

    indicators = build_indicators(bars)
    structure = build_structure(bars)
    signals = build_signals(bars, indicators, structure)
    matches = candles.detect(bars, lookback=PATTERN_LOOKBACK)
    found_patterns = build_patterns(matches)
    timeframes = build_timeframes(bars)

    closes = [b.close for b in bars]
    last_close = closes[-1]
    change_pct = (
        round((closes[-1] - closes[-2]) / closes[-2] * 100, 2)
        if len(closes) >= 2 and closes[-2]
        else None
    )

    levels = support_resistance([b.high for b in bars], [b.low for b in bars])

    return StockAnalysis(
        symbol=symbol,
        name=name,
        resolved_via=resolved_via,
        as_of=bars[-1].date,
        last_close=round(last_close, 2),
        change_pct=change_pct,
        period_high=round(max(b.high for b in bars), 2),
        period_low=round(min(b.low for b in bars), 2),
        bars=[
            PriceBar(
                date=b.date,
                open=round(b.open, 2),
                high=round(b.high, 2),
                low=round(b.low, 2),
                close=round(b.close, 2),
                volume=b.volume,
            )
            for b in bars
        ],
        indicators=indicators,
        signals=signals,
        summary=summarize(signals),
        support=[round(v, 2) for v in levels["support"][:3]],
        resistance=[round(v, 2) for v in levels["resistance"][:3]],
        patterns=found_patterns,
        pattern_note=candles.summarize(matches),
        structure=structure,
        timeframes=timeframes,
        reading=[
            Observation(**o.__dict__)
            for o in read_across.build_reading(
                bars, signals, indicators, structure, found_patterns, timeframes
            )
        ],
    )
