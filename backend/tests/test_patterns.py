"""Tests for pivot detection, patterns and regime classification."""

from datetime import date, timedelta

import pytest

from app.market_data import Bar
from app.patterns import classify_regime, detect, find_pivots, report

START = date(2024, 1, 1)


def _bars(closes, spread=1.0):
    return [
        Bar(
            date=START + timedelta(days=i),
            open=c,
            high=c + spread,
            low=c - spread,
            close=c,
            volume=10_000,
        )
        for i, c in enumerate(closes)
    ]


def _zigzag(levels, leg=25):
    """Piecewise-linear path through `levels`, `leg` bars per leg."""
    closes = []
    for a, b in zip(levels, levels[1:]):
        closes += [a + (b - a) * j / leg for j in range(leg)]
    closes.append(levels[-1])
    return closes


# -- pivots -----------------------------------------------------------------


def test_pivots_alternate_between_highs_and_lows():
    pivots = find_pivots(_bars(_zigzag([100, 140, 110, 150, 120])))
    kinds = [p.kind for p in pivots]
    assert kinds == sorted(set(kinds), key=kinds.index) or all(
        a != b for a, b in zip(kinds, kinds[1:])
    )


def test_a_flat_series_has_no_swings():
    assert find_pivots(_bars([100.0] * 200)) == []


def test_noise_below_the_threshold_is_not_a_swing():
    # Half-rupee wiggles on a 100-rupee stock are not structure.
    closes = [100 + (0.5 if i % 2 else -0.5) for i in range(200)]
    assert len(find_pivots(_bars(closes))) <= 1


def test_threshold_scales_with_price_not_a_fixed_percent():
    # The same shaped move on a cheap and an expensive stock must yield the
    # same number of swings; a fixed threshold would not.
    cheap = find_pivots(_bars(_zigzag([40, 56, 44, 60, 48])))
    dear = find_pivots(_bars(_zigzag([4000, 5600, 4400, 6000, 4800])))
    assert len(cheap) == len(dear)


# -- patterns ---------------------------------------------------------------


def test_a_double_top_is_detected_with_its_pivots():
    found = detect(_bars(_zigzag([100, 150, 120, 150, 100])))
    tops = [p for p in found if p.key == "double_top"]
    assert tops, [p.key for p in found]
    assert len(tops[0].pivots) == 3
    assert tops[0].direction == "bearish"


def test_a_double_bottom_is_detected():
    found = detect(_bars(_zigzag([150, 100, 130, 100, 150])))
    assert any(p.key == "double_bottom" for p in found), [p.key for p in found]


def test_head_and_shoulders_needs_a_dominant_middle_peak():
    found = detect(_bars(_zigzag([100, 140, 115, 170, 115, 140, 100])))
    assert any(p.key == "head_and_shoulders" for p in found), [p.key for p in found]


def test_every_pattern_states_what_would_invalidate_it():
    # A pattern that cannot be proven wrong is not a pattern.
    for pattern in detect(_bars(_zigzag([100, 150, 120, 150, 100]))):
        assert pattern.invalidation_level is not None
        assert pattern.pivots


def test_a_random_walk_does_not_manufacture_patterns_everywhere():
    import random

    random.seed(11)
    price, closes = 500.0, []
    for _ in range(600):
        price *= 1 + random.gauss(0, 0.012)
        closes.append(price)
    found = detect(_bars(closes, spread=2.0))
    # Some geometry will always appear in noise; the guard is that it stays
    # sparse rather than firing on every swing.
    assert len(found) < 25


# -- regime -----------------------------------------------------------------


def test_a_steady_rise_is_classified_as_an_uptrend():
    regime = classify_regime(_bars([100 + i * 0.5 for i in range(200)]))
    assert regime.trend == "uptrend"
    assert regime.strength > 0.9


def test_a_steady_fall_is_classified_as_a_downtrend():
    assert classify_regime(_bars([300 - i * 0.5 for i in range(200)])).trend == "downtrend"


def test_an_oscillation_is_classified_as_a_range():
    import math

    closes = [100 + 10 * math.sin(i / 8) for i in range(200)]
    assert classify_regime(_bars(closes)).trend == "range"


# -- report -----------------------------------------------------------------


def test_report_refuses_a_series_too_short_to_read():
    with pytest.raises(ValueError, match="too few"):
        report("TESTCO.NS", _bars([100.0] * 20))


def test_report_says_so_plainly_when_nothing_is_forming():
    result = report("TESTCO.NS", _bars([100 + i * 0.2 for i in range(200)]))
    assert result.patterns == []
    assert "not forming anything" in result.note


def test_report_carries_regime_and_pivots():
    result = report("TESTCO.NS", _bars(_zigzag([100, 150, 120, 150, 100])))
    assert result.symbol == "TESTCO.NS"
    assert result.regime.trend in {"uptrend", "downtrend", "range"}
    assert result.pivots
