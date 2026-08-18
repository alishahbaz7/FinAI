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

Caveat worth knowing, and it got worse: twenty setups times three horizons is
sixty tests per symbol, so at p < 0.05 you should expect roughly three false
positives from chance alone. Treat a lone significant result across many
setups with suspicion; treat one that repeats across horizons and across
symbols as interesting. The p-values here are deliberately *not* corrected
for multiple comparisons — a Bonferroni-style adjustment would hide the
weak-but-real alongside the spurious, and knowing how many tests produced a
result is a better defence than silently raising the bar for all of them.

Candlestick patterns are base-rated here too, not just indicator setups.
Two of those rules exist to audit decisions made in `patterns.py` rather
than to find a trade: a control group of the same shapes *without* the prior
trend a reversal needs, and a variant entered on the confirming bar rather
than on the pattern. If requiring context or waiting for confirmation does
not beat its control, that is worth knowing about the detector.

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

from app.indicators import bollinger_bands, macd, rsi, sma
from app.market_data import Bar
from app.patterns import PatternMatch, detect
from app.sim.charges import charges_for_leg

#: Below this, a "win rate" is noise dressed up as a statistic.
MIN_OCCURRENCES = 20
DEFAULT_HORIZONS = (5, 10, 20)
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

INDICATOR = "indicator"
PATTERN = "pattern"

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
    #: Which `analysis.Signal` this base-rates, when it mirrors one. None for
    #: pattern setups, which are reported in `StockAnalysis.patterns` rather
    #: than as a signal.
    signal_name: Optional[str]
    #: "indicator" or "pattern".
    family: str = INDICATOR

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
    #: Bar indices at which each pattern rule fires, keyed by rule. Built
    #: once because `detect` walks the whole series and is far too expensive
    #: to call from inside a per-bar predicate.
    pattern_hits: dict[str, frozenset[int]]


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
    #: "indicator" or "pattern". Exposed through the API so callers can tell
    #: what is covered without hard-coding a list — `reading.py` uses it to
    #: decide whether it still has to disclose a missing capability.
    family: str = INDICATOR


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


# -- candlestick pattern setups ---------------------------------------------
#
# Patterns arrive from `patterns.detect` as discrete dated events rather than
# as a condition that holds over a stretch, so the state predicate is simply
# "did a matching pattern complete on this bar". Edge detection is a no-op
# for an isolated hit; the one case it changes anything is the same rule
# firing on two consecutive bars, which it collapses into one occurrence.
# That is the conservative reading and it matches how the indicator setups
# behave, so it is left alone.
#
# Two of these rules exist to test decisions made in `patterns.py` rather
# than to find a trade, which is the point of having a base-rate engine at
# all:
#
#   * `pattern_bullish_unsupported` is the control group for
#     `pattern_bullish_reversal`. If requiring the prior trend a reversal
#     needs is worth anything, the supported set should outperform this one.
#     If it does not, the context rule is decoration.
#   * `pattern_bullish_confirmed` tests whether waiting for the next session
#     to close through the trigger earns the bar it costs you.


@dataclass(frozen=True)
class _PatternRule:
    """A family of pattern matches, and where its occurrence is anchored."""

    key: str
    label: str
    description: str
    direction: str
    matches: Callable[[PatternMatch], bool]
    #: "completion" anchors the occurrence on the bar the pattern completed.
    #: "confirmation" anchors it one bar later, because whether a pattern
    #: confirmed is not knowable until that next bar closes. Anchoring a
    #: confirmed-pattern setup on the completion bar would enter on
    #: information that did not exist yet and manufacture an edge out of
    #: look-ahead bias.
    anchor: str = "completion"


def _is_reversal(m: PatternMatch, direction: str, *, supported: bool) -> bool:
    return (
        m.direction == direction
        and m.kind in ("reversal", "confirmation")
        and m.context_agrees is supported
    )


