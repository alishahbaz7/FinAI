"""Market structure tests.

Geometry is constructed rather than sampled, so every assertion is about a
shape the test itself put there. The recurring risk in this module is a
fit that looks plausible but sits in the wrong place — a "support" line
cutting through the lows, or six swing highs at the same price reported as
six separate levels — so most tests pin down position and grouping rather
than just existence.
"""

from datetime import date, timedelta

import pytest

from app.market_data import Bar
from app.structure import (
    ASCENDING,
    DESCENDING,
    HORIZONTAL,
    channel,
    level_zones,
    resample,
    swings,
    trendline,
)

START = date(2024, 1, 1)


def bars(*ohlc: tuple[float, float, float, float], volume: float = 1000.0) -> list[Bar]:
    return [
        Bar(date=START + timedelta(days=i), open=o, high=h, low=l, close=c, volume=volume)
        for i, (o, h, l, c) in enumerate(ohlc)
    ]


def zigzag(
    n: int,
    base: float,
    drift: float,
    amplitude: float,
    wavelength: int = 10,
) -> list[tuple[float, float, float, float]]:
    """A drifting sawtooth: repeatable swing highs and lows around a trend.

    Gives the swing detector genuine pivots at a known cadence, which is
    what a trendline needs to have anything to fit.
    """
    out = []
    for i in range(n):
        phase = i % wavelength
        # Triangle wave in [0, 1], peaking mid-cycle.
        up = phase / (wavelength / 2) if phase < wavelength / 2 else (wavelength - phase) / (wavelength / 2)
        mid = base + drift * i + amplitude * up
        out.append((mid - amplitude * 0.05, mid + amplitude * 0.1, mid - amplitude * 0.1, mid))
    return out


# =========================================================================
# Swings
# =========================================================================


def test_swings_finds_pivots_with_clear_space_either_side():
    series = bars(
        (10, 11, 9, 10), (11, 12, 10, 11), (12, 13, 11, 12),
        (13, 20, 12, 19),                                      # peak
        (12, 13, 11, 12), (11, 12, 10, 11), (10, 11, 9, 10),
        (9, 10, 2, 3),                                         # trough
        (4, 5, 3, 4), (5, 6, 4, 5), (6, 7, 5, 6),
    )
    found = swings(series, swing=3)
    highs = [s.price for s in found if s.kind == "resistance"]
    lows = [s.price for s in found if s.kind == "support"]
    assert 20.0 in highs
    assert 2.0 in lows


def test_swings_ignores_the_unconfirmable_edges():
    # The last bar cannot be a swing high yet: nothing has failed to exceed
    # it. Reporting it would make every fresh high a pivot.
    rising = bars(*[(float(i), float(i + 1), float(i - 1), float(i)) for i in range(1, 15)])
    found = swings(rising, swing=3)
    assert all(s.index < len(rising) - 3 for s in found)


def test_swings_rejects_a_non_positive_window():
    with pytest.raises(ValueError):
        swings(bars((1.0, 2.0, 0.5, 1.0)), swing=0)


# =========================================================================
# Trendlines
# =========================================================================


def test_support_trendline_slopes_up_through_a_rising_market():
    series = bars(*zigzag(60, base=100.0, drift=0.5, amplitude=6.0))
    line = trendline(series, "support", swing_size=3)
    assert line is not None
    assert line.kind == "support"
    assert line.slope > 0
    assert line.slope_pct_per_bar > 0


def test_a_support_line_sits_at_or_below_every_swing_low_it_was_fitted_to():
    # The translation step is the whole reason this holds: a bare regression
    # through the lows would cut through half of them.
    series = bars(*zigzag(60, base=100.0, drift=0.5, amplitude=6.0))
    line = trendline(series, "support", swing_size=3, max_pivots=6)
    fitted = [s for s in swings(series, 3) if s.kind == "support"][-6:]
    assert fitted
    for low in fitted:
        assert low.price >= line.value_at(low.index) - 1e-6


def test_a_resistance_line_sits_at_or_above_every_swing_high_it_was_fitted_to():
    series = bars(*zigzag(60, base=140.0, drift=-0.5, amplitude=6.0))
    line = trendline(series, "resistance", swing_size=3, max_pivots=6)
    fitted = [s for s in swings(series, 3) if s.kind == "resistance"][-6:]
    assert fitted
    for high in fitted:
        assert high.price <= line.value_at(high.index) + 1e-6


def test_a_trendline_is_anchored_to_recent_pivots():
    long_series = bars(*zigzag(300, base=100.0, drift=0.4, amplitude=5.0))
    line = trendline(long_series, "support", swing_size=3, max_pivots=6)

    assert line is not None
    assert line.touches >= 2
    # Anchored inside the last stretch of the series, not at its start.
    assert line.from_index > len(long_series) // 2


