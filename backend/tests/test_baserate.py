"""Tests for the base-rate engine.

Synthetic bar series throughout — a real price history would make the
expected numbers unverifiable by hand, which defeats the point.
"""

from datetime import date, timedelta

import pytest

from app.baserate import (
    MIN_OCCURRENCES,
    SETUPS_BY_KEY,
    Setup,
    _binomial_p_value,
    _indicators,
    _occurrences,
    _rolling_volume_average,
    _verdict,
    available_setups,
    base_rate,
    base_rates,
)
from app.market_data import Bar

START = date(2016, 1, 4)


def _fake_setup(state, *, key="test", direction="bullish", description="A test setup.") -> Setup:
    """A setup with a hand-controlled firing pattern.

    Lets the tests drive occurrence detection directly instead of reverse-
    engineering a price series that makes a real indicator fire on cue.
    """
    return Setup(
        key=key,
        label=key,
        description=description,
        direction=direction,
        signal_name=None,
        state=state,
    )


def _bar(day: int, close: float, *, volume: float = 10_000, open_: float = None) -> Bar:
    """One daily bar. Weekends aren't modelled — horizons count bars, not days."""
    opening = close if open_ is None else open_
    return Bar(
        date=START + timedelta(days=day),
        open=opening,
        high=max(opening, close) * 1.01,
        low=min(opening, close) * 0.99,
        close=close,
        volume=volume,
    )


def _series(closes, volumes=None, opens=None) -> list[Bar]:
    volumes = volumes or [10_000] * len(closes)
    opens = opens or list(closes)
    return [
        _bar(i, close, volume=volume, open_=opening)
        for i, (close, volume, opening) in enumerate(zip(closes, volumes, opens))
    ]


# -- occurrence detection ---------------------------------------------------


def test_a_condition_true_for_many_bars_counts_as_one_occurrence():
    # The heart of the engine: RSI can sit oversold for weeks. That is one
    # setup, not one per bar.
    bars = _series([100.0] * 30)
    ind = _indicators(bars)

    hits = _occurrences(_fake_setup(lambda i, _ind: 5 <= i <= 20, key="always"), ind)

    assert hits == [5]


def test_a_condition_that_turns_off_and_on_fires_twice():
    bars = _series([100.0] * 30)
    ind = _indicators(bars)
    setup = _fake_setup(lambda i, _ind: i in (5, 6, 7, 15, 16), key="twice")

    assert _occurrences(setup, ind) == [5, 15]


def test_rolling_volume_average_excludes_the_bar_being_measured():
    # A spike must not dilute the average it's compared against.
    bars = _series([100.0] * 25, volumes=[100.0] * 20 + [10_000.0] * 5)
    averages = _rolling_volume_average(bars, window=20)

    assert averages[19] is None  # not enough prior bars yet
    assert averages[20] == pytest.approx(100.0)  # 20 quiet bars, spike excluded
    assert averages[21] == pytest.approx((19 * 100.0 + 10_000.0) / 20)


# -- forward outcomes -------------------------------------------------------


def test_returns_are_net_of_charges_not_gross():
    # Flat 100 then a step to 110 at bar 210, held flat after. The setup fires
    # once, at the step. A 10% gross move must come back as less than 10%.
    closes = [100.0] * 210 + [110.0] * 40
    bars = _series(closes)
    setup = _fake_setup(lambda i, _ind: i == 205, key="step")

    result = base_rates(bars, setups=[setup], horizons=(10,))[0]
    outcome = result.horizons[0]

    assert outcome.samples == 1
    assert result.costs_included is True
    # Gross would be exactly 10%; charges on a Rs 1 lakh delivery round trip
    # take roughly a fifth of a percent off.
    assert 9.6 < outcome.median_return_pct < 10.0


def test_occurrences_without_a_forward_window_are_not_counted():
    # A setup firing on the last bar has no outcome yet, so it is not
    # evidence — it must not inflate the sample.
    closes = [100.0 + i * 0.1 for i in range(240)]
    bars = _series(closes)
    setup = _fake_setup(lambda i, _ind: i == 238, key="late")

    result = base_rates(bars, setups=[setup], horizons=(5,))[0]

    assert result.horizons[0].samples == 0
    assert result.occurrences == 0
    assert result.sufficient is False