PATTERN_RULES: tuple[_PatternRule, ...] = (
    _PatternRule(
        "pattern_bullish_reversal",
        "Any bullish reversal pattern (with setup)",
        "Any bullish reversal or confirmation pattern that formed after a decline.",
        BULLISH,
        lambda m: _is_reversal(m, BULLISH, supported=True),
    ),
    _PatternRule(
        "pattern_bearish_reversal",
        "Any bearish reversal pattern (with setup)",
        "Any bearish reversal or confirmation pattern that formed after a rise.",
        BEARISH,
        lambda m: _is_reversal(m, BEARISH, supported=True),
    ),
    _PatternRule(
        "pattern_bullish_unsupported",
        "Bullish reversal without its setup (control)",
        "The same shapes with no prior decline to reverse — the control group for "
        "whether the trend-context rule earns its keep.",
        BULLISH,
        lambda m: _is_reversal(m, BULLISH, supported=False),
    ),
    _PatternRule(
        "pattern_bullish_confirmed",
        "Bullish reversal, entered on confirmation",
        "A supported bullish reversal whose next session closed through its trigger, "
        "entered on that confirming bar rather than on the pattern itself.",
        BULLISH,
        lambda m: _is_reversal(m, BULLISH, supported=True) and m.confirmed is True,
        anchor="confirmation",
    ),
    _PatternRule(
        "pattern_bullish_engulfing",
        "Bullish Engulfing (with setup)",
        "The second body swallows the first, after a decline.",
        BULLISH,
        lambda m: m.name == "Bullish Engulfing" and m.context_agrees,
    ),
    _PatternRule(
        "pattern_bearish_engulfing",
        "Bearish Engulfing (with setup)",
        "The second body swallows the first, after a rise.",
        BEARISH,
        lambda m: m.name == "Bearish Engulfing" and m.context_agrees,
    ),
    _PatternRule(
        "pattern_hammer",
        "Hammer",
        "Long lower shadow, small body on top, after a decline.",
        BULLISH,
        lambda m: m.name == "Hammer" and m.context_agrees,
    ),
    _PatternRule(
        "pattern_shooting_star",
        "Shooting Star",
        "Long upper shadow, small body below, after a rise.",
        BEARISH,
        lambda m: m.name == "Shooting Star" and m.context_agrees,
    ),
)


def _pattern_index(bars: Sequence[Bar]) -> dict[str, frozenset[int]]:
    """Bar indices per pattern rule, from one pass over the whole series."""
    matches = detect(bars, lookback=None)
    index: dict[str, frozenset[int]] = {}
    for rule in PATTERN_RULES:
        hits = set()
        for m in matches:
            if not rule.matches(m):
                continue
            at = m.index + 1 if rule.anchor == "confirmation" else m.index
            if 0 <= at < len(bars):
                hits.add(at)
        index[rule.key] = frozenset(hits)
    return index


def _pattern_state(key: str) -> Callable[[int, _Ind], bool]:
    def state(i: int, ind: _Ind) -> bool:
        return i in ind.pattern_hits.get(key, frozenset())

    return state


PATTERN_SETUPS: tuple[Setup, ...] = tuple(
    Setup(
        key=rule.key,
        label=rule.label,
        description=rule.description,
        direction=rule.direction,
        # Patterns have no counterpart in the Signal list — they are reported
        # in `StockAnalysis.patterns`, not as a signal — so this is None
        # rather than a forced match.
        signal_name=None,
        state=_pattern_state(rule.key),
        family=PATTERN,
    )
    for rule in PATTERN_RULES
)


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
) + PATTERN_SETUPS

SETUPS_BY_KEY = {s.key: s for s in SETUPS}


def available_setups() -> list[dict[str, Optional[str]]]:
    return [
        {
            "key": s.key,
            "label": s.label,
            "description": s.description,
            "direction": s.direction,
            "signal_name": s.signal_name,
            "family": s.family,
        }
        for s in SETUPS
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
        pattern_hits=_pattern_index(bars),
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
    indices: Sequence[int], ind: _Ind, horizon: int, notional: float
) -> tuple[list[float], bool]:
    returns: list[float] = []
    approximated = False
    limit = len(ind.bars) - horizon
    for i in indices:
        if i >= limit:
            continue  # no forward window yet — nothing to measure
        value, approx = _net_return_pct(ind.bars[i], ind.bars[i + horizon], notional)
        returns.append(value)
        approximated = approximated or approx
    return returns, approximated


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
    baseline_start = min(WARMUP_BARS, max(0, len(bars) - 1))
    baselines: dict[int, dict[str, float]] = {}
    baseline_counts: dict[int, int] = {}
    for horizon in horizons:
        indices = range(baseline_start, max(baseline_start, len(bars) - horizon))
        returns, _ = _sample(list(indices), ind, horizon, notional)
        baselines[horizon] = _stats(returns)
        baseline_counts[horizon] = len(returns)

    results: list[BaseRate] = []
    for setup in chosen:
        hits = _occurrences(setup, ind)
        costs_approximated = False
        outcomes: list[HorizonOutcome] = []

        for horizon in horizons:
            returns, approx = _sample(hits, ind, horizon, notional)
            costs_approximated = costs_approximated or approx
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
            family=setup.family,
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
            horizons=outcomes,
        )
        results.append(rate.model_copy(update={"note": _note(setup, rate, primary)}))

    return results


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
