"""Technical indicators, computed locally from OHLCV bars.

Deliberately computed here rather than fetched pre-calculated from a data
vendor: a signal you can trace back to its inputs can be explained and
defended, and a vendor's "BUY" verdict cannot. Same principle as the XIRR
math in calculations.py.

Pure functions over plain lists — no pandas — so they're trivially testable
and carry no dependency on how bars were fetched.

Every series returns a list the same length as its input, left-padded with
None for the periods where the indicator isn't yet defined. That keeps
values aligned with their dates when charting.
"""

from typing import Optional, Sequence

Series = list[Optional[float]]


def sma(values: Sequence[float], period: int) -> Series:
    """Simple moving average."""
    if period <= 0:
        raise ValueError("period must be positive")
    out: Series = [None] * len(values)
    if len(values) < period:
        return out
    window = sum(values[:period])
    out[period - 1] = window / period
    for i in range(period, len(values)):
        window += values[i] - values[i - period]
        out[i] = window / period
    return out


def ema(values: Sequence[float], period: int) -> Series:
    """Exponential moving average, seeded with the SMA of the first `period`."""
    if period <= 0:
        raise ValueError("period must be positive")
    out: Series = [None] * len(values)
    if len(values) < period:
        return out
    multiplier = 2.0 / (period + 1)
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = (values[i] - prev) * multiplier + prev
        out[i] = prev
    return out


def rsi(values: Sequence[float], period: int = 14) -> Series:
    """Relative Strength Index using Wilder's smoothing.

    Wilder's original smoothing (not a simple average of the last n changes)
    is what charting platforms use, so values here line up with what you'd
    see elsewhere.
    """
    if period <= 0:
        raise ValueError("period must be positive")
    out: Series = [None] * len(values)
    if len(values) <= period:
        return out

    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        change = values[i] - values[i - 1]
        if change >= 0:
            gains += change
        else:
            losses -= change
    avg_gain = gains / period
    avg_loss = losses / period
    out[period] = _rsi_from_averages(avg_gain, avg_loss)

    for i in range(period + 1, len(values)):
        change = values[i] - values[i - 1]
        gain = change if change > 0 else 0.0
        loss = -change if change < 0 else 0.0
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        out[i] = _rsi_from_averages(avg_gain, avg_loss)

    return out


def _rsi_from_averages(avg_gain: float, avg_loss: float) -> float:
    # No losses in the window means no downside to divide by: RSI pins to 100
    # rather than raising on a division by zero.
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def macd(
    values: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> dict[str, Series]:
    """MACD line, signal line, and histogram."""
    if fast >= slow:
        raise ValueError("fast period must be shorter than slow period")
    fast_ema = ema(values, fast)
    slow_ema = ema(values, slow)

    macd_line: Series = [
        (f - s) if (f is not None and s is not None) else None
        for f, s in zip(fast_ema, slow_ema)
    ]

    # The signal line is an EMA of the MACD line, which only exists from the
    # slow period onward — so smooth the defined tail, then re-pad.
    defined_from = next((i for i, v in enumerate(macd_line) if v is not None), None)
    signal_line: Series = [None] * len(values)
    if defined_from is not None:
        tail = [v for v in macd_line[defined_from:] if v is not None]
        smoothed = ema(tail, signal)
        for offset, v in enumerate(smoothed):
            signal_line[defined_from + offset] = v

    histogram: Series = [
        (m - s) if (m is not None and s is not None) else None
        for m, s in zip(macd_line, signal_line)
    ]
    return {"macd": macd_line, "signal": signal_line, "histogram": histogram}


def bollinger_bands(
    values: Sequence[float], period: int = 20, std_devs: float = 2.0
) -> dict[str, Series]:
    """Bollinger Bands: an SMA with bands at N population standard deviations."""
    middle = sma(values, period)
    upper: Series = [None] * len(values)
    lower: Series = [None] * len(values)

    for i in range(period - 1, len(values)):
        mean = middle[i]
        if mean is None:
            continue
        window = values[i - period + 1 : i + 1]
        variance = sum((v - mean) ** 2 for v in window) / period
        deviation = variance**0.5
        upper[i] = mean + std_devs * deviation
        lower[i] = mean - std_devs * deviation

    return {"upper": upper, "middle": middle, "lower": lower}


def true_range(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float]) -> Series:
    """True range per bar. Undefined for the first bar (no previous close)."""
    _require_same_length(highs=highs, lows=lows, closes=closes)
    out: Series = [None] * len(closes)
    for i in range(1, len(closes)):
        prev_close = closes[i - 1]
        out[i] = max(
            highs[i] - lows[i],
            abs(highs[i] - prev_close),
            abs(lows[i] - prev_close),
        )
    return out


