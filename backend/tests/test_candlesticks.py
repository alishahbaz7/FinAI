"""Tests for candlestick detection.

Every candle is hand-built so the shape being asserted is visible in the test
itself. Anything else would check the code against a copy of the code.
"""

from datetime import date, timedelta

import pytest

from app.candlesticks import PATTERNS_BY_KEY, detect_at, latest, scan, trend_at
from app.market_data import Bar

START = date(2026, 1, 1)


def _bar(i, o, h, l, c, volume=10_000):
    return Bar(date=START + timedelta(days=i), open=o, high=h, low=l, close=c, volume=volume)


def _decline(n=12, start=200.0, step=3.0):
    """A clear downtrend so bullish reversal patterns are in context."""
    return [_bar(i, start - i * step, start - i * step + 1, start - i * step - 1, start - i * step - 1) for i in range(n)]


def _advance(n=12, start=100.0, step=3.0):
    return [_bar(i, start + i * step, start + i * step + 1, start + i * step - 1, start + i * step + 1) for i in range(n)]


def _fired(bars, key):
    return any(h.key == key for h in detect_at(bars, len(bars) - 1))


# -- single candle ----------------------------------------------------------


def test_hammer_needs_a_decline_into_it():
    shape = _bar(99, 165.0, 166.0, 155.0, 165.5)  # small body up top, long lower wick
    assert _fired(_decline() + [shape], "hammer")

    # Identical candle after a rise is a hanging man, not a hammer.
    after_rise = _advance() + [_bar(99, 137.0, 138.0, 127.0, 137.5)]
    assert _fired(after_rise, "hanging_man")
    assert not _fired(after_rise, "hammer")


def test_shooting_star_and_inverted_hammer_are_the_same_shape_in_opposite_trends():
    star = _bar(99, 136.0, 147.0, 135.6, 136.4)
    assert _fired(_advance() + [star], "shooting_star")
    low = _bar(99, 165.0, 176.0, 164.6, 165.4)
    assert _fired(_decline() + [low], "inverted_hammer")


def test_dragonfly_and_gravestone_doji():
    assert _fired(_decline() + [_bar(99, 166.0, 166.2, 156.0, 166.0)], "dragonfly_doji")
    assert _fired(_advance() + [_bar(99, 136.0, 146.0, 135.8, 136.0)], "gravestone_doji")


def test_marubozu_is_all_body():
    assert _fired(_advance() + [_bar(99, 130.0, 140.0, 130.0, 140.0)], "marubozu")


def test_a_plain_doji_is_not_also_reported_as_dragonfly_or_gravestone():
    bars = _advance() + [_bar(99, 136.0, 141.0, 131.0, 136.05)]
    keys = {h.key for h in detect_at(bars, len(bars) - 1)}
    assert "doji" in keys
    assert "dragonfly_doji" not in keys and "gravestone_doji" not in keys


def test_spinning_top_needs_two_comparable_wicks():
    # Body 2 on a range of 10 — small, but above the 10% doji threshold.
    assert _fired(_advance() + [_bar(99, 136.0, 141.0, 131.0, 138.0)], "bullish_spinning_top")


def test_a_body_under_the_doji_threshold_is_a_doji_not_a_spinning_top():
    # Body 1 on a range of 10 is exactly a doji, and the two must not both
    # fire on the same candle.
    bars = _advance() + [_bar(99, 136.0, 141.0, 131.0, 137.0)]
    keys = {h.key for h in detect_at(bars, len(bars) - 1)}
    assert "doji" in keys
    assert "bullish_spinning_top" not in keys


# -- two candles ------------------------------------------------------------


def test_bullish_engulfing_swallows_the_previous_body():
    bars = _decline() + [_bar(98, 170.0, 171.0, 165.0, 166.0), _bar(99, 165.0, 173.0, 164.0, 172.0)]
    assert _fired(bars, "bullish_engulfing")


def test_bearish_engulfing_is_the_mirror():
    bars = _advance() + [_bar(98, 133.0, 138.0, 132.0, 137.0), _bar(99, 138.0, 139.0, 131.0, 132.0)]
    assert _fired(bars, "bearish_engulfing")


def test_harami_sits_inside_the_previous_body():
    bars = _decline() + [_bar(98, 175.0, 176.0, 160.0, 161.0), _bar(99, 165.0, 168.0, 164.0, 167.0)]
    assert _fired(bars, "bullish_harami")


def test_piercing_line_opens_below_and_closes_past_the_midpoint():
    bars = _decline() + [_bar(98, 176.0, 177.0, 164.0, 165.0), _bar(99, 163.0, 173.0, 162.0, 172.0)]
    assert _fired(bars, "piercing_line")


def test_dark_cloud_cover_opens_above_and_closes_below_the_midpoint():
    bars = _advance() + [_bar(98, 130.0, 142.0, 129.0, 141.0), _bar(99, 143.0, 144.0, 133.0, 134.0)]
    assert _fired(bars, "dark_cloud_cover")


def test_a_kicker_leaves_no_overlap_at_all():
    bars = _decline() + [_bar(98, 170.0, 171.0, 165.0, 166.0), _bar(99, 175.0, 180.0, 174.0, 179.0)]
    assert _fired(bars, "bullish_kicker")


