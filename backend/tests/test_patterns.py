"""Pattern detection tests.

Bars are hand-built rather than fetched: a pattern test is only meaningful
if the geometry is exactly what the test says it is, and real price history
never gives you a textbook Morning Star to assert on.

The recurring theme is context. Several tests exist purely to pin down that
the same shape gets a different name depending on the trend it interrupts —
the distinction the course's Q13–Q20 turn on, and the one a naive detector
gets wrong.
"""

from datetime import date, timedelta

import pytest

from app.market_data import Bar
from app.patterns import (
    BEARISH,
    BULLISH,
    CONTINUATION,
    DOWNTREND,
    NEUTRAL,
    REVERSAL,
    SIDEWAYS,
    UPTREND,
    Geometry,
    detect,
    summarize,
    trend_before,
)

START = date(2024, 1, 1)


def bars(*ohlc: tuple[float, float, float, float], volume: float = 1000.0) -> list[Bar]:
    """Bars from (open, high, low, close) tuples, one calendar day apart."""
    return [
        Bar(date=START + timedelta(days=i), open=o, high=h, low=l, close=c, volume=volume)
        for i, (o, h, l, c) in enumerate(ohlc)
    ]


def ramp(n: int, start: float, step: float) -> list[tuple[float, float, float, float]]:
    """A drifting run that establishes trend context and nothing else.

    Every bar is the same colour, gaps clear of the last, and carries a
    mid-sized body. That combination is deliberately inert: two-, three-,
    and four-bar patterns all need either a colour change or an overlap
    somewhere, and every one-bar shape needs an extreme body-to-range
    ratio — so a ramp built this way cannot contribute a pattern of its own
    to a test about the bars that follow it.

    Note the inversion: the candles run *against* the drift (bullish bodies
    while the series falls), because each bar gaps past the previous close.
    """
    body = abs(step) / 3
    pad = abs(step) / 6
    out = []
    for i in range(n):
        o = start + step * i
        c = o - body if step > 0 else o + body
        lo, hi = min(o, c), max(o, c)
        out.append((o, hi + pad, lo - pad, c))
    return out


def names(matches) -> list[str]:
    return [m.name for m in matches]


def find(matches, name: str):
    return next((m for m in matches if m.name == name), None)


# =========================================================================
# Geometry
# =========================================================================


def test_geometry_decomposes_a_bar_into_body_and_shadows():
    g = Geometry(Bar(date=START, open=100.0, high=110.0, low=95.0, close=105.0, volume=0))
    assert g.body == pytest.approx(5.0)
    assert g.span == pytest.approx(15.0)
    assert g.upper_shadow == pytest.approx(5.0)   # 110 - 105
    assert g.lower_shadow == pytest.approx(5.0)   # 100 - 95
    assert g.is_bullish and not g.is_bearish
    assert g.midpoint == pytest.approx(102.5)


def test_geometry_of_a_zero_range_bar_reports_zero_rather_than_dividing_by_zero():
    # A circuit-locked session can print open == high == low == close.
    g = Geometry(Bar(date=START, open=50.0, high=50.0, low=50.0, close=50.0, volume=0))
    assert g.span == 0
    assert g.body_share == 0.0
    assert g.upper_share == 0.0
    assert g.lower_share == 0.0


def test_shadow_to_body_is_infinite_for_a_bodyless_candle():
    g = Geometry(Bar(date=START, open=100.0, high=105.0, low=95.0, close=100.0, volume=0))
    assert g.shadow_to_body(g.lower_shadow) == float("inf")


# =========================================================================
# Trend context
# =========================================================================


def test_trend_before_classifies_direction_and_excludes_the_pattern_bar():
    rising = bars(*ramp(12, 100.0, 2.0))
    trend, slope = trend_before(rising, len(rising) - 1)
    assert trend == UPTREND
    assert slope > 0

    falling = bars(*ramp(12, 130.0, -2.0))
    trend, slope = trend_before(falling, len(falling) - 1)
    assert trend == DOWNTREND
    assert slope < 0


def test_trend_before_calls_a_flat_series_sideways():
    flat = bars(*[(100.0, 101.0, 99.0, 100.0)] * 12)
    trend, slope = trend_before(flat, len(flat) - 1)
    assert trend == SIDEWAYS
    assert slope == pytest.approx(0.0, abs=1e-9)


