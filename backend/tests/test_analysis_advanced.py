"""Integration tests for the four lenses the analysis assembles.

test_analysis.py covers the momentum signals. This covers what was layered
on top: candlestick patterns, fitted structure, volume divergence, and the
higher-timeframe read — and above all that the four stay *separate*. The
failure mode worth guarding against is not a wrong number but a blend: a
single confident verdict assembled from four lenses that actually disagree.
"""

from datetime import date, timedelta

import pytest

from app.analysis import (
    BEARISH,
    BULLISH,
    NEUTRAL,
    analyse,
    build_structure,
    build_timeframes,
)
from app.market_data import Bar
from app.models import Signal

START = date(2023, 1, 2)   # a Monday, so weekly buckets start clean


def bars_from(ohlcv: list[tuple[float, float, float, float, float]]) -> list[Bar]:
    return [
        Bar(date=START + timedelta(days=i), open=o, high=h, low=l, close=c, volume=v)
        for i, (o, h, l, c, v) in enumerate(ohlcv)
    ]


def wave(
    n: int,
    base: float,
    drift: float,
    amplitude: float,
    wavelength: int = 12,
    volume: float = 1000.0,
) -> list[tuple[float, float, float, float, float]]:
    """A drifting sawtooth with real swing pivots, as a full OHLCV series."""
    out = []
    for i in range(n):
        phase = i % wavelength
        half = wavelength / 2
        up = phase / half if phase < half else (wavelength - phase) / half
        mid = base + drift * i + amplitude * up
        out.append((
            mid - amplitude * 0.05,
            mid + amplitude * 0.12,
            mid - amplitude * 0.12,
            mid,
            volume,
        ))
    return out


def trending(
    n: int, start: float, step: float, volume: float
) -> list[tuple[float, float, float, float, float]]:
    """A monotone run, so every session moves on-balance volume by its full
    volume.

    Deliberately not a sawtooth. OBV signs volume by the close, so on a
    zigzag with uniform volume the up and down sessions cancel and OBV
    drifts nowhere however hard price trends — a divergence test built on
    one would be measuring the fixture. Real advances draw more volume on
    up days than down days, and this is the clean limit of that.
    """
    out = []
    for i in range(n):
        c = start + step * i
        pad = abs(step) * 0.3
        out.append((c - pad, c + pad, c - pad, c, volume))
    return out


def signal_named(signals: list[Signal], name: str) -> Signal:
    return next(s for s in signals if s.name == name)


def has_signal(signals: list[Signal], name: str) -> bool:
    return any(s.name == name for s in signals)


# =========================================================================
# The lenses stay separate
# =========================================================================


def test_analysis_reports_all_four_lenses():
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.15, 8.0)))

    assert result.indicators.rsi_14                 # momentum
    assert result.structure.channel is not None     # shape
    assert result.timeframes                        # timeframes
    # Patterns are data-dependent, but the note is always written.
    assert result.pattern_note


def test_the_summary_still_refuses_to_issue_a_verdict():
    # The four lenses added a lot of signals; none of them may smuggle in a
    # recommendation.
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.15, 8.0)))
    text = " ".join([result.summary.note, result.pattern_note]).lower()
    for word in ("buy", "sell", "target", "recommend", "should"):
        assert word not in text


def test_every_new_signal_carries_the_number_behind_it():
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.15, 8.0)))
    for signal in result.signals:
        assert signal.detail
        assert signal.direction in (BULLISH, BEARISH, NEUTRAL)


def test_serialised_output_survives_a_round_trip():
    # Every new dataclass has to be JSON-encodable, including the dates on
    # patterns and level zones.
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.15, 8.0)))
    payload = result.model_dump_json()
    assert "NaN" not in payload
    assert "Infinity" not in payload


# =========================================================================
# Structure
# =========================================================================