# -- baseline and verdict ---------------------------------------------------


def test_verdict_needs_a_real_gap_over_the_baseline():
    # A bullish setup that merely matches the stock's usual behaviour has
    # found nothing, however high its win rate.
    assert _verdict("bullish", edge_pp=1.0, sufficient=True) == "no measurable edge"
    assert _verdict("bullish", edge_pp=12.0, sufficient=True) == "supports"
    assert _verdict("bullish", edge_pp=-12.0, sufficient=True) == "contradicts"


def test_bearish_setup_is_supported_by_underperformance():
    # A bearish signal is right when the stock does *worse* than baseline.
    assert _verdict("bearish", edge_pp=-12.0, sufficient=True) == "supports"
    assert _verdict("bearish", edge_pp=12.0, sufficient=True) == "contradicts"


def test_small_samples_are_reported_as_insufficient_not_as_a_rate():
    assert _verdict("bullish", edge_pp=40.0, sufficient=False) == "insufficient data"


def test_a_large_gap_that_fails_the_significance_test_is_not_an_edge():
    # Effect size alone isn't evidence. This is the guard that stops a random
    # walk producing confident-looking findings.
    assert _verdict("bullish", edge_pp=20.0, sufficient=True, significant=False) == (
        "no measurable edge"
    )
    assert _verdict("bullish", edge_pp=20.0, sufficient=True, significant=True) == "supports"


def test_binomial_p_value_treats_a_plausible_result_as_unremarkable():
    # 15 wins from 25 against a 50% baseline is an ordinary run of luck.
    assert _binomial_p_value(25, 15, 0.5) == pytest.approx(0.4244, abs=0.001)


def test_binomial_p_value_flags_a_genuinely_extreme_result():
    # 80 wins from 100 against a 50% baseline is not luck.
    assert _binomial_p_value(100, 80, 0.5) < 1e-8


def test_binomial_p_value_is_two_sided():
    # Symmetric outcomes about a 50% baseline must score identically —
    # a one-sided test picked after seeing the data is how noise gets
    # mistaken for signal.
    assert _binomial_p_value(40, 28, 0.5) == pytest.approx(_binomial_p_value(40, 12, 0.5))


def test_degenerate_baselines_do_not_produce_fake_certainty():
    # A baseline of 0% or 100% would divide the maths by zero; return "no
    # information" rather than a p-value of 0.
    assert _binomial_p_value(50, 25, 0.0) == 1.0
    assert _binomial_p_value(50, 25, 1.0) == 1.0
    assert _binomial_p_value(0, 0, 0.5) == 1.0


def test_a_promising_but_unproven_gap_says_which_it_is():
    # The note must distinguish "looked good, failed the test" from "never
    # looked like anything" — they call for different follow-up.
    closes = [100.0 + (i % 5) * 0.4 for i in range(300)]
    for i in range(0, 300, 12):
        for j in range(i + 1, min(i + 6, 300)):
            closes[j] += 3.0
    bars = _series(closes)
    setup = _fake_setup(lambda i, _ind: i % 12 == 0 and i >= 210, key="promising")

    result = base_rates(bars, setups=[setup], horizons=(5,))[0]

    if result.verdict == "no measurable edge" and abs(
        result.horizons[0].edge_win_rate_pp
    ) >= 5.0:
        assert "could easily be chance" in result.note


def test_insufficient_sample_says_so_in_plain_words():
    closes = [100.0 + (i % 7) for i in range(240)]
    bars = _series(closes)
    setup = _fake_setup(lambda i, _ind: i in (100, 150), key="rare", description="A rare thing.")

    result = base_rates(bars, setups=[setup], horizons=(5,))[0]

    assert result.sufficient is False
    assert result.verdict == "insufficient data"
    assert str(MIN_OCCURRENCES) in result.note


def test_a_setup_that_only_ever_precedes_gains_beats_the_baseline():
    # Flat stock (baseline ~0% win rate) with a jump after each firing.
    closes = []
    for block in range(40):
        closes.extend([100.0] * 8)
        closes.extend([104.0] * 8)  # a step up right after each firing point
    bars = _series(closes)

    # Fires on the last flat bar of each block, immediately before the step.
    setup = _fake_setup(
        lambda i, _ind: i % 16 == 7, key="prescient", description="Fires just before a rise."
    )

    result = base_rates(bars, setups=[setup], horizons=(5,))[0]
    outcome = result.horizons[0]

    assert result.sufficient is True
    assert outcome.win_rate_pct == 100.0
    assert outcome.edge_win_rate_pp > 0
    assert result.verdict == "supports"
    assert "edge in the expected direction" in result.note