def test_trend_before_needs_a_few_bars_to_have_an_opinion():
    assert trend_before(bars((100.0, 101.0, 99.0, 100.0)), 0) == (SIDEWAYS, 0.0)


# =========================================================================
# Context decides the name — the point of Q13–Q20
# =========================================================================

# Long lower shadow, small body at the top, nothing above: the shape shared
# by the Hammer and the Hanging Man.
HAMMER_SHAPE = (100.0, 101.6, 91.6, 101.5)


def test_the_hammer_shape_is_a_hammer_after_a_decline():
    series = bars(*ramp(12, 140.0, -3.0), HAMMER_SHAPE)
    match = find(detect(series), "Hammer")
    assert match is not None
    assert match.direction == BULLISH
    assert match.kind == REVERSAL
    assert match.context_agrees
    assert "Hanging Man" not in names(detect(series))


def test_the_same_shape_is_a_hanging_man_after_a_rise():
    series = bars(*ramp(12, 70.0, 3.0), HAMMER_SHAPE)
    match = find(detect(series), "Hanging Man")
    assert match is not None
    assert match.direction == BEARISH
    assert match.context_agrees
    assert "Hammer" not in names(detect(series))


def test_a_hammer_in_a_flat_stretch_is_reported_but_flagged_as_unsupported():
    # The shape is real; the setup a reversal needs is not. Reporting it
    # with context_agrees false beats both dropping it and dressing it up.
    series = bars(*[(100.0, 101.0, 99.0, 100.0)] * 12, HAMMER_SHAPE)
    match = find(detect(series), "Hammer")
    assert match is not None
    assert not match.context_agrees
    assert match.strength < 0.5


INVERTED_SHAPE = (100.0, 110.0, 99.9, 101.5)


def test_the_inverted_shape_is_a_shooting_star_after_a_rise():
    series = bars(*ramp(12, 70.0, 3.0), INVERTED_SHAPE)
    match = find(detect(series), "Shooting Star")
    assert match is not None
    assert match.direction == BEARISH


def test_the_same_inverted_shape_is_an_inverted_hammer_after_a_decline():
    series = bars(*ramp(12, 140.0, -3.0), INVERTED_SHAPE)
    match = find(detect(series), "Inverted Hammer")
    assert match is not None
    assert match.direction == BULLISH


# =========================================================================
# Single-bar shapes
# =========================================================================


def test_doji_is_neutral_not_bullish_or_bearish():
    series = bars(*ramp(12, 100.0, 1.0), (110.0, 115.0, 105.0, 110.05))
    match = find(detect(series), "Doji")
    assert match is not None
    assert match.direction == NEUTRAL
    assert match.trigger is None


def test_dragonfly_and_gravestone_doji_carry_a_direction():
    dragonfly = bars(*ramp(12, 140.0, -3.0), (100.0, 100.2, 90.0, 100.0))
    match = find(detect(dragonfly), "Dragonfly Doji")
    assert match is not None and match.direction == BULLISH

    gravestone = bars(*ramp(12, 70.0, 3.0), (100.0, 110.0, 99.8, 100.0))
    match = find(detect(gravestone), "Gravestone Doji")
    assert match is not None and match.direction == BEARISH


def test_marubozu_has_no_shadows_and_reads_as_continuation():
    # A falling ramp so the preceding candle is bullish too: a big bullish
    # bar after a *bearish* one is a kicker or an engulfing, and those
    # outrank a one-bar shape. Isolating the marubozu means giving the
    # two-bar detectors nothing to bite on.
    series = bars(*ramp(12, 120.0, -1.0), (110.0, 120.1, 109.9, 120.0))
    match = find(detect(series), "Bullish Marubozu")
    assert match is not None
    assert match.kind == CONTINUATION
    assert match.direction == BULLISH


def test_marubozu_is_ignored_when_its_body_is_small_against_recent_volatility():
    # Shadowless but tiny: a 0.1-wide body among 20-wide bars is noise, and
    # measuring against ATR rather than rupees is what catches that.
    noisy = [(100.0 + i, 120.0 + i, 80.0 + i, 110.0 + i) for i in range(20)]
    series = bars(*noisy, (100.0, 100.1, 100.0, 100.1))
    assert "Bullish Marubozu" not in names(detect(series))