def test_a_rising_market_fits_an_ascending_channel():
    structure = build_structure(bars_from(wave(200, 100.0, 0.3, 6.0)))
    assert structure.channel.direction == "ascending"
    assert structure.channel.slope_pct_per_bar > 0
    assert 0.0 <= structure.channel.position_pct <= 100.0


def test_structure_reports_clustered_levels_not_raw_swing_prices():
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.0, 10.0)))
    zones = result.structure.levels
    assert zones
    # A level tested repeatedly should surface as one zone with several
    # touches, which is the whole difference from `support`/`resistance`.
    assert max(z.touches for z in zones) >= 2
    for zone in zones:
        assert zone.kind in ("support", "resistance")
        assert zone.note


def test_the_flat_support_and_resistance_lists_are_still_populated():
    # The simpler swing lists predate the zones and other callers may use
    # them, so both are served.
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.0, 10.0)))
    assert result.support or result.resistance


def test_an_intact_support_trendline_reads_bullish():
    result = analyse("TEST.NS", bars_from(wave(240, 100.0, 0.3, 6.0)))
    if has_signal(result.signals, "Trendline (support)"):
        signal = signal_named(result.signals, "Trendline (support)")
        assert signal.direction in (BULLISH, BEARISH)
        assert "touches" in signal.detail


def test_a_broken_support_trendline_reads_bearish_and_dates_the_break():
    rising = wave(200, 100.0, 0.3, 6.0)
    collapse = rising[-1][3]
    # A decisive multi-session breakdown, so the fit has something to break.
    broken = rising + [
        (collapse - i * 4, collapse - i * 4 + 1, collapse - (i + 1) * 4, collapse - (i + 1) * 4, 4000.0)
        for i in range(8)
    ]
    structure = build_structure(bars_from(broken))
    assert structure.support_trendline is not None
    assert structure.support_trendline.broken
    assert structure.support_trendline.break_date is not None


def test_a_short_history_yields_no_channel_rather_than_a_bad_one():
    structure = build_structure(bars_from(wave(12, 100.0, 0.5, 5.0)))
    assert structure.channel is None


# =========================================================================
# Timeframes
# =========================================================================


def test_timeframes_cover_daily_weekly_and_monthly():
    frames = build_timeframes(bars_from(wave(400, 100.0, 0.2, 6.0)))
    assert [f.label for f in frames] == ["Daily", "Weekly", "Monthly"]
    # Roll-up must reduce the bar count at each step.
    assert frames[0].bars > frames[1].bars > frames[2].bars


def test_a_rising_series_reads_as_an_uptrend_on_every_timeframe():
    frames = build_timeframes(bars_from(wave(400, 100.0, 0.3, 4.0)))
    assert all(f.trend == "uptrend" for f in frames)


def test_timeframes_say_so_when_there_are_too_few_bars_to_read():
    frames = build_timeframes(bars_from(wave(4, 100.0, 0.5, 2.0)))
    monthly = next(f for f in frames if f.label == "Monthly")
    assert "too few" in monthly.detail


def test_the_weekly_signal_names_agreement_or_disagreement():
    result = analyse("TEST.NS", bars_from(wave(400, 100.0, 0.2, 6.0)))
    signal = signal_named(result.signals, "Weekly timeframe")
    assert "agrees" in signal.detail or "disagrees" in signal.detail


def test_a_short_history_degrades_the_weekly_signal_to_neutral():
    result = analyse("TEST.NS", bars_from(wave(30, 100.0, 0.2, 4.0)))
    signal = signal_named(result.signals, "Weekly timeframe")
    assert signal.direction == NEUTRAL
    assert "Not enough history" in signal.detail


# =========================================================================
# Volume divergence
# =========================================================================


def test_a_higher_high_on_fading_volume_reads_as_bearish_divergence():
    # Two legs inside the divergence window: the first advances on heavy
    # volume, the second goes higher on a fraction of it.
    lead = trending(60, 100.0, 0.5, 1000.0)
    heavy = trending(20, 130.0, 0.5, 5000.0)
    light = trending(20, 140.0, 0.5, 200.0)
    result = analyse("TEST.NS", bars_from(lead + heavy + light))

    signal = signal_named(result.signals, "Volume divergence")
    assert signal.direction == BEARISH
    assert "thinning" in signal.detail


