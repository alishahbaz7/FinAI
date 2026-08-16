"""Tests for the base-rate engine.

Synthetic bar series throughout — a real price history would make the
expected numbers unverifiable by hand, which defeats the point.
"""

from datetime import date, timedelta

import pytest

from app.baserate import (
    MIN_OCCURRENCES,
    SETUPS,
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


def test_a_short_history_still_gets_a_real_baseline():
    # A recently listed company has fewer bars than the 200-bar warmup. The
    # baseline must not silently collapse to zero samples, which would make
    # every edge a comparison against nothing.
    closes = [100.0 + (i % 9) * 0.7 for i in range(191)]
    bars = _series(closes)

    result = base_rates(bars, horizons=(5,))[0]

    assert result.horizons[0].baseline_samples > 50
    assert result.horizons[0].baseline_win_rate_pct >= 0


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

    assert len(results) == len(SETUPS)
    for result in results:
        assert result.note
        assert result.verdict in {
            "supports",
            "contradicts",
            "no measurable edge",
            "insufficient data",
        }
        assert [h.horizon_days for h in result.horizons] == [1, 5, 20, 60, 120]


def test_every_setup_maps_to_a_signal_the_analysis_module_emits():
    from app.analysis import build_indicators, build_signals

    closes = [100.0 + (i % 23) for i in range(300)]
    bars = _series(closes)
    signal_names = {s.name for s in build_signals(bars, build_indicators(bars))}

    # Candlestick setups mirror no indicator signal by design, so only the
    # indicator family is checked for the mapping.
    for setup in available_setups():
        if setup["signal_name"] is None:
            assert setup["key"].startswith("candle_"), setup["key"]
            continue
        assert setup["signal_name"] in signal_names, setup["key"]


def test_unknown_setup_key_raises():
    with pytest.raises(KeyError):
        base_rate(_series([100.0] * 30), "not_a_setup")


def test_empty_history_raises_rather_than_returning_zeroes():
    with pytest.raises(ValueError):
        base_rates([])


# -- API --------------------------------------------------------------------


def _client(monkeypatch, bars):
    from fastapi.testclient import TestClient

    from app import market_data
    from app.main import app

    monkeypatch.setattr(market_data, "get_bars", lambda *a, **k: bars)
    return TestClient(app)


def test_setups_endpoint_lists_every_measurable_setup():
    from fastapi.testclient import TestClient

    from app.main import app

    response = TestClient(app).get("/api/baserates/setups")
    assert response.status_code == 200
    assert {s["key"] for s in response.json()} == set(SETUPS_BY_KEY)


def test_symbol_endpoint_returns_base_rates_strongest_evidence_first(monkeypatch):
    bars = _series([100.0 + (i % 23) - (i % 7) * 0.5 for i in range(500)])
    response = _client(monkeypatch, bars).get("/api/baserates/RELIANCE.NS")

    assert response.status_code == 200
    body = response.json()
    assert len(body) == len(SETUPS)

    # Unmeasurable setups sort last however large their apparent gap.
    sufficiency = [r["sufficient"] for r in body]
    assert sufficiency == sorted(sufficiency, reverse=True)


def test_symbol_endpoint_can_filter_to_setups_firing_now(monkeypatch):
    bars = _series([300.0 - i * 0.8 for i in range(300)])
    response = _client(monkeypatch, bars).get(
        "/api/baserates/FALLING.NS", params={"firing_only": True}
    )

    assert response.status_code == 200
    body = response.json()
    assert body  # a sustained decline fires something
    assert all(r["firing_now"] for r in body)


def test_symbol_endpoint_404s_when_there_is_no_history(monkeypatch):
    response = _client(monkeypatch, []).get("/api/baserates/NOSUCH.NS")
    assert response.status_code == 404


def test_candlestick_patterns_are_registered_as_measurable_setups():
    # A hammer with no measured hit rate is folklore. Every formation in the
    # cheat sheet is base-rateable through the same machinery.
    from app.baserate import CANDLE_SETUPS
    from app.candlesticks import PATTERNS

    assert len(CANDLE_SETUPS) == len(PATTERNS)
    assert all(s.key.startswith("candle_") for s in CANDLE_SETUPS)
    assert all(s.signal_name is None for s in CANDLE_SETUPS)


def test_candlestick_setups_can_be_measured_over_a_real_series():
    from app.baserate import CANDLE_SETUPS

    closes = [100.0 + (i % 17) - (i % 5) * 0.8 for i in range(600)]
    bars = _series(closes)
    results = base_rates(bars, setups=list(CANDLE_SETUPS)[:6], horizons=(5,))

    assert len(results) == 6
    for r in results:
        assert r.verdict in {"supports", "contradicts", "no measurable edge", "insufficient data"}


# -- conditioned candlestick setups -----------------------------------------


def test_conditioning_narrows_the_setup_family():
    from app.baserate import CONDITION_LEVELS, conditioned_candle_setups

    raw = conditioned_candle_setups("raw")
    trend = conditioned_candle_setups("trend")
    # Neutral formations make no directional claim, so there is no "right"
    # trend for them and they drop out once conditioning starts.
    assert len(raw) > len(trend)
    assert all(s.direction != "neutral" for s in trend)
    assert set(CONDITION_LEVELS) == {"raw", "trend", "trend_volume", "trend_volume_extreme"}


def test_an_unknown_condition_level_is_rejected():
    from app.baserate import conditioned_candle_setups

    with pytest.raises(ValueError, match="unknown condition level"):
        conditioned_candle_setups("at_support_on_a_tuesday")


def test_each_condition_fires_no_more_often_than_the_looser_one():
    # The whole point of the study: conditioning is a strict filter, so a
    # tighter level can never produce more occurrences than a looser one.
    from app.baserate import _indicators, _occurrences, conditioned_candle_setups

    closes = [100.0 + (i % 19) - (i % 7) * 1.1 for i in range(700)]
    volumes = [10_000.0 * (2.2 if i % 11 == 0 else 0.8) for i in range(700)]
    bars = _series(closes, volumes=volumes)
    ind = _indicators(bars)

    by_level = {}
    for level in ("raw", "trend", "trend_volume", "trend_volume_extreme"):
        counts = {}
        for setup in conditioned_candle_setups(level):
            key = setup.key.split("__")[0]
            counts[key] = len(_occurrences(setup, ind))
        by_level[level] = counts

    for key in by_level["trend"]:
        assert by_level["trend"][key] <= by_level["raw"][key], key
        assert by_level["trend_volume"][key] <= by_level["trend"][key], key
        assert by_level["trend_volume_extreme"][key] <= by_level["trend_volume"][key], key


def test_volume_confirmation_actually_filters_on_volume():
    from app.baserate import _volume_ratio

    quiet = _series([100.0 + (i % 5) for i in range(60)], volumes=[1_000.0] * 60)
    assert _volume_ratio(quiet, 40) == pytest.approx(1.0, abs=0.2)

    spike = _series([100.0 + (i % 5) for i in range(60)], volumes=[1_000.0] * 59 + [10_000.0])
    assert _volume_ratio(spike, 59) > 5
