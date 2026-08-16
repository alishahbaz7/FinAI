"""Tests for intraday candles."""

from datetime import date, datetime, timedelta

import pytest

from app import intraday
from app.intraday import Candle, IntervalNotSupported, _fold, clamp_lookback


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(intraday, "CACHE_FILE", tmp_path / "intraday_test.db")
    monkeypatch.setattr(intraday, "DATA_DIR", tmp_path)
    yield


def _minutes(start: datetime, count: int, base: float = 100.0) -> list[Candle]:
    return [
        Candle(
            ts=start + timedelta(minutes=i),
            open=base + i,
            high=base + i + 0.5,
            low=base + i - 0.5,
            close=base + i + 0.2,
            volume=100 + i,
        )
        for i in range(count)
    ]


# -- folding ----------------------------------------------------------------


def test_three_one_minute_candles_fold_into_one():
    folded = _fold(_minutes(datetime(2026, 8, 14, 9, 15), 3), 3)
    assert len(folded) == 1
    candle = folded[0]
    assert candle.open == 100.0  # first open
    assert candle.close == 102.2  # last close
    assert candle.high == 102.5  # highest high
    assert candle.low == 99.5  # lowest low
    assert candle.volume == 100 + 101 + 102  # summed


def test_folding_aligns_to_the_nse_open():
    # NSE opens at 9:15 and 15 divides by 3, so buckets land on the session.
    folded = _fold(_minutes(datetime(2026, 8, 14, 9, 15), 9), 3)
    assert [c.ts.strftime("%H:%M") for c in folded] == ["09:15", "09:18", "09:21"]


def test_folding_a_partial_bucket_keeps_it():
    # A session's last bucket is often short; dropping it would lose the close.
    folded = _fold(_minutes(datetime(2026, 8, 14, 9, 15), 4), 3)
    assert len(folded) == 2
    assert folded[-1].volume == 103


# -- provider ceilings ------------------------------------------------------


def test_over_long_requests_are_clamped_and_flagged():
    days, clamped = clamp_lookback("1m", 365)
    assert (days, clamped) == (7, True)


def test_requests_inside_the_ceiling_are_untouched():
    assert clamp_lookback("5m", 30) == (30, False)


def test_three_minute_inherits_the_one_minute_ceiling():
    # It is folded from 1m data, so it cannot reach further back than 1m does.
    assert clamp_lookback("3m", 60) == (7, True)


def test_an_unknown_interval_is_rejected():
    with pytest.raises(IntervalNotSupported):
        clamp_lookback("7m", 5)


# -- session trimming -------------------------------------------------------


def test_results_are_trimmed_by_session_not_calendar_day(monkeypatch):
    # Asking for one day on a Sunday must still return Friday's session
    # rather than nothing, which is what calendar arithmetic produced.
    sessions = [date(2026, 8, 12), date(2026, 8, 13), date(2026, 8, 14)]
    candles = []
    for day in sessions:
        candles += _minutes(datetime(day.year, day.month, day.day, 9, 15), 5)

    result = intraday.get_candles(
        "TESTCO.NS",
        "5m",
        1,
        provider=lambda *a, **k: candles,
        force_refresh=True,
        now=datetime(2026, 8, 16, 11, 0),  # a Sunday
    )

    assert {c.session for c in result.candles} == {date(2026, 8, 14)}


def test_multiple_sessions_are_returned_in_order(monkeypatch):
    sessions = [date(2026, 8, 12), date(2026, 8, 13), date(2026, 8, 14)]
    candles = []
    for day in sessions:
        candles += _minutes(datetime(day.year, day.month, day.day, 9, 15), 3)

    result = intraday.get_candles(
        "TESTCO.NS", "5m", 2, provider=lambda *a, **k: candles, force_refresh=True,
        now=datetime(2026, 8, 16, 11, 0),
    )

    assert sorted({c.session for c in result.candles}) == sessions[-2:]
    assert result.candles == sorted(result.candles, key=lambda c: c.ts)


def test_candles_survive_a_provider_failure_once_cached(monkeypatch):
    candles = _minutes(datetime(2026, 8, 14, 9, 15), 5)
    intraday.get_candles(
        "TESTCO.NS", "5m", 1, provider=lambda *a, **k: candles, force_refresh=True,
        now=datetime(2026, 8, 14, 16, 0),
    )

    def boom(*a, **k):
        raise ConnectionError("network down")

    result = intraday.get_candles(
        "TESTCO.NS", "5m", 1, provider=boom, force_refresh=True,
        now=datetime(2026, 8, 14, 16, 0),
    )
    assert len(result.candles) == 5
