"""How often has this signal actually been right on this stock?

`analysis.py` reports what the indicators say *now*. This reports what
happened the last N times they said the same thing — measured on the symbol's
own history, net of the real charges from `sim/charges.py`.

Two design choices carry most of the value:

**Edge-triggered occurrences.** RSI can sit below 30 for fifteen sessions.
That is one setup, not fifteen. Counting every bar would inflate the sample
with overlapping, near-identical observations and make a rare signal look
common. A setup fires on the bar its condition *becomes* true.

**A baseline to compare against.** A signal with a 58% win rate sounds good
until you learn the stock closed higher in 56% of all five-day windows
anyway. Without the unconditional base rate you cannot tell an edge from the
market's general drift, and this is the single easiest way to fool yourself.
Every result here carries its baseline and the gap between them.

**A significance test on top of that.** A baseline is still not enough. Run
this over a pure random walk and a setup with 23 occurrences will happily
show a 14-point "edge" — noise, every time. So an edge is only called real if
a two-sided binomial test says a gap that size is unlikely to have arisen by
chance from the baseline rate. Sample size and effect size both have to hold
up.

Caveat worth knowing: twelve setups times three horizons is thirty-six
tests, so at p < 0.05 you should expect one or two false positives per symbol
from chance alone. Treat a lone significant result across many setups with
suspicion; treat one that repeats across horizons and across symbols as
interesting.

The honest consequence: most signals come back "no measurable edge". That is
the finding, not a failure of the code.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import date
from typing import Callable, Optional, Sequence

from pydantic import BaseModel

from app import candlesticks, corporate
from app.indicators import bollinger_bands, macd, rsi, sma
from app.market_data import Bar
from app.sim.charges import charges_for_leg

#: Below this, a "win rate" is noise dressed up as a statistic.
MIN_OCCURRENCES = 20
#: Trading-day horizons spanning a delivery/short-term holding style:
#: overnight, a week, a month, a quarter, and roughly six months. A signal
#: can be worthless at one horizon and useful at another, so measuring only
#: the short end answers a question most holders are not asking.
DEFAULT_HORIZONS = (1, 5, 20, 60, 120)
#: Position size used to compute costs. Charges are partly flat (the DP
#: charge), so cost drag depends on trade size — a base rate computed at
#: Rs 5,000 a trade looks very different from one at Rs 1,00,000.
DEFAULT_NOTIONAL = 100_000.0
#: Win-rate gap (in percentage points) below which we call it no edge.
EDGE_THRESHOLD_PP = 5.0
#: A gap also has to clear this on a two-sided binomial test against the
#: baseline before we're willing to call it real.
SIGNIFICANCE_P = 0.05
#: Longest indicator warmup (200-day SMA). Baselines start here so that a
#: setup needing 200 bars is compared against the same window it could
#: actually have fired in.
WARMUP_BARS = 200

BULLISH = "bullish"
BEARISH = "bearish"
NEUTRAL = "neutral"

Series = list[Optional[float]]


# -- what we measure --------------------------------------------------------


class HorizonOutcome(BaseModel):
    """What happened `horizon_days` after the setup fired."""

    horizon_days: int
    samples: int
    win_rate_pct: float
    median_return_pct: float
    mean_return_pct: float
    best_return_pct: float
    worst_return_pct: float

    #: The same measurements over every bar in the comparable window, which is
    #: what the setup has to beat to be worth anything.
    baseline_samples: int
    baseline_win_rate_pct: float
    baseline_median_return_pct: float

    #: Setup minus baseline. The only numbers on this model that mean
    #: anything on their own.
    edge_win_rate_pp: float
    edge_median_return_pp: float

    #: Probability of a win-rate gap at least this large arising by chance
    #: from the baseline rate. Near 1.0 means "indistinguishable from luck".
    p_value: float
    significant: bool


class BaseRate(BaseModel):
    setup: str
    label: str
    description: str
    direction: str
    #: Which `analysis.Signal` this base-rates, when it mirrors one.
    signal_name: Optional[str]

    occurrences: int
    first_seen: Optional[date]
    last_seen: Optional[date]
    firing_now: bool

    sufficient: bool
    verdict: str
    note: str

    costs_included: bool
    notional: float
    #: True if any sampled trade fell outside our dated rate cards, so its
    #: costs were computed with the oldest schedule we hold.
    costs_approximated: bool
    #: Occurrences dropped because their forward window crossed a corporate
    #: action. Reported rather than hidden — a silently shrinking sample is
    #: indistinguishable from a rare setup.
    excluded_windows: int = 0
    horizons: list[HorizonOutcome]


# -- setup definitions ------------------------------------------------------


@dataclass(frozen=True)
class _Ind:
    """Indicator series computed once and shared across every setup."""

    bars: Sequence[Bar]
    closes: list[float]
    rsi14: Series
    macd_line: Series
    macd_signal: Series
    sma50: Series
    sma200: Series
    bb_upper: Series
    bb_lower: Series
    vol_avg20: Series


@dataclass(frozen=True)
class Setup:
    key: str
    label: str
    description: str
    direction: str
    signal_name: Optional[str]
    #: Whether the condition *holds* at bar i. Edge detection is the
    #: scanner's job, so these stay simple and independently readable.
    state: Callable[[int, _Ind], bool]


def _defined(*values: Optional[float]) -> bool:
    return all(v is not None for v in values)


def _rsi_oversold(i: int, ind: _Ind) -> bool:
    v = ind.rsi14[i]
    return v is not None and v <= 30.0


def _rsi_overbought(i: int, ind: _Ind) -> bool:
    v = ind.rsi14[i]
    return v is not None and v >= 70.0


def _macd_above(i: int, ind: _Ind) -> bool:
    m, s = ind.macd_line[i], ind.macd_signal[i]
    return _defined(m, s) and m > s  # type: ignore[operator]


def _macd_below(i: int, ind: _Ind) -> bool:
    m, s = ind.macd_line[i], ind.macd_signal[i]
    return _defined(m, s) and m < s  # type: ignore[operator]


def _golden_cross(i: int, ind: _Ind) -> bool:
    a, b = ind.sma50[i], ind.sma200[i]
    return _defined(a, b) and a > b  # type: ignore[operator]


def _death_cross(i: int, ind: _Ind) -> bool:
    a, b = ind.sma50[i], ind.sma200[i]
    return _defined(a, b) and a < b  # type: ignore[operator]


def _below_lower_band(i: int, ind: _Ind) -> bool:
    lower = ind.bb_lower[i]
    return lower is not None and ind.closes[i] <= lower


def _above_upper_band(i: int, ind: _Ind) -> bool:
    upper = ind.bb_upper[i]
    return upper is not None and ind.closes[i] >= upper


def _above_sma50(i: int, ind: _Ind) -> bool:
    v = ind.sma50[i]
    return v is not None and ind.closes[i] > v


def _below_sma50(i: int, ind: _Ind) -> bool:
    v = ind.sma50[i]
    return v is not None and ind.closes[i] < v


def _volume_spike_up(i: int, ind: _Ind) -> bool:
    avg = ind.vol_avg20[i]
    bar = ind.bars[i]
    return avg is not None and avg > 0 and bar.volume >= 1.5 * avg and bar.close >= bar.open


def _volume_spike_down(i: int, ind: _Ind) -> bool:
    avg = ind.vol_avg20[i]
    bar = ind.bars[i]
    return avg is not None and avg > 0 and bar.volume >= 1.5 * avg and bar.close < bar.open


SETUPS: tuple[Setup, ...] = (
    Setup(
        key="rsi_oversold",
        label="RSI oversold",
        description="RSI(14) at or below 30.",
        direction=BULLISH,
        signal_name="RSI (14)",
        state=_rsi_oversold,
    ),
    Setup(
        key="rsi_overbought",
        label="RSI overbought",
        description="RSI(14) at or above 70.",
        direction=BEARISH,
        signal_name="RSI (14)",
        state=_rsi_overbought,
    ),
    Setup(
        key="macd_bullish_cross",
        label="MACD crossed above signal",
        description="MACD line crossing up through its signal line.",
        direction=BULLISH,
        signal_name="MACD",
        state=_macd_above,
    ),
    Setup(
        key="macd_bearish_cross",
        label="MACD crossed below signal",
        description="MACD line crossing down through its signal line.",
        direction=BEARISH,
        signal_name="MACD",
        state=_macd_below,
    ),
    Setup(
        key="golden_cross",
        label="Golden cross",
        description="50-day average crossing above the 200-day.",
        direction=BULLISH,
        signal_name="50/200 crossover",
        state=_golden_cross,
    ),
    Setup(
        key="death_cross",
        label="Death cross",
        description="50-day average crossing below the 200-day.",
        direction=BEARISH,
        signal_name="50/200 crossover",
        state=_death_cross,
    ),
    Setup(
        key="below_lower_band",
        label="Close below lower Bollinger band",
        description="Close at or below the lower band — stretched downward.",
        direction=BULLISH,
        signal_name="Bollinger Bands",
        state=_below_lower_band,
    ),
    Setup(
        key="above_upper_band",
        label="Close above upper Bollinger band",
        description="Close at or above the upper band — stretched upward.",
        direction=BEARISH,
        signal_name="Bollinger Bands",
        state=_above_upper_band,
    ),
    Setup(
        key="reclaim_sma50",
        label="Price reclaimed the 50-day",
        description="Close crossing back above the 50-day average.",
        direction=BULLISH,
        signal_name="Trend vs 50-day",
        state=_above_sma50,
    ),
    Setup(
        key="lost_sma50",
        label="Price lost the 50-day",
        description="Close crossing below the 50-day average.",
        direction=BEARISH,
        signal_name="Trend vs 50-day",
        state=_below_sma50,
    ),
    Setup(
        key="volume_spike_up",
        label="Volume spike on an up bar",
        description="Volume at 1.5x its 20-day average, closing up.",
        direction=BULLISH,
        signal_name="Volume",
        state=_volume_spike_up,
    ),
    Setup(
        key="volume_spike_down",
        label="Volume spike on a down bar",
        description="Volume at 1.5x its 20-day average, closing down.",
        direction=BEARISH,
        signal_name="Volume",
        state=_volume_spike_down,
    ),
)

def _candle_setups() -> tuple[Setup, ...]:
    """Every candlestick formation, as a base-rateable setup.

    They are single-bar events, so the scanner's edge detection already gives
    one occurrence per completion. Registering them here is the whole point:
    a hammer with no measured hit rate is folklore, and this is the machinery
    that turns it into a number.
    """
    built: list[Setup] = []
    for pattern in candlesticks.PATTERNS:
        def state(i: int, ind: _Ind, _p=pattern) -> bool:
            try:
                return _p.test(ind.bars, i, candlesticks.trend_at(ind.bars, i))
            except (IndexError, ZeroDivisionError):
                return False

        built.append(
            Setup(
                key=f"candle_{pattern.key}",
                label=pattern.label,
                description=pattern.description,
                direction=pattern.direction,
                signal_name=None,
                state=state,
            )
        )
    return tuple(built)


#: The context each family's textbook claim depends on. Bullish reversals are
#: supposed to work *after a decline*, bearish ones after a rise; that is the
#: specific claim, so that is what gets tested.
CONDITION_LEVELS = ("raw", "trend", "trend_volume", "trend_volume_extreme")
#: Volume multiple counting as confirmation.
VOLUME_CONFIRM = 1.5
#: How far into the range counts as "at the extreme".
EXTREME_PCT = 33.0


def _volume_ratio(bars: Sequence[Bar], i: int, window: int = 20) -> Optional[float]:
    prior = bars[max(0, i - window) : i]
    volumes = [b.volume for b in prior if b.volume]
    if not volumes:
        return None
    average = statistics.fmean(volumes)
    return bars[i].volume / average if average > 0 and bars[i].volume else None


def _range_position(bars: Sequence[Bar], i: int, window: int = 60) -> Optional[float]:
    recent = bars[max(0, i - window) : i + 1]
    high = max(b.high for b in recent)
    low = min(b.low for b in recent)
    return (bars[i].close - low) / (high - low) * 100 if high > low else None


def conditioned_candle_setups(level: str = "raw") -> tuple[Setup, ...]:
    """Candlestick setups filtered by the context their textbook claims need.

    The progression is pre-specified rather than searched: raw, then in the
    right trend, then volume-confirmed, then at the range extreme. Testing
    every combination of every condition would be dredging — with enough
    slices something always looks significant.

    Neutral patterns are excluded once conditioning starts: a doji makes no
    directional claim, so there is no "right" trend for it to appear in.
    """
    if level not in CONDITION_LEVELS:
        raise ValueError(f"unknown condition level {level!r}")

    built: list[Setup] = []
    for pattern in candlesticks.PATTERNS:
        if level != "raw" and pattern.direction == NEUTRAL:
            continue
        wanted_trend = "downtrend" if pattern.direction == BULLISH else "uptrend"

        def state(i: int, ind: _Ind, _p=pattern, _t=wanted_trend, _l=level) -> bool:
            bars = ind.bars
            try:
                trend = candlesticks.trend_at(bars, i)
                if not _p.test(bars, i, trend):
                    return False
                if _l == "raw":
                    return True
                if trend != _t:
                    return False
                if _l in ("trend_volume", "trend_volume_extreme"):
                    ratio = _volume_ratio(bars, i)
                    if ratio is None or ratio < VOLUME_CONFIRM:
                        return False
                if _l == "trend_volume_extreme":
                    position = _range_position(bars, i)
                    if position is None:
                        return False
                    if _p.direction == BULLISH and position > EXTREME_PCT:
                        return False
                    if _p.direction == BEARISH and position < 100 - EXTREME_PCT:
                        return False
                return True
            except (IndexError, ZeroDivisionError):
                return False

        built.append(
            Setup(
                key=f"candle_{pattern.key}__{level}",
                label=f"{pattern.label} [{level}]",
                description=pattern.description,
                direction=pattern.direction,
                signal_name=None,
                state=state,
            )
        )
    return tuple(built)


CANDLE_SETUPS = _candle_setups()
ALL_SETUPS = SETUPS + CANDLE_SETUPS
SETUPS_BY_KEY = {s.key: s for s in ALL_SETUPS}


def available_setups() -> list[dict[str, Optional[str]]]:
    return [
        {
            "key": s.key,
            "label": s.label,
            "description": s.description,
            "direction": s.direction,
            "signal_name": s.signal_name,
        }
        for s in ALL_SETUPS
    ]


# -- the engine -------------------------------------------------------------


def _rolling_volume_average(bars: Sequence[Bar], window: int = 20) -> Series:
    """Average volume over the `window` bars *before* each bar.

    Excludes the bar itself, matching `analysis._volume_signal` — including it
    would let a spike dilute the very average it's being measured against.
    """
    out: Series = [None] * len(bars)
    running = 0.0
    for i, bar in enumerate(bars):
        if i >= window:
            out[i] = running / window
            running -= bars[i - window].volume
        running += bar.volume
    return out


def _indicators(bars: Sequence[Bar]) -> _Ind:
    closes = [b.close for b in bars]
    macd_result = macd(closes)
    bands = bollinger_bands(closes)
    return _Ind(
        bars=bars,
        closes=closes,
        rsi14=rsi(closes, 14),
        macd_line=macd_result["macd"],
        macd_signal=macd_result["signal"],
        sma50=sma(closes, 50),
        sma200=sma(closes, 200),
        bb_upper=bands["upper"],
        bb_lower=bands["lower"],
        vol_avg20=_rolling_volume_average(bars),
    )


def _occurrences(setup: Setup, ind: _Ind) -> list[int]:
    """Bars where the condition *becomes* true — see the module docstring."""
    hits: list[int] = []
    previously = False
    for i in range(len(ind.bars)):
        now = setup.state(i, ind)
        if now and not previously:
            hits.append(i)
        previously = now
    return hits


def _net_return_pct(
    buy: Bar, sell: Bar, notional: float
) -> tuple[float, bool]:
    """Return on a delivery round trip between two bars, after charges.

    Whole shares only, because you cannot buy 3.7 of them, and the resulting
    quantity is what the flat DP charge gets measured against.
    """
    quantity = max(1, int(notional // buy.close))
    buy_leg = charges_for_leg(
        side="buy", product="CNC", quantity=quantity, price=buy.close, trade_date=buy.date
    )
    sell_leg = charges_for_leg(
        side="sell", product="CNC", quantity=quantity, price=sell.close, trade_date=sell.date
    )
    invested = quantity * buy.close
    net = (sell.close - buy.close) * quantity - buy_leg.total - sell_leg.total
    approximated = buy_leg.approximated or sell_leg.approximated
    return net / invested * 100, approximated


def _sample(
    indices: Sequence[int],
    ind: _Ind,
    horizon: int,
    notional: float,
    flagged: Optional[set[int]] = None,
) -> tuple[list[float], bool, int]:
    """Forward returns for each occurrence, and how many were unusable.

    A window spanning a corporate action is dropped rather than measured: a
    demerger's overnight step is not a return anyone earned, and averaging it
    in would swamp every genuine observation around it.
    """
    returns: list[float] = []
    approximated = False
    excluded = 0
    limit = len(ind.bars) - horizon
    for i in indices:
        if i >= limit:
            continue  # no forward window yet — nothing to measure
        if flagged and corporate.spans_discontinuity(flagged, i, i + horizon):
            excluded += 1
            continue
        value, approx = _net_return_pct(ind.bars[i], ind.bars[i + horizon], notional)
        returns.append(value)
        approximated = approximated or approx
    return returns, approximated, excluded


def _stats(returns: Sequence[float]) -> dict[str, float]:
    if not returns:
        return {
            "wins": 0.0,
            "win_rate": 0.0,
            "median": 0.0,
            "mean": 0.0,
            "best": 0.0,
            "worst": 0.0,
        }
    wins = sum(1 for r in returns if r > 0)
    return {
        "wins": float(wins),
        "win_rate": wins / len(returns) * 100,
        "median": statistics.median(returns),
        "mean": statistics.fmean(returns),
        "best": max(returns),
        "worst": min(returns),
    }


def _binomial_p_value(samples: int, wins: int, baseline_rate: float) -> float:
    """Two-sided chance of a win count this extreme, if the setup did nothing.

    Exact binomial rather than a normal approximation: samples here are often
    20–50, where the approximation is poor precisely when it matters most.
    Two-sided (the one-sided tail, doubled) because we didn't pick the
    direction in advance — the data did, and a one-sided test on a
    data-chosen direction is how noise gets published.
    """
    if samples <= 0 or not 0.0 < baseline_rate < 1.0:
        return 1.0

    def pmf(k: int) -> float:
        return (
            math.comb(samples, k)
            * baseline_rate**k
            * (1 - baseline_rate) ** (samples - k)
        )

    if wins / samples >= baseline_rate:
        tail = sum(pmf(k) for k in range(wins, samples + 1))
    else:
        tail = sum(pmf(k) for k in range(0, wins + 1))
    return min(1.0, 2 * tail)


def _benjamini_hochberg(p_values: Sequence[float], alpha: float = SIGNIFICANCE_P) -> list[bool]:
    """Which tests survive false-discovery-rate control.

    Necessary, not fastidious. One symbol is twelve setups across five
    horizons — sixty tests — and at a raw p < 0.05 roughly three will look
    significant on pure noise. Measured across eight major symbols the engine
    flagged sixteen "findings" from 399 tests, almost exactly the false-
    positive count chance predicts, and a third of them pointed opposite to
    the direction their own setup implied.

    Benjamini-Hochberg rather than Bonferroni: controlling the *proportion* of
    false discoveries keeps some power to detect a real effect, where
    Bonferroni at this many tests would reject essentially everything
    including anything genuine.
    """
    m = len(p_values)
    if m == 0:
        return []
    ordered = sorted(range(m), key=lambda i: p_values[i])
    passing = [False] * m
    largest_k = -1
    for rank, index in enumerate(ordered, start=1):
        if p_values[index] <= rank / m * alpha:
            largest_k = rank
    for rank, index in enumerate(ordered, start=1):
        if rank <= largest_k:
            passing[index] = True
    return passing


def _verdict(direction: str, edge_pp: float, sufficient: bool, significant: bool = True) -> str:
    if not sufficient:
        return "insufficient data"
    # Effect size and statistical significance are separate hurdles: a large
    # gap on a small sample fails the second, a tiny gap on a huge sample
    # fails the first. An edge worth acting on clears both.
    if direction == NEUTRAL or abs(edge_pp) < EDGE_THRESHOLD_PP or not significant:
        return "no measurable edge"
    if direction == BULLISH:
        return "supports" if edge_pp > 0 else "contradicts"
    # A bearish setup is supported by the stock doing *worse* than baseline.
    return "supports" if edge_pp < 0 else "contradicts"


def _note(setup: Setup, rate: "BaseRate", primary: Optional[HorizonOutcome]) -> str:
    if primary is None or not rate.sufficient:
        return (
            f"{setup.description} Seen {rate.occurrences} time"
            f"{'' if rate.occurrences == 1 else 's'} in this history — "
            f"below the {MIN_OCCURRENCES} needed before a hit rate means anything."
        )

    span = f" since {rate.first_seen:%b %Y}" if rate.first_seen else ""
    body = (
        f"{setup.description} Seen {rate.occurrences} times{span}. "
        f"{primary.horizon_days} sessions later the stock was higher "
        f"{primary.win_rate_pct:.0f}% of the time "
        f"(median {primary.median_return_pct:+.1f}% after costs), "
        f"against a {primary.baseline_win_rate_pct:.0f}% baseline"
    )
    if rate.verdict == "no measurable edge":
        if abs(primary.edge_win_rate_pp) >= EDGE_THRESHOLD_PP and not primary.significant:
            # The distinction matters: this one looked promising and failed
            # the test, rather than never looking like anything.
            return (
                body
                + f" — a {abs(primary.edge_win_rate_pp):.0f}pp gap, but on {primary.samples} "
                f"samples that could easily be chance (p={primary.p_value:.2f})."
            )
        return body + " — no meaningful difference from the stock's usual behaviour."
    if rate.verdict == "supports":
        return body + f" — a {abs(primary.edge_win_rate_pp):.0f}pp edge in the expected direction."
    return (
        body
        + f" — {abs(primary.edge_win_rate_pp):.0f}pp in the *opposite* direction "
        "to what this signal implies."
    )


def base_rates(
    bars: Sequence[Bar],
    *,
    setups: Optional[Sequence[Setup]] = None,
    horizons: Sequence[int] = DEFAULT_HORIZONS,
    notional: float = DEFAULT_NOTIONAL,
) -> list[BaseRate]:
    """Base-rate every setup against this symbol's own history."""
    if not bars:
        raise ValueError("no bars to measure")

    ind = _indicators(bars)
    chosen = list(setups) if setups is not None else list(SETUPS)
    last_index = len(bars) - 1

    # One baseline per horizon, shared by every setup: it's the unconditional
    # behaviour of the stock, so it doesn't depend on which setup we're
    # testing. Starting at WARMUP_BARS keeps the comparison window the same
    # one a 200-day-average setup could actually have fired in.
    # Normally start after the longest indicator warmup so a 200-day-average
    # setup is compared against the window it could actually have fired in.
    # On a short series that rule collapses: 191 bars gave a start of 190 and
    # a baseline of *zero* samples, so every edge was measured against a
    # meaningless 0% and displayed as though it meant something. Fall back to
    # a quarter of the series, which keeps a real comparison for recently
    # listed or demerged companies.
    baseline_start = min(WARMUP_BARS, max(0, len(bars) // 4))
    flagged = corporate.discontinuity_indices(bars)
    baselines: dict[int, dict[str, float]] = {}
    baseline_counts: dict[int, int] = {}
    for horizon in horizons:
        indices = range(baseline_start, max(baseline_start, len(bars) - horizon))
        returns, _, _ = _sample(list(indices), ind, horizon, notional, flagged)
        baselines[horizon] = _stats(returns)
        baseline_counts[horizon] = len(returns)

    results: list[BaseRate] = []
    for setup in chosen:
        hits = _occurrences(setup, ind)
        costs_approximated = False
        excluded_windows = 0
        outcomes: list[HorizonOutcome] = []

        for horizon in horizons:
            returns, approx, dropped = _sample(hits, ind, horizon, notional, flagged)
            costs_approximated = costs_approximated or approx
            excluded_windows = max(excluded_windows, dropped)
            stats = _stats(returns)
            base = baselines[horizon]
            p_value = _binomial_p_value(
                len(returns), int(stats["wins"]), base["win_rate"] / 100
            )
            outcomes.append(
                HorizonOutcome(
                    horizon_days=horizon,
                    samples=len(returns),
                    win_rate_pct=round(stats["win_rate"], 1),
                    median_return_pct=round(stats["median"], 2),
                    mean_return_pct=round(stats["mean"], 2),
                    best_return_pct=round(stats["best"], 2),
                    worst_return_pct=round(stats["worst"], 2),
                    baseline_samples=baseline_counts[horizon],
                    baseline_win_rate_pct=round(base["win_rate"], 1),
                    baseline_median_return_pct=round(base["median"], 2),
                    edge_win_rate_pp=round(stats["win_rate"] - base["win_rate"], 1),
                    edge_median_return_pp=round(stats["median"] - base["median"], 2),
                    p_value=round(p_value, 4),
                    significant=p_value <= SIGNIFICANCE_P,
                )
            )

        primary = outcomes[0] if outcomes else None
        # Judge sufficiency on the measurable sample, not the raw hit count:
        # occurrences too recent to have a forward window aren't evidence.
        measurable = primary.samples if primary else 0
        sufficient = measurable >= MIN_OCCURRENCES

        rate = BaseRate(
            setup=setup.key,
            label=setup.label,
            description=setup.description,
            direction=setup.direction,
            signal_name=setup.signal_name,
            occurrences=measurable,
            first_seen=bars[hits[0]].date if hits else None,
            last_seen=bars[hits[-1]].date if hits else None,
            firing_now=setup.state(last_index, ind),
            sufficient=sufficient,
            verdict=_verdict(
                setup.direction,
                primary.edge_win_rate_pp if primary else 0.0,
                sufficient,
                primary.significant if primary else False,
            ),
            note="",
            costs_included=True,
            notional=notional,
            costs_approximated=costs_approximated,
            excluded_windows=excluded_windows,
            horizons=outcomes,
        )
        results.append(rate.model_copy(update={"note": _note(setup, rate, primary)}))

    return _apply_fdr(results, chosen)


def _apply_fdr(results: list[BaseRate], setups: Sequence[Setup]) -> list[BaseRate]:
    """Re-judge every verdict against a false-discovery-rate threshold.

    Raw per-test significance is computed first, because a p-value is a
    property of one test. Whether it counts as a *discovery* depends on how
    many tests ran alongside it, which is only knowable here.
    """
    p_values = [h.p_value for r in results for h in r.horizons]
    passing = _benjamini_hochberg(p_values)
    by_setup = {s.key: s for s in setups}

    adjusted: list[BaseRate] = []
    cursor = 0
    for result in results:
        horizons = []
        for horizon in result.horizons:
            horizons.append(horizon.model_copy(update={"significant": passing[cursor]}))
            cursor += 1

        primary = horizons[0] if horizons else None
        rebuilt = result.model_copy(
            update={
                "horizons": horizons,
                "verdict": _verdict(
                    result.direction,
                    primary.edge_win_rate_pp if primary else 0.0,
                    result.sufficient,
                    primary.significant if primary else False,
                ),
            }
        )
        setup = by_setup.get(result.setup)
        if setup is not None:
            rebuilt = rebuilt.model_copy(
                update={"note": _note(setup, rebuilt, primary)}
            )
        adjusted.append(rebuilt)
    return adjusted


def base_rate(
    bars: Sequence[Bar],
    setup_key: str,
    *,
    horizons: Sequence[int] = DEFAULT_HORIZONS,
    notional: float = DEFAULT_NOTIONAL,
) -> BaseRate:
    setup = SETUPS_BY_KEY.get(setup_key)
    if setup is None:
        raise KeyError(f"unknown setup {setup_key!r}")
    return base_rates(bars, setups=[setup], horizons=horizons, notional=notional)[0]