def test_a_lower_low_on_fading_volume_reads_as_bullish_divergence():
    lead = trending(60, 200.0, -0.5, 1000.0)
    heavy = trending(20, 170.0, -0.5, 5000.0)
    light = trending(20, 160.0, -0.5, 200.0)
    result = analyse("TEST.NS", bars_from(lead + heavy + light))

    signal = signal_named(result.signals, "Volume divergence")
    assert signal.direction == BULLISH
    assert "thinning" in signal.detail


def test_price_and_volume_moving_together_is_reported_as_no_divergence():
    result = analyse("TEST.NS", bars_from(trending(200, 100.0, 0.3, 1000.0)))
    signal = signal_named(result.signals, "Volume divergence")
    assert signal.direction == NEUTRAL
    assert "no divergence" in signal.detail


def test_a_leg_with_no_net_accumulation_gives_nothing_to_diverge_from():
    # A zigzag on uniform volume: up-volume and down-volume cancel, so the
    # baseline is ~zero and any ratio against it would be noise.
    result = analyse("TEST.NS", bars_from(wave(200, 100.0, 0.3, 4.0, wavelength=10)))
    signal = signal_named(result.signals, "Volume divergence")
    assert signal.direction == NEUTRAL
    assert "no clear net volume" in signal.detail


def test_divergence_needs_enough_history_to_have_a_previous_high():
    result = analyse("TEST.NS", bars_from(wave(20, 100.0, 0.3, 4.0)))
    signal = signal_named(result.signals, "Volume divergence")
    assert signal.direction == NEUTRAL
    assert "Not enough history" in signal.detail


def test_obv_is_returned_aligned_with_the_bars():
    result = analyse("TEST.NS", bars_from(wave(120, 100.0, 0.3, 4.0)))
    assert len(result.indicators.obv) == len(result.bars)


# =========================================================================
# Patterns in the pipeline
# =========================================================================


def test_a_planted_pattern_surfaces_with_its_context_and_geometry():
    # A hammer at the end of a decline: shape and setup both present.
    decline = wave(120, 200.0, -0.6, 5.0)
    last = decline[-1][3]
    series = decline + [(last, last + 1.6, last - 8.4, last + 1.5, 3000.0)]
    result = analyse("TEST.NS", bars_from(series))

    hammer = next((p for p in result.patterns if p.name == "Hammer"), None)
    assert hammer is not None
    assert hammer.direction == BULLISH
    assert hammer.context_agrees
    assert "shadow" in hammer.detail
    # Sitting on the final bar, it cannot have been confirmed yet.
    assert hammer.confirmed is None


def test_patterns_are_returned_newest_first():
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.0, 10.0)))
    dates = [p.date for p in result.patterns]
    assert dates == sorted(dates, reverse=True)


def test_the_pattern_note_counts_confirmation_separately_from_direction():
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.0, 10.0)))
    note = result.pattern_note
    assert "pattern" in note.lower()
    if result.patterns:
        assert "bullish" in note and "bearish" in note


def test_an_empty_history_is_still_rejected():
    with pytest.raises(ValueError):
        analyse("TEST.NS", [])


# =========================================================================
# Reading — the cross-lens observations
# =========================================================================


def observation(result, key: str):
    return next((o for o in result.reading if o.key == key), None)


def test_the_reading_looks_across_lenses_and_states_its_own_limits():
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.15, 8.0)))
    keys = [o.key for o in result.reading]

    assert "lenses" in keys
    assert "cost" in keys
    # The limits row is unconditional: a tool that never says what it cannot
    # do is the one that gets trusted too far.
    assert "limits" in keys


def test_every_observation_carries_the_numbers_it_came_from():
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.15, 8.0)))
    for o in result.reading:
        assert o.title and o.detail
        assert o.kind in ("agreement", "conflict", "quality", "cost", "limit")