def test_a_steepening_trend_puts_a_whole_history_fit_far_below_the_price():
    """The case the pivot limit exists for.

    The trend accelerates, so its lows curve rather than sitting on a line.
    Fitted to every pivot the line ends up well under the current price —
    arithmetically a support line, but describing where support was two
    hundred bars ago, not where it is. A level that far below the market is
    not one anybody would watch. Fitted to the recent pivots, the arc is
    locally straight and the line tracks price.

    A constant-slope zigzag cannot show this: its lows are collinear, so
    both fits land in the same place. The curvature is the point.
    """
    steepening = []
    for i in range(240):
        phase, half = i % 10, 5.0
        up = phase / half if phase < half else (10 - phase) / half
        mid = 100.0 + 0.4 * i + 0.0015 * i * i + 5.0 * up
        steepening.append((mid - 0.25, mid + 0.5, mid - 0.5, mid))
    series = bars(*steepening)

    recent = trendline(series, "support", swing_size=3, max_pivots=6)
    everything = trendline(series, "support", swing_size=3, max_pivots=999)

    assert recent is not None and recent.touches >= 3
    # The recent fit sits just under the market; the all-history fit is
    # stranded well below it.
    assert recent.distance_pct < 5.0
    assert everything is None or everything.distance_pct > recent.distance_pct * 2
    # It is also anchored recently, which is what makes it local.
    assert recent.from_index > len(series) // 2


def test_trendline_returns_none_when_there_are_too_few_swings():
    flat = bars(*[(100.0, 100.5, 99.5, 100.0)] * 8)
    assert trendline(flat, "support", swing_size=5) is None


def test_a_break_needs_a_close_through_the_line_not_a_shadow():
    rising = zigzag(50, base=100.0, drift=0.5, amplitude=6.0)

    # A deep wick that closes back inside is not a break.
    last = rising[-1][3]
    poked = bars(*rising, (last, last + 1, last - 30, last))
    intact = trendline(poked, "support", swing_size=3)
    assert intact is not None and not intact.broken

    # A close well below it is.
    broken_series = bars(*rising, (last, last + 1, last - 30, last - 28))
    broken = trendline(broken_series, "support", swing_size=3)
    assert broken is not None and broken.broken
    assert broken.break_date is not None


def test_a_break_reports_its_volume_against_the_recent_average():
    # Q36 asks whether the break came on "significant volume", so the ratio
    # is reported rather than the raw figure.
    rising = zigzag(50, base=100.0, drift=0.5, amplitude=6.0)
    last = rising[-1][3]
    series = bars(*rising, (last, last + 1, last - 30, last - 28), volume=1000.0)
    series[-1] = Bar(
        date=series[-1].date,
        open=series[-1].open,
        high=series[-1].high,
        low=series[-1].low,
        close=series[-1].close,
        volume=5000.0,
    )

    line = trendline(series, "support", swing_size=3)
    assert line.broken
    assert line.break_volume_ratio == pytest.approx(5.0, abs=0.01)


def test_trendline_reports_distance_from_the_current_close():
    series = bars(*zigzag(60, base=100.0, drift=0.5, amplitude=6.0))
    line = trendline(series, "support", swing_size=3)
    expected = (series[-1].close - line.current_value) / line.current_value * 100
    assert line.distance_pct == pytest.approx(expected, abs=0.02)


# =========================================================================
# Channels
# =========================================================================


def test_an_ascending_channel_is_recognised_as_such():
    series = bars(*zigzag(60, base=100.0, drift=0.6, amplitude=5.0))
    result = channel(series)
    assert result is not None
    assert result.direction == ASCENDING
    assert result.slope_pct_per_bar > 0


def test_a_descending_channel_is_recognised_as_such():
    series = bars(*zigzag(60, base=160.0, drift=-0.6, amplitude=5.0))
    assert channel(series).direction == DESCENDING


def test_a_range_bound_market_reads_as_a_horizontal_channel():
    series = bars(*zigzag(60, base=100.0, drift=0.0, amplitude=5.0))
    assert channel(series).direction == HORIZONTAL


def test_channel_rails_contain_the_whole_price_action():
    # Rails are fitted to highs and lows, not closes, so nothing should
    # stick out of the channel that formed it.
    series = bars(*zigzag(60, base=100.0, drift=0.4, amplitude=5.0))
    result = channel(series)
    assert result.lower_now <= series[-1].low + 1e-6
    assert result.upper_now >= series[-1].high - 1e-6
    assert 0.0 <= result.position_pct <= 100.0


def test_channel_needs_enough_bars_to_be_worth_fitting():
    assert channel(bars(*zigzag(10, 100.0, 0.5, 5.0)), min_bars=20) is None


# =========================================================================
# Level zones and polarity
# =========================================================================