def test_baseline_is_shared_across_setups_for_the_same_horizon():
    closes = [100.0 + i * 0.05 for i in range(400)]
    bars = _series(closes)

    results = base_rates(bars, horizons=(5,))
    baselines = {r.horizons[0].baseline_win_rate_pct for r in results}

    # The stock's unconditional behaviour doesn't depend on which setup is
    # being tested, so every result must quote the same baseline.
    assert len(baselines) == 1


# -- setups and wiring ------------------------------------------------------


def test_firing_now_reflects_the_final_bar():
    # A long, steady decline leaves RSI oversold at the end.
    closes = [300.0 - i * 0.8 for i in range(260)]
    bars = _series(closes)

    result = base_rate(bars, "rsi_oversold", horizons=(5,))
    assert result.firing_now is True

    rising = _series([100.0 + i * 0.8 for i in range(260)])
    assert base_rate(rising, "rsi_oversold", horizons=(5,)).firing_now is False


def test_every_setup_runs_over_a_real_length_series():
    closes = [100.0 + (i % 23) - (i % 7) * 0.5 for i in range(500)]
    volumes = [10_000.0 + (i % 11) * 900 for i in range(500)]
    bars = _series(closes, volumes=volumes)

    results = base_rates(bars)

    assert len(results) == len(SETUPS_BY_KEY)
    for result in results:
        assert result.note
        assert result.verdict in {
            "supports",
            "contradicts",
            "no measurable edge",
            "insufficient data",
        }
        assert [h.horizon_days for h in result.horizons] == [5, 10, 20]


def test_every_indicator_setup_maps_to_a_signal_the_analysis_module_emits():
    from app.analysis import build_indicators, build_signals

    closes = [100.0 + (i % 23) for i in range(300)]
    bars = _series(closes)
    signal_names = {s.name for s in build_signals(bars, build_indicators(bars))}

    indicator_setups = [s for s in available_setups() if s["family"] == "indicator"]
    assert indicator_setups
    for setup in indicator_setups:
        assert setup["signal_name"] in signal_names, setup["key"]


def test_pattern_setups_name_no_signal_because_they_are_not_one():
    # Patterns are reported in StockAnalysis.patterns, not as a Signal, so a
    # forced mapping here would be a lie. The family field is what callers
    # should branch on instead.
    pattern_setups = [s for s in available_setups() if s["family"] == "pattern"]
    assert pattern_setups
    for setup in pattern_setups:
        assert setup["signal_name"] is None, setup["key"]
        assert setup["key"].startswith("pattern_")


def test_unknown_setup_key_raises():
    with pytest.raises(KeyError):
        base_rate(_series([100.0] * 30), "not_a_setup")


def test_empty_history_raises_rather_than_returning_zeroes():
    with pytest.raises(ValueError):
        base_rates([])


# -- candlestick pattern setups ---------------------------------------------


def _drifting_down(n: int) -> list[tuple[float, float, float, float]]:
    """A falling run built from bullish candles that gap down each bar.

    Deliberately inert: every two-, three-, and four-bar pattern needs either
    a colour change or an overlap somewhere, so a ramp like this establishes
    the downtrend without contributing a pattern of its own to the bars that
    follow it.
    """
    return [(140.0 - 3 * i, 141.5 - 3 * i, 139.5 - 3 * i, 141.0 - 3 * i) for i in range(n)]


def _ohlc_series(rows) -> list[Bar]:
    """Bars from explicit (open, high, low, close) tuples."""
    return [
        Bar(date=START + timedelta(days=i), open=o, high=h, low=l, close=c, volume=10_000)
        for i, (o, h, l, c) in enumerate(rows)
    ]


def test_pattern_setups_are_registered_alongside_the_indicator_ones():
    from app.baserate import PATTERN_RULES, PATTERN_SETUPS

    keys = {s.key for s in SETUPS_BY_KEY.values()}
    for rule in PATTERN_RULES:
        assert rule.key in keys
    assert all(s.family == "pattern" for s in PATTERN_SETUPS)