def atr(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 14
) -> Series:
    """Average True Range, using Wilder's smoothing."""
    if period <= 0:
        raise ValueError("period must be positive")
    tr = true_range(highs, lows, closes)
    out: Series = [None] * len(closes)

    defined = [v for v in tr if v is not None]
    if len(defined) < period:
        return out

    prev = sum(defined[:period]) / period
    out[period] = prev
    for i in range(period + 1, len(closes)):
        current = tr[i]
        if current is None:
            continue
        prev = (prev * (period - 1) + current) / period
        out[i] = prev
    return out


def obv(closes: Sequence[float], volumes: Sequence[float]) -> Series:
    """On-Balance Volume: a running total of volume signed by the close.

    The point is divergence. Price and OBV normally rise together; when
    price makes a new high and OBV does not, the advance is happening on
    less participation than the one before it. That comparison is the only
    thing OBV is good for — its absolute level is an artefact of where the
    series happens to start, so never read it as a quantity.

    An unchanged close adds nothing, following Granville's original rule.
    """
    _require_same_length(closes=closes, volumes=volumes)
    if not closes:
        return []

    out: Series = [0.0]
    for i in range(1, len(closes)):
        previous = out[i - 1] or 0.0
        if closes[i] > closes[i - 1]:
            out.append(previous + volumes[i])
        elif closes[i] < closes[i - 1]:
            out.append(previous - volumes[i])
        else:
            out.append(previous)
    return out


def support_resistance(
    highs: Sequence[float], lows: Sequence[float], lookback: int = 60, swing: int = 5
) -> dict[str, list[float]]:
    """Recent swing highs and lows as candidate resistance/support levels.

    A swing high is a bar whose high exceeds every high within `swing` bars
    either side of it. Levels are returned newest-first; nearby duplicates
    are not merged, so the caller decides how to cluster them.
    """
    _require_same_length(highs=highs, lows=lows)
    if lookback <= 0 or swing <= 0:
        raise ValueError("lookback and swing must be positive")

    start = max(0, len(highs) - lookback)
    window_highs = highs[start:]
    window_lows = lows[start:]

    resistance: list[float] = []
    support: list[float] = []
    for i in range(swing, len(window_highs) - swing):
        neighbourhood = range(i - swing, i + swing + 1)
        if all(window_highs[i] >= window_highs[j] for j in neighbourhood):
            resistance.append(window_highs[i])
        if all(window_lows[i] <= window_lows[j] for j in neighbourhood):
            support.append(window_lows[i])

    return {"support": support[::-1], "resistance": resistance[::-1]}


def _require_same_length(**series: Sequence[float]) -> None:
    lengths = {name: len(values) for name, values in series.items()}
    if len(set(lengths.values())) > 1:
        detail = ", ".join(f"{name}={length}" for name, length in lengths.items())
        raise ValueError(f"series must be the same length ({detail})")


def latest(series: Series) -> Optional[float]:
    """The most recent defined value in a series, or None if there is none."""
    for value in reversed(series):
        if value is not None:
            return value
    return None