def test_tweezer_top_is_bearish_and_tweezer_bottom_bullish():
    # Cheat sheets often list "tweezer top" on both sides; only one is right.
    top = _advance() + [_bar(98, 130.0, 140.0, 129.0, 139.0), _bar(99, 139.0, 140.05, 132.0, 133.0)]
    assert _fired(top, "tweezer_top")
    assert PATTERNS_BY_KEY["tweezer_top"].direction == "bearish"

    bottom = _decline() + [_bar(98, 172.0, 173.0, 164.0, 165.0), _bar(99, 166.0, 172.0, 164.05, 171.0)]
    assert _fired(bottom, "tweezer_bottom")
    assert PATTERNS_BY_KEY["tweezer_bottom"].direction == "bullish"


# -- three and four candles -------------------------------------------------


def test_morning_star_gaps_down_then_recovers():
    bars = _decline() + [
        _bar(97, 175.0, 176.0, 168.0, 169.0),
        _bar(98, 166.0, 167.0, 165.0, 166.5),
        _bar(99, 167.0, 176.0, 166.5, 175.0),
    ]
    assert _fired(bars, "morning_star")


def test_abandoned_baby_needs_gaps_on_both_sides():
    gapped = _decline() + [
        _bar(97, 175.0, 176.0, 168.0, 169.0),
        _bar(98, 165.0, 165.5, 164.5, 165.05),
        _bar(99, 170.0, 178.0, 169.0, 177.0),
    ]
    assert _fired(gapped, "bullish_abandoned_baby")

    # Same shape but the third candle overlaps the doji: a doji star, not an
    # abandoned baby.
    touching = _decline() + [
        _bar(97, 175.0, 176.0, 168.0, 169.0),
        _bar(98, 165.0, 166.5, 164.5, 165.05),
        _bar(99, 166.0, 178.0, 165.0, 177.0),
    ]
    assert not _fired(touching, "bullish_abandoned_baby")
    assert _fired(touching, "morning_doji_star")


def test_three_white_soldiers_march_rather_than_gap():
    bars = _decline() + [
        _bar(97, 160.0, 166.0, 159.5, 165.0),
        _bar(98, 163.0, 171.0, 162.5, 170.0),
        _bar(99, 168.0, 176.0, 167.5, 175.0),
    ]
    assert _fired(bars, "three_white_soldiers")


def test_three_black_crows():
    bars = _advance() + [
        _bar(97, 140.0, 140.5, 134.0, 135.0),
        _bar(98, 137.0, 137.5, 129.0, 130.0),
        _bar(99, 132.0, 132.5, 124.0, 125.0),
    ]
    assert _fired(bars, "three_black_crows")


def test_three_outside_up_is_an_engulfing_plus_confirmation():
    bars = _decline() + [
        _bar(97, 170.0, 171.0, 165.0, 166.0),
        _bar(98, 165.0, 173.0, 164.0, 172.0),
        _bar(99, 172.0, 178.0, 171.0, 177.0),
    ]
    assert _fired(bars, "three_outside_up")


def test_three_inside_up_is_a_harami_plus_confirmation():
    bars = _decline() + [
        _bar(97, 175.0, 176.0, 160.0, 161.0),
        _bar(98, 165.0, 168.0, 164.0, 167.0),
        _bar(99, 167.0, 172.0, 166.0, 171.0),
    ]
    assert _fired(bars, "three_inside_up")


def test_three_line_strike_is_a_continuation_not_a_reversal():
    bars = _advance() + [
        _bar(96, 100.0, 106.0, 99.0, 105.0),
        _bar(97, 103.0, 111.0, 102.0, 110.0),
        _bar(98, 108.0, 116.0, 107.0, 115.0),
        _bar(99, 117.0, 118.0, 98.0, 99.0),
    ]
    assert _fired(bars, "bullish_three_line_strike")
    assert PATTERNS_BY_KEY["bullish_three_line_strike"].direction == "bullish"


# -- context ----------------------------------------------------------------


def test_trend_is_measured_before_the_pattern_not_including_it():
    # A huge green candle must not turn the preceding decline into an uptrend.
    bars = _decline() + [_bar(99, 165.0, 200.0, 164.0, 199.0)]
    assert trend_at(bars, len(bars) - 1) == "downtrend"


def test_detections_carry_volume_and_range_context():
    bars = _decline() + [_bar(99, 165.0, 166.0, 155.0, 165.5, volume=50_000)]
    hit = next(h for h in detect_at(bars, len(bars) - 1) if h.key == "hammer")
    assert hit.context.trend == "downtrend"
    assert hit.context.volume_x_average > 4  # 50k against a 10k average
    assert 0 <= hit.context.range_position <= 100


def test_scan_and_latest_agree_on_the_recent_window():
    bars = _decline(30) + [_bar(99, 75.0, 76.0, 65.0, 75.5)]
    assert any(h.key == "hammer" for h in latest(bars, lookback=3))
    assert any(h.key == "hammer" for h in scan(bars))


def test_a_flat_series_produces_no_reversal_patterns():
    bars = [_bar(i, 100.0, 100.5, 99.5, 100.0) for i in range(40)]
    keys = {h.key for h in scan(bars)}
    assert "hammer" not in keys and "shooting_star" not in keys


def test_every_registered_pattern_has_a_distinct_key_and_a_direction():
    assert len(PATTERNS_BY_KEY) == 34
    for pattern in PATTERNS_BY_KEY.values():
        assert pattern.direction in {"bullish", "bearish", "neutral"}
        assert pattern.description