def test_repeated_touches_of_one_price_cluster_into_a_single_zone():
    # Six visits to the same shelf are one level tested six times, not six
    # levels — the distinction a raw swing list loses.
    pattern = []
    for _ in range(6):
        pattern += [(100.0, 120.0, 99.0, 119.0), (119.0, 120.0, 118.0, 119.5)]
        pattern += [(119.0, 119.5, 100.0, 101.0), (101.0, 102.0, 100.0, 101.5)]
    series = bars(*pattern)

    zones = level_zones(series, swing_size=2)
    near_120 = [z for z in zones if abs(z.price - 120.0) < 2.0]
    assert len(near_120) == 1
    assert near_120[0].touches >= 3


def test_zones_are_ranked_by_how_often_they_were_tested():
    pattern = []
    for _ in range(5):
        pattern += [(100.0, 120.0, 99.0, 119.0), (119.0, 120.0, 118.0, 119.5)]
        pattern += [(119.0, 119.5, 100.0, 101.0), (101.0, 102.0, 100.0, 101.5)]
    # One lone excursion, which should not outrank the shelf above.
    pattern += [(101.0, 140.0, 100.0, 139.0), (139.0, 140.0, 105.0, 106.0)]
    pattern += [(106.0, 107.0, 100.0, 101.0), (101.0, 102.0, 100.0, 101.0)]
    series = bars(*pattern)

    zones = level_zones(series, swing_size=2)
    assert zones == sorted(zones, key=lambda z: (-z.touches, abs(z.distance_pct)))
    assert zones[0].touches > 1


def test_a_level_is_labelled_by_where_it_sits_relative_to_price_now():
    series = bars(*zigzag(60, base=100.0, drift=0.5, amplitude=6.0))
    last_close = series[-1].close
    for zone in level_zones(series, swing_size=3):
        assert zone.kind == ("resistance" if zone.price > last_close else "support")


def test_a_broken_support_that_now_caps_price_is_reported_as_flipped():
    # Build a shelf of lows, then break decisively below it and stay there:
    # the level built from lows now sits above price (Q32, Q33).
    pattern = []
    for _ in range(3):
        pattern += [(110.0, 111.0, 100.0, 101.0), (101.0, 111.0, 100.0, 110.0)]
    pattern += [(100.0, 101.0, 80.0, 81.0)]           # break below the shelf
    pattern += [(81.0, 85.0, 78.0, 79.0)] * 10        # and stay there
    series = bars(*pattern)

    zones = level_zones(series, swing_size=2)
    flipped = [z for z in zones if z.flipped]
    assert flipped, [(z.price, z.kind, z.flipped) for z in zones]
    assert all(z.kind == "resistance" for z in flipped)
    assert "polarity flipped" in flipped[0].note


def test_level_zones_on_a_flat_series_is_empty_rather_than_an_error():
    assert level_zones(bars(*[(100.0, 100.0, 100.0, 100.0)] * 3), swing_size=5) == []


# =========================================================================
# Timeframes
# =========================================================================


def test_resample_to_weekly_takes_first_open_last_close_and_the_extremes():
    # 2024-01-01 is a Monday, so seven bars are exactly one ISO week.
    week = bars(
        (100.0, 105.0, 99.0, 104.0),
        (104.0, 110.0, 103.0, 109.0),
        (109.0, 112.0, 95.0, 96.0),
        (96.0, 100.0, 94.0, 99.0),
        (99.0, 103.0, 98.0, 102.0),
        (102.0, 104.0, 101.0, 103.0),
        (103.0, 106.0, 102.0, 105.0),
    )
    weekly = resample(week, "W")
    assert len(weekly) == 1
    assert weekly[0].open == 100.0
    assert weekly[0].close == 105.0
    assert weekly[0].high == 112.0
    assert weekly[0].low == 94.0
    assert weekly[0].volume == 7000.0
    # Dated by the final session so it lines up with the daily series.
    assert weekly[0].date == week[-1].date


def test_resample_splits_on_the_week_boundary():
    ten_days = bars(*[(100.0, 101.0, 99.0, 100.0)] * 10)
    weekly = resample(ten_days, "W")
    assert len(weekly) == 2
    assert weekly[0].date == START + timedelta(days=6)   # Sunday


def test_resample_to_monthly_groups_by_calendar_month():
    span = [
        Bar(date=date(2024, 1, 20 + i), open=100.0, high=101.0, low=99.0, close=100.0, volume=1)
        for i in range(10)
    ] + [
        Bar(date=date(2024, 2, 1 + i), open=110.0, high=111.0, low=109.0, close=110.0, volume=1)
        for i in range(5)
    ]
    monthly = resample(span, "M")
    assert len(monthly) == 2
    assert monthly[0].date == date(2024, 1, 29)
    assert monthly[1].open == 110.0


def test_resample_rejects_an_unknown_period():
    with pytest.raises(ValueError):
        resample(bars((100.0, 101.0, 99.0, 100.0)), "Q")


def test_resample_of_an_empty_series_is_empty():
    assert resample([], "W") == []
