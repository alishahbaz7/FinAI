from datetime import date, timedelta

import pytest

from app import market_data
from app.market_data import Bar


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    """Point the SQLite cache at a temp file so tests never touch real data."""
    monkeypatch.setattr(market_data, "DATA_DIR", tmp_path)
    monkeypatch.setattr(market_data, "CACHE_FILE", tmp_path / "market_cache.db")
    yield


def make_bars(start: date, count: int, base: float = 100.0) -> list[Bar]:
    return [
        Bar(
            date=start + timedelta(days=i),
            open=base + i,
            high=base + i + 1,
            low=base + i - 1,
            close=base + i + 0.5,
            volume=1000 + i,
        )
        for i in range(count)
    ]


def test_save_and_load_round_trip():
    bars = make_bars(date(2026, 1, 1), 3)
    assert market_data.save_bars("TEST.NS", bars) == 3

    loaded = market_data.load_bars("TEST.NS")
    assert len(loaded) == 3
    assert loaded[0].date == date(2026, 1, 1)
    assert loaded[-1].close == pytest.approx(102.5)


def test_saving_the_same_date_twice_updates_rather_than_duplicates():
    day = date(2026, 1, 1)
    market_data.save_bars("TEST.NS", [Bar(day, 1, 2, 0.5, 1.5, 10)])
    market_data.save_bars("TEST.NS", [Bar(day, 9, 9, 9, 9, 99)])

    loaded = market_data.load_bars("TEST.NS")
    assert len(loaded) == 1
    assert loaded[0].close == 9


def test_symbols_are_stored_case_insensitively():
    market_data.save_bars("test.ns", make_bars(date(2026, 1, 1), 2))
    assert len(market_data.load_bars("TEST.NS")) == 2


def test_cache_is_stale_when_empty_or_old():
    today = date(2026, 6, 10)
    assert market_data.is_stale("NOTHING.NS", today=today) is True

    market_data.save_bars("FRESH.NS", [Bar(date(2026, 6, 9), 1, 1, 1, 1, 1)])
    assert market_data.is_stale("FRESH.NS", today=today) is False

    market_data.save_bars("OLD.NS", [Bar(date(2026, 5, 1), 1, 1, 1, 1, 1)])
    assert market_data.is_stale("OLD.NS", today=today) is True


def test_weekend_does_not_make_a_friday_close_stale():
    # Friday's bar, read on Monday — no bars exist for Sat/Sun, so this must
    # not trigger a refetch.
    friday = date(2026, 6, 5)
    monday = date(2026, 6, 8)
    market_data.save_bars("WKND.NS", [Bar(friday, 1, 1, 1, 1, 1)])
    assert market_data.is_stale("WKND.NS", today=monday) is False


def test_get_bars_uses_cache_without_calling_provider():
    today = date(2026, 6, 10)
    market_data.save_bars("CACHED.NS", make_bars(date(2026, 6, 1), 9))
    # Record the depth a prior fetch would have left behind; without it the
    # cache can't tell how far back it actually reaches.
    market_data._record_depth("CACHED.NS", 400)

    calls: list[str] = []

    def provider(symbol, lookback_days):
        calls.append(symbol)
        return []

    bars = market_data.get_bars("CACHED.NS", 400, provider=provider, today=today)
    assert calls == []
    assert len(bars) == 9


def test_get_bars_fetches_when_stale_then_caches():
    today = date(2026, 6, 10)
    fetched = make_bars(date(2026, 6, 1), 9)
    calls: list[str] = []

    def provider(symbol, lookback_days):
        calls.append(symbol)
        return fetched

    bars = market_data.get_bars("NEW.NS", 400, provider=provider, today=today)
    assert calls == ["NEW.NS"]
    assert len(bars) == 9
    # Second call is served from cache.
    assert market_data.get_bars("NEW.NS", 400, provider=provider, today=today)
    assert calls == ["NEW.NS"]


def test_provider_failure_falls_back_to_cached_bars():
    today = date(2026, 6, 10)
    market_data.save_bars("FLAKY.NS", make_bars(date(2026, 5, 1), 5))

    def failing_provider(symbol, lookback_days):
        raise ConnectionError("network down")

    # Cache is stale, the refresh fails — stale bars beat no chart at all.
    bars = market_data.get_bars("FLAKY.NS", 400, provider=failing_provider, today=today)
    assert len(bars) == 5


def test_provider_failure_with_no_cache_raises():
    def failing_provider(symbol, lookback_days):
        raise ConnectionError("network down")

    with pytest.raises(ConnectionError):
        market_data.get_bars("MISSING.NS", 400, provider=failing_provider, today=date(2026, 6, 10))


def test_asking_for_more_history_than_cached_triggers_a_deeper_fetch():
    """A shallow first fetch must not cap every later request.

    The trailing edge stays fresh after a short fetch, so staleness alone
    never triggers a refetch — a 400-day request would silently return the
    90-day series and long indicators like SMA-200 would never appear.
    """
    today = date(2026, 6, 10)
    requested: list[int] = []

    def provider(symbol, lookback_days):
        requested.append(lookback_days)
        return make_bars(today - timedelta(days=lookback_days - 1), lookback_days)

    shallow = market_data.get_bars("DEEP.NS", 90, provider=provider, today=today)
    assert requested == [90]
    assert len(shallow) == 90

    deep = market_data.get_bars("DEEP.NS", 400, provider=provider, today=today)
    assert requested == [90, 400], "deeper request should have refetched"
    assert len(deep) > len(shallow)


def test_a_repeated_deep_request_does_not_refetch():
    # Recorded depth must persist even when the provider genuinely returns
    # less history than asked for, or every call would hit the network.
    today = date(2026, 6, 10)
    calls: list[int] = []

    def short_provider(symbol, lookback_days):
        calls.append(lookback_days)
        return make_bars(today - timedelta(days=9), 10)

    market_data.get_bars("YOUNG.NS", 400, provider=short_provider, today=today)
    market_data.get_bars("YOUNG.NS", 400, provider=short_provider, today=today)
    assert calls == [400]


def test_get_bars_trims_to_the_lookback_window():
    today = date(2026, 6, 10)
    market_data.save_bars("LONG.NS", make_bars(date(2026, 1, 1), 150))

    # The cached tail is older than the staleness window, so a provider must
    # be injected — without one this would reach the real network.
    bars = market_data.get_bars(
        "LONG.NS", lookback_days=30, provider=lambda symbol, days: [], today=today
    )

    assert bars
    assert all(b.date >= today - timedelta(days=30) for b in bars)