def test_spinning_top_needs_shadows_on_both_sides():
    series = bars(*ramp(12, 100.0, 1.0), (110.0, 116.0, 104.0, 112.0))
    match = find(detect(series), "Spinning Top")
    assert match is not None
    assert match.direction == NEUTRAL


# =========================================================================
# Two-bar patterns
# =========================================================================


def test_bullish_engulfing_needs_the_second_body_to_swallow_the_first():
    series = bars(*ramp(12, 140.0, -3.0), (105.0, 106.0, 100.0, 101.0), (99.0, 108.0, 98.0, 107.0))
    match = find(detect(series), "Bullish Engulfing")
    assert match is not None
    assert match.direction == BULLISH
    assert match.context_agrees


def test_bearish_engulfing_in_a_downtrend_is_still_reported_but_context_disagrees():
    # Q22 puts a Bearish Engulfing "at the top of an uptrend". Inside a
    # decline the shape still forms, with no top left to reverse.
    series = bars(*ramp(12, 140.0, -3.0), (100.0, 106.0, 99.0, 105.0), (107.0, 108.0, 97.0, 98.0))
    match = find(detect(series), "Bearish Engulfing")
    assert match is not None
    assert not match.context_agrees


def test_harami_sits_wholly_inside_the_previous_body():
    series = bars(*ramp(12, 140.0, -3.0), (110.0, 111.0, 99.0, 100.0), (103.0, 106.0, 102.0, 105.0))
    match = find(detect(series), "Bullish Harami")
    assert match is not None
    # Weaker than an engulfing by construction: momentum stalled, nothing
    # has turned yet.
    assert match.strength < 0.55


def test_engulfing_is_preferred_over_harami_for_the_same_pair():
    # The two are mutually exclusive; this guards the ordering in DETECTORS
    # rather than the geometry.
    series = bars(*ramp(12, 140.0, -3.0), (105.0, 106.0, 100.0, 101.0), (99.0, 108.0, 98.0, 107.0))
    found = names(detect(series))
    assert "Bullish Engulfing" in found
    assert "Bullish Harami" not in found


def test_piercing_line_recovers_past_the_midpoint_but_not_the_open():
    series = bars(*ramp(12, 140.0, -3.0), (110.0, 111.0, 99.0, 100.0), (98.0, 106.0, 97.0, 106.0))
    match = find(detect(series), "Piercing Line")
    assert match is not None
    assert match.direction == BULLISH


def test_a_full_recovery_is_engulfing_not_piercing():
    series = bars(*ramp(12, 140.0, -3.0), (110.0, 111.0, 99.0, 100.0), (98.0, 112.0, 97.0, 111.0))
    found = names(detect(series))
    assert "Bullish Engulfing" in found
    assert "Piercing Line" not in found


def test_dark_cloud_cover_gives_back_past_the_midpoint():
    series = bars(*ramp(12, 70.0, 3.0), (100.0, 111.0, 99.0, 110.0), (112.0, 113.0, 103.0, 104.0))
    match = find(detect(series), "Dark Cloud Cover")
    assert match is not None
    assert match.direction == BEARISH


def test_kicker_requires_a_gap_clear_of_the_previous_body():
    series = bars(*ramp(12, 140.0, -3.0), (110.0, 111.0, 100.0, 101.0), (112.0, 120.0, 111.5, 119.0))
    match = find(detect(series), "Bullish Kicker")
    assert match is not None
    assert match.strength >= 0.85


def test_an_overlapping_reversal_is_engulfing_not_a_kicker():
    series = bars(*ramp(12, 140.0, -3.0), (110.0, 111.0, 100.0, 101.0), (100.5, 115.0, 100.0, 114.0))
    found = names(detect(series))
    assert "Bullish Kicker" not in found
    assert "Bullish Engulfing" in found


def test_tweezer_bottom_matches_two_sessions_holding_the_same_low():
    series = bars(*ramp(12, 140.0, -3.0), (104.0, 105.0, 100.0, 101.0), (101.5, 106.0, 100.0, 105.5))
    match = find(detect(series), "Tweezer Bottom")
    assert match is not None
    assert match.direction == BULLISH


