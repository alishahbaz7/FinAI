import pytest

from app.indicators import (
    atr,
    bollinger_bands,
    ema,
    latest,
    macd,
    obv,
    rsi,
    sma,
    support_resistance,
    true_range,
)

# Wilder's worked RSI example, as reproduced by StockCharts/Investopedia.
# Using a published series means the implementation is checked against an
# outside reference rather than against itself.
WILDER_CLOSES = [
    44.3389, 44.0902, 44.1497, 43.6124, 44.3278, 44.8264, 45.0955, 45.4245,
    45.8433, 46.0826, 45.8931, 46.0328, 45.6140, 46.2820, 46.2820, 46.0028,
    46.0328, 46.4116, 46.2222, 45.6439, 46.2122, 46.2521, 45.7134, 46.4515,
    45.7834, 45.3548, 44.0288, 44.1783, 44.2181, 44.5672, 43.4205, 42.6628,
    43.1314,
]
def test_rsi_matches_hand_computed_values():
    """First two RSI values, worked through by hand from WILDER_CLOSES.

    Seed: gains over the first 14 changes sum to 3.3374 (avg 0.2383857),
    losses to 1.3943 (avg 0.0995929). RS = 2.393405, so
    RSI = 100 - 100/3.393405 = 70.531.

    Next bar falls 0.2792, and Wilder's smoothing carries the averages
    forward: gain (0.2383857*13)/14 = 0.2213582,
    loss (0.0995929*13 + 0.2792)/14 = 0.1124219. RS = 1.969169, so
    RSI = 100 - 100/2.969169 = 66.320.
    """
    result = rsi(WILDER_CLOSES, period=14)

    # Undefined until there are `period` changes to average.
    assert all(v is None for v in result[:14])

    assert result[14] == pytest.approx(70.531, abs=0.01)
    assert result[15] == pytest.approx(66.320, abs=0.01)


def test_rsi_stays_within_bounds_and_tracks_direction():
    result = rsi(WILDER_CLOSES, period=14)
    computed = [v for v in result if v is not None]

    assert len(computed) == len(WILDER_CLOSES) - 14
    assert all(0.0 <= v <= 100.0 for v in computed)
    # The series peaks early then sells off hard into the final bars, so RSI
    # should end well below where it started.
    assert computed[-1] < 45.0 < computed[0]


def test_rsi_pins_to_100_when_there_are_no_losses():
    # A monotonically rising series has zero average loss; guard against a
    # ZeroDivisionError and report the boundary value instead.
    rising = [float(i) for i in range(1, 30)]
    assert latest(rsi(rising, period=14)) == 100.0


def test_rsi_undefined_when_series_too_short():
    assert all(v is None for v in rsi([1.0, 2.0, 3.0], period=14))


def test_sma_averages_the_trailing_window():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    result = sma(values, period=3)
    assert result[:2] == [None, None]
    assert result[2] == pytest.approx(2.0)
    assert result[3] == pytest.approx(3.0)
    assert result[4] == pytest.approx(4.0)


def test_ema_seeds_from_sma_then_smooths():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    result = ema(values, period=3)
    assert result[:2] == [None, None]
    # Seed is the SMA of the first three.
    assert result[2] == pytest.approx(2.0)
    # multiplier = 2/(3+1) = 0.5 -> (4-2)*0.5 + 2 = 3.0
    assert result[3] == pytest.approx(3.0)
    assert result[4] == pytest.approx(4.0)


def test_ema_of_a_flat_series_is_that_value():
    flat = [7.0] * 30
    assert latest(ema(flat, period=12)) == pytest.approx(7.0)


def test_macd_histogram_is_macd_minus_signal():
    values = [float(i) for i in range(1, 80)]
    result = macd(values)

    for m, s, h in zip(result["macd"], result["signal"], result["histogram"]):
        if m is None or s is None:
            assert h is None
        else:
            assert h == pytest.approx(m - s)

    # A steadily rising series has its fast EMA above the slow one.
    assert latest(result["macd"]) > 0


