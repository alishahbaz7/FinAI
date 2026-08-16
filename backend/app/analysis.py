"""Turn price bars into indicator series and a readable set of signals.

Deliberately stops short of a verdict. Indicators disagree constantly, and
collapsing them into one "BUY" hides exactly the information worth having —
so this reports each signal with the number behind it, counts how they
split, and names the disagreement when there is one. What to do about it
stays with the reader.
"""

from typing import Optional, Sequence

from app.indicators import atr, bollinger_bands, ema, latest, macd, rsi, sma, support_resistance
from app.market_data import Bar
from app.models import (
    IndicatorSeries,
    PriceBar,
    Signal,
    SignalSummary,
    StockAnalysis,
)

BULLISH = "bullish"
BEARISH = "bearish"
NEUTRAL = "neutral"

RSI_OVERBOUGHT = 70.0
RSI_OVERSOLD = 30.0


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
    )


def build_signals(bars: Sequence[Bar], indicators: IndicatorSeries) -> list[Signal]:
    signals: list[Signal] = []
    last_close = bars[-1].close

    signals.append(_trend_signal(last_close, indicators))
    signals.append(_moving_average_cross_signal(indicators))
    signals.append(_rsi_signal(indicators))
    signals.append(_macd_signal(indicators))
    signals.append(_bollinger_signal(last_close, indicators))
    signals.append(_volume_signal(bars))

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
    signals = build_signals(bars, indicators)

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
    )