# =========================================================================
# Three- and four-bar patterns
# =========================================================================


def test_morning_star_closes_back_past_the_first_bodys_midpoint():
    series = bars(
        *ramp(12, 140.0, -3.0),
        (110.0, 111.0, 99.0, 100.0),   # decisive sell-off
        (97.0, 98.0, 95.0, 97.5),      # small-bodied pause, body below 100
        (99.0, 108.0, 98.0, 107.0),    # close above midpoint 105
    )
    match = find(detect(series), "Morning Star")
    assert match is not None
    assert match.direction == BULLISH
    assert match.bars_spanned == 3


def test_morning_doji_star_is_named_for_its_doji_middle():
    series = bars(
        *ramp(12, 140.0, -3.0),
        (110.0, 111.0, 99.0, 100.0),
        (97.0, 98.0, 96.0, 97.05),     # doji
        (99.0, 108.0, 98.0, 107.0),
    )
    found = names(detect(series))
    assert "Morning Doji Star" in found
    assert "Morning Star" not in found


def test_evening_star_mirrors_the_morning_star():
    series = bars(
        *ramp(12, 70.0, 3.0),
        (100.0, 111.0, 99.0, 110.0),
        (112.0, 114.0, 111.5, 112.5),
        (111.0, 112.0, 102.0, 103.0),
    )
    match = find(detect(series), "Evening Star")
    assert match is not None
    assert match.direction == BEARISH


def test_abandoned_baby_is_preferred_over_a_plain_star_when_both_gaps_clear():
    # Gaps that clear the neighbours' shadows entirely, not just their
    # bodies — the stricter reading wins.
    series = bars(
        *ramp(12, 140.0, -3.0),
        (110.0, 111.0, 100.0, 101.0),
        (96.0, 97.0, 95.0, 96.05),      # whole range below the prior low
        (99.0, 108.0, 98.0, 107.0),     # low above the doji's high
    )
    found = names(detect(series))
    assert "Bullish Abandoned Baby" in found
    assert "Morning Star" not in found
    assert "Morning Doji Star" not in found


def test_three_white_soldiers_march_up_with_full_bodies():
    series = bars(
        *ramp(12, 140.0, -3.0),
        (100.0, 106.0, 99.5, 105.0),
        (102.0, 111.0, 101.5, 110.0),
        (107.0, 116.0, 106.5, 115.0),
    )
    match = find(detect(series), "Three White Soldiers")
    assert match is not None
    assert match.direction == BULLISH
    # Lifting off a decline, the course's answer key calls this a reversal.
    assert match.kind == REVERSAL


def test_three_white_soldiers_inside_an_uptrend_read_as_continuation():
    series = bars(
        *ramp(12, 70.0, 3.0),
        (100.0, 106.0, 99.5, 105.0),
        (102.0, 111.0, 101.5, 110.0),
        (107.0, 116.0, 106.5, 115.0),
    )
    match = find(detect(series), "Three White Soldiers")
    assert match is not None
    assert match.kind == CONTINUATION


def test_three_black_crows_march_down():
    series = bars(
        *ramp(12, 70.0, 3.0),
        (115.0, 115.5, 109.0, 110.0),
        (113.0, 113.5, 104.0, 105.0),
        (108.0, 108.5, 99.0, 100.0),
    )
    match = find(detect(series), "Three Black Crows")
    assert match is not None
    assert match.direction == BEARISH


def test_three_inside_up_is_a_harami_that_followed_through():
    series = bars(
        *ramp(12, 140.0, -3.0),
        (110.0, 111.0, 99.0, 100.0),   # bearish
        (103.0, 106.0, 102.0, 105.0),  # harami, inside 100-110
        (106.0, 113.0, 105.0, 112.0),  # closes above the first open
    )
    match = find(detect(series), "Three Inside Up")
    assert match is not None
    assert match.kind == "confirmation"
    # Confirmation is what it is *for*, so it outranks the bare harami.
    assert match.strength > 0.7