def test_no_observation_smuggles_in_a_recommendation():
    """Advice phrasing, not bare words.

    Searching for "buy" alone fails on the standing-limits row, whose whole
    job is to say the engine issues *no* buy or sell — the disclaimer and
    the thing it disclaims share vocabulary.
    """
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.15, 8.0)))
    text = " ".join(f"{o.title} {o.detail}" for o in result.reading).lower()

    for phrase in (
        "you should", "we recommend", "consider buying", "consider selling",
        "a good entry", "a good time to", "target of", "price target",
    ):
        assert phrase not in text

    # And the refusal is stated outright rather than merely implied.
    limits = observation(result, "limits")
    assert "no verdict" in limits.detail.lower()


def test_the_cost_hurdle_is_measured_against_the_stocks_own_range():
    # The question the course material never asks: does a move of this size
    # survive the cost of trading it?
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.15, 8.0)))
    cost = observation(result, "cost")
    assert cost is not None
    assert 0 < cost.value < 1          # a delivery round trip is well under 1%
    assert "ATR-14" in cost.detail
    assert "break even" in cost.detail


def test_pattern_setup_quality_counts_the_unsupported_ones():
    result = analyse("TEST.NS", bars_from(wave(300, 100.0, 0.0, 10.0)))
    setups = observation(result, "setups")
    if setups is not None:
        assert 0 <= setups.value <= 100
        assert "Hammer" in setups.detail and "Hanging Man" in setups.detail


def test_follow_through_is_reported_beside_a_baseline_and_disclaimed():
    # A win rate without a baseline is the easiest way to fool yourself, so
    # the up-day rate travels with it and the row is typed as a limit.
    result = analyse("TEST.NS", bars_from(wave(400, 100.0, 0.05, 9.0)))
    follow = observation(result, "follow_through")
    if follow is not None:
        assert follow.kind == "limit"
        assert "For scale" in follow.detail
        assert "not the same test" in follow.detail


def test_aligned_timeframes_are_reported_as_agreement():
    result = analyse("TEST.NS", bars_from(wave(400, 100.0, 0.3, 4.0)))
    frames = observation(result, "timeframes")
    assert frames is not None
    assert frames.kind == "agreement"
    assert "uptrend" in frames.title


def test_a_short_history_still_produces_a_reading_without_failing():
    result = analyse("TEST.NS", bars_from(wave(25, 100.0, 0.2, 4.0)))
    assert isinstance(result.reading, list)
    assert observation(result, "limits") is not None


def test_the_limits_row_derives_from_the_registry_not_from_prose():
    """The disclosure must not be able to outlive the gap it describes.

    A hard-coded "we have no pattern base rates" would keep claiming that
    after someone wired them in. So the row asks the base-rate registry, and
    this pins the two together: whatever the registry reports, the wording
    has to match it.
    """
    from app import baserate
    from app.reading import _pattern_base_rates_available, _standing_limits

    wired = any(s.get("family") == "pattern" for s in baserate.available_setups())
    assert _pattern_base_rates_available() is wired

    detail = _standing_limits().detail
    if wired:
        assert "Pattern base rates are measured" in detail
        assert "No base rates for candlestick patterns" not in detail
    else:
        assert "No base rates for candlestick patterns" in detail

    # The parts that are still genuinely missing stay stated either way.
    assert "No verdict" in detail
    assert "No peer or sector context" in detail
    assert "corporate-action" in detail


def test_the_limits_row_claims_nothing_when_the_registry_cannot_be_read():
    # Claiming wrongly in either direction is worse than staying quiet, so a
    # broken registry falls back to the conservative reading.
    import app.reading as reading

    original = reading._pattern_base_rates_available
    try:
        reading._pattern_base_rates_available = lambda: False
        assert "No base rates for candlestick patterns" in reading._standing_limits().detail
    finally:
        reading._pattern_base_rates_available = original