def test_macd_rejects_fast_period_not_shorter_than_slow():
    with pytest.raises(ValueError):
        macd([1.0] * 50, fast=26, slow=12)


def test_bollinger_bands_bracket_the_middle_band():
    values = [10.0, 12.0, 11.0, 13.0, 12.0, 14.0, 13.0, 15.0, 14.0, 16.0]
    result = bollinger_bands(values, period=5, std_devs=2.0)

    for upper, middle, lower in zip(result["upper"], result["middle"], result["lower"]):
        if middle is None:
            assert upper is None and lower is None
        else:
            assert lower <= middle <= upper


def test_bollinger_bands_collapse_onto_a_flat_series():
    flat = [5.0] * 30
    result = bollinger_bands(flat, period=20)
    assert latest(result["upper"]) == pytest.approx(5.0)
    assert latest(result["lower"]) == pytest.approx(5.0)


def test_true_range_uses_the_widest_of_the_three_spans():
    highs = [10.0, 12.0]
    lows = [9.0, 11.0]
    closes = [9.5, 11.5]
    result = true_range(highs, lows, closes)

    assert result[0] is None  # no previous close for the first bar
    # high-low = 1.0; |high - prev close| = 2.5; |low - prev close| = 1.5
    assert result[1] == pytest.approx(2.5)


def test_atr_of_constant_range_bars_is_that_range():
    # Flat, gapless bars: the previous close sits inside each bar's range, so
    # true range is just high - low.
    highs = [11.0] * 30
    lows = [10.0] * 30
    closes = [10.5] * 30
    assert latest(atr(highs, lows, closes, period=14)) == pytest.approx(1.0, abs=1e-6)


def test_atr_counts_the_gap_between_bars_not_just_the_bar_span():
    # Each bar spans 1.0 but opens a full 1.0 above the previous close, so the
    # true range is |high - prev_close| = 1.5 — the gap is the point of ATR.
    highs = [float(11 + i) for i in range(30)]
    lows = [float(10 + i) for i in range(30)]
    closes = [float(10.5 + i) for i in range(30)]
    assert latest(atr(highs, lows, closes, period=14)) == pytest.approx(1.5, abs=1e-6)


def test_obv_signs_each_bars_volume_by_the_direction_of_its_close():
    closes = [10.0, 11.0, 10.5, 10.5, 12.0]
    volumes = [100.0, 200.0, 300.0, 400.0, 500.0]
    result = obv(closes, volumes)

    assert result[0] == 0.0            # nothing to compare the first bar against
    assert result[1] == 200.0          # up   -> +200
    assert result[2] == -100.0         # down -> -300
    assert result[3] == -100.0         # unchanged close adds nothing (Granville)
    assert result[4] == 400.0          # up   -> +500


def test_obv_of_a_monotone_advance_is_the_running_volume_total():
    closes = [float(i) for i in range(1, 11)]
    volumes = [100.0] * 10
    # Nine up-bars after the seeded zero.
    assert latest(obv(closes, volumes)) == pytest.approx(900.0)


def test_obv_rejects_mismatched_lengths_and_handles_an_empty_series():
    assert obv([], []) == []
    with pytest.raises(ValueError):
        obv([1.0, 2.0], [100.0])


def test_indicators_reject_mismatched_series_lengths():
    with pytest.raises(ValueError):
        true_range([1.0, 2.0], [1.0], [1.0, 2.0])


def test_support_resistance_finds_swing_points():
    # A clear peak at index 5 and a clear trough at index 11.
    highs = [10, 11, 12, 13, 14, 20, 14, 13, 12, 11, 10, 9, 10, 11, 12, 13, 14, 15]
    lows = [9, 10, 11, 12, 13, 19, 13, 12, 11, 10, 9, 2, 9, 10, 11, 12, 13, 14]
    result = support_resistance(
        [float(h) for h in highs], [float(l) for l in lows], lookback=60, swing=3
    )

    assert 20.0 in result["resistance"]
    assert 2.0 in result["support"]


def test_latest_ignores_trailing_gaps():
    assert latest([1.0, 2.0, None]) == 2.0
    assert latest([None, None]) is None