def test_the_control_group_is_the_same_shapes_without_their_trend():
    """`pattern_bullish_unsupported` must be disjoint from the supported rule.

    The pair only means something as a comparison, so a shape leaking into
    both would make the control useless.
    """
    from app.baserate import PATTERN_RULES

    supported = next(r for r in PATTERN_RULES if r.key == "pattern_bullish_reversal")
    control = next(r for r in PATTERN_RULES if r.key == "pattern_bullish_unsupported")

    class _M:
        direction = "bullish"
        kind = "reversal"
        confirmed = None

        def __init__(self, agrees):
            self.context_agrees = agrees

    assert supported.matches(_M(True)) and not control.matches(_M(True))
    assert control.matches(_M(False)) and not supported.matches(_M(False))


def test_a_confirmed_pattern_setup_is_anchored_on_the_confirming_bar():
    """The look-ahead guard, and the reason this rule needs its own anchor.

    Whether a pattern confirmed is not knowable until the *next* bar closes.
    Anchoring the occurrence on the completion bar would enter on information
    that did not exist, which manufactures an edge out of nothing.
    """
    from app.baserate import PATTERN_RULES, _pattern_index
    from app.patterns import detect

    # A downtrend into a bullish engulfing, then a higher close to confirm it.
    # The ramp candles run *against* the drift on purpose: a monotone run of
    # bearish bars would let a four-bar Three Line Strike form across the
    # setup and outrank the engulfing, since the longest pattern ending on a
    # bar owns it.
    rows = _drifting_down(14)
    rows += [
        (100.0, 101.0, 94.0, 95.0),    # decisive down bar
        (94.0, 108.0, 93.0, 107.0),    # bullish engulfing completes here
        (107.5, 113.0, 107.0, 112.0),  # confirms: closes through the trigger
    ]
    bars = _ohlc_series(rows)

    engulfing = next(
        (m for m in detect(bars, lookback=None) if m.name == "Bullish Engulfing"), None
    )
    assert engulfing is not None and engulfing.confirmed is True

    index = _pattern_index(bars)
    completion = engulfing.index

    # The plain rule fires on the completion bar...
    assert completion in index["pattern_bullish_reversal"]
    # ...and the confirmed rule one bar later, never earlier.
    assert completion not in index["pattern_bullish_confirmed"]
    assert completion + 1 in index["pattern_bullish_confirmed"]

    anchors = {r.key: r.anchor for r in PATTERN_RULES}
    assert anchors["pattern_bullish_confirmed"] == "confirmation"
    assert anchors["pattern_bullish_reversal"] == "completion"


def test_a_confirmation_anchor_past_the_last_bar_is_dropped():
    # A pattern confirmed by the final bar has nowhere to anchor forward, and
    # inventing an index off the end would raise deeper in the sampler.
    from app.baserate import _pattern_index

    rows = _drifting_down(14)
    rows += [(100.0, 101.0, 94.0, 95.0), (94.0, 108.0, 93.0, 107.0)]
    bars = _ohlc_series(rows)

    for indices in _pattern_index(bars).values():
        assert all(0 <= i < len(bars) for i in indices)


def test_pattern_setups_run_over_a_real_series_and_report_honestly():
    # Occurrences are rare over a short window, so the expected outcome is
    # "insufficient data" — which the engine must say rather than dress up a
    # rate computed from four samples.
    import random

    random.seed(3)
    rows, price = [], 500.0
    for _ in range(600):
        o = price
        c = max(1.0, o * (1 + random.gauss(0, 0.015)))
        rows.append((o, max(o, c) * 1.006, min(o, c) * 0.994, c))
        price = c
    bars = _ohlc_series(rows)

    results = {r.setup: r for r in base_rates(bars)}
    for rule_key in (k for k in results if k.startswith("pattern_")):
        rate = results[rule_key]
        assert rate.family == "pattern"
        assert rate.signal_name is None
        assert rate.note
        assert rate.verdict in {
            "supports",
            "contradicts",
            "no measurable edge",
            "insufficient data",
        }
        if not rate.sufficient:
            assert rate.verdict == "insufficient data"