def test_three_outside_up_is_an_engulfing_that_followed_through():
    series = bars(
        *ramp(12, 140.0, -3.0),
        (105.0, 106.0, 100.0, 101.0),
        (99.0, 108.0, 98.0, 107.0),    # engulfs
        (107.5, 113.0, 107.0, 112.0),  # higher close
    )
    match = find(detect(series), "Three Outside Up")
    assert match is not None
    assert match.direction == BULLISH


def test_bullish_three_line_strike_is_a_continuation_despite_its_bearish_bar():
    series = bars(
        *ramp(12, 70.0, 3.0),
        (100.0, 106.0, 99.5, 105.0),
        (105.5, 111.0, 105.0, 110.0),
        (110.5, 116.0, 110.0, 115.0),
        (116.0, 117.0, 98.0, 99.0),    # swallows all three
    )
    match = find(detect(series), "Bullish Three Line Strike")
    assert match is not None
    assert match.kind == CONTINUATION
    assert match.direction == BULLISH
    assert match.bars_spanned == 4


# =========================================================================
# Confirmation
# =========================================================================


def test_a_pattern_on_the_final_bar_is_pending_not_confirmed():
    series = bars(*ramp(12, 140.0, -3.0), (105.0, 106.0, 100.0, 101.0), (99.0, 108.0, 98.0, 107.0))
    match = find(detect(series), "Bullish Engulfing")
    assert match.confirmed is None


def test_confirmation_checks_the_next_close_against_the_trigger():
    setup = [*ramp(12, 140.0, -3.0), (105.0, 106.0, 100.0, 101.0), (99.0, 108.0, 98.0, 107.0)]

    followed = bars(*setup, (107.5, 112.0, 107.0, 111.0))
    assert find(detect(followed), "Bullish Engulfing").confirmed is True

    failed = bars(*setup, (106.5, 107.0, 100.0, 101.0))
    assert find(detect(failed), "Bullish Engulfing").confirmed is False


def test_a_neutral_pattern_is_never_confirmed_either_way():
    series = bars(
        *ramp(12, 100.0, 1.0),
        (110.0, 115.0, 105.0, 110.05),
        (110.0, 120.0, 109.0, 119.0),
    )
    assert find(detect(series), "Doji").confirmed is None


# =========================================================================
# Scanning and summary
# =========================================================================


def test_each_bar_contributes_at_most_one_pattern():
    series = bars(
        *ramp(12, 140.0, -3.0),
        (110.0, 111.0, 99.0, 100.0),
        (103.0, 106.0, 102.0, 105.0),
        (106.0, 113.0, 105.0, 112.0),
    )
    found = detect(series)
    assert len(found) == len({m.index for m in found})


def test_detect_returns_newest_first():
    series = bars(
        *ramp(20, 140.0, -3.0),
        (110.0, 111.0, 99.0, 100.0),
        (99.0, 112.0, 98.0, 111.0),
        (111.0, 112.0, 100.0, 101.0),
        (101.0, 113.0, 100.0, 112.0),
    )
    found = detect(series)
    assert len(found) >= 2
    assert [m.index for m in found] == sorted((m.index for m in found), reverse=True)


def test_lookback_narrows_what_is_reported_without_changing_how_it_is_measured():
    series = bars(*ramp(30, 140.0, -3.0), (60.0, 61.0, 50.0, 51.0), (49.0, 63.0, 48.0, 62.0))
    wide = find(detect(series, lookback=None), "Bullish Engulfing")
    narrow = find(detect(series, lookback=3), "Bullish Engulfing")
    assert wide is not None and narrow is not None
    # Trend context and ATR come from the full series either way, so the
    # match itself is identical — only the scanned window changed.
    assert wide == narrow


def test_detect_handles_an_empty_and_a_one_bar_series():
    assert detect([]) == []
    assert isinstance(detect(bars((100.0, 101.0, 99.0, 100.0))), list)


def test_summarize_separates_direction_from_confirmation():
    series = bars(*ramp(12, 140.0, -3.0), (105.0, 106.0, 100.0, 101.0), (99.0, 108.0, 98.0, 107.0))
    note = summarize(detect(series))
    assert "bullish" in note
    assert "unconfirmed" in note


def test_summarize_says_so_when_nothing_matched():
    assert "No recognised" in summarize([])
