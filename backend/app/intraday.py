"""Intraday OHLCV candles, cached locally.

Companion to `market_data.py`, which handles daily bars. Kept separate rather
than bolted on because intraday data behaves differently in every way that
matters: it is keyed by timestamp not date, it expires (providers only serve a
short window at fine granularity), and it arrives in far larger volumes.

**On the data source.** The plan named `openchart` — a wrapper around NSE's own
charting backend — as the primary intraday feed. It was spiked and it does not
work: `search()` returns a symbol master, but `historical()` returns zero rows
at every interval and every window. The NSE endpoint behind it has evidently
changed. That is precisely the fragility an unofficial endpoint carries, and
why the provider here is injected rather than imported at call sites.

So the working feed is Yahoo via `yfinance`, whose intraday coverage is real
but strictly bounded — and those bounds are the important part, because asking
for more silently returns less rather than erroring:

    1m   → 7 days      5m/15m/30m → 60 days      1h → 730 days

Requests are clamped to those limits and the clamp is reported, so a caller
asking for a year of one-minute bars is told it got a week rather than
quietly charting one.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Optional, Sequence

from app import paths

DATA_DIR = paths.data_dir()
CACHE_FILE = DATA_DIR / "intraday_cache.db"

#: Provider ceilings, in calendar days. Exceeding them returns *less* data
#: without an error, which is worse than a failure.
MAX_LOOKBACK_DAYS = {
    "1m": 7,
    "2m": 60,
    "3m": 7,
    "5m": 60,
    "15m": 60,
    "30m": 60,
    "60m": 730,
    "1h": 730,
}

#: Yahoo has no 3-minute interval, so it is built by folding 1-minute candles
#: three at a time — and therefore inherits 1m's seven-day ceiling. NSE opens
#: at 9:15, and 15 divides by 3, so buckets aligned to the hour also align to
#: the session.
DERIVED_INTERVALS = {"3m": ("1m", 3)}

SUPPORTED_INTERVALS = tuple(MAX_LOOKBACK_DAYS)


class IntervalNotSupported(ValueError):
    pass


@dataclass(frozen=True)
class Candle:
    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def session(self) -> date:
        return self.ts.date()


Provider = Callable[[str, str, int], Sequence[Candle]]


def clamp_lookback(interval: str, lookback_days: int) -> tuple[int, bool]:
    """Requested window trimmed to what the provider will actually serve."""
    if interval not in MAX_LOOKBACK_DAYS:
        raise IntervalNotSupported(
            f"{interval!r} is not an intraday interval. Supported: "
            f"{', '.join(SUPPORTED_INTERVALS)}."
        )
    ceiling = MAX_LOOKBACK_DAYS[interval]
    return (min(lookback_days, ceiling), lookback_days > ceiling)


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CACHE_FILE)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS intraday_bars (
            symbol   TEXT NOT NULL,
            interval TEXT NOT NULL,
            ts       TEXT NOT NULL,
            open     REAL NOT NULL,
            high     REAL NOT NULL,
            low      REAL NOT NULL,
            close    REAL NOT NULL,
            volume   REAL NOT NULL,
            PRIMARY KEY (symbol, interval, ts)
        )
        """
    )
    return conn


def save_candles(symbol: str, interval: str, candles: Sequence[Candle]) -> int:
    if not candles:
        return 0
    rows = [
        (symbol.upper(), interval, c.ts.isoformat(), c.open, c.high, c.low, c.close, c.volume)
        for c in candles
    ]
    with closing(_connect()) as conn, conn:
        conn.executemany(
            """
            INSERT INTO intraday_bars (symbol, interval, ts, open, high, low, close, volume)
            VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(symbol, interval, ts) DO UPDATE SET
                open=excluded.open, high=excluded.high, low=excluded.low,
                close=excluded.close, volume=excluded.volume
            """,
            rows,
        )
    return len(rows)


def load_candles(
    symbol: str, interval: str, since: Optional[datetime] = None
) -> list[Candle]:
    query = (
        "SELECT ts, open, high, low, close, volume FROM intraday_bars "
        "WHERE symbol = ? AND interval = ?"
    )
    params: list = [symbol.upper(), interval]
    if since is not None:
        query += " AND ts >= ?"
        params.append(since.isoformat())
    query += " ORDER BY ts ASC"

    with closing(_connect()) as conn:
        rows = conn.execute(query, params).fetchall()
    return [
        Candle(
            ts=datetime.fromisoformat(r[0]),
            open=r[1],
            high=r[2],
            low=r[3],
            close=r[4],
            volume=r[5],
        )
        for r in rows
    ]


def latest_cached(symbol: str, interval: str) -> Optional[datetime]:
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT MAX(ts) FROM intraday_bars WHERE symbol = ? AND interval = ?",
            (symbol.upper(), interval),
        ).fetchone()
    return datetime.fromisoformat(row[0]) if row and row[0] else None


def _fold(candles: Sequence[Candle], minutes: int) -> list[Candle]:
    """Aggregate finer candles into `minutes`-wide buckets."""
    buckets: dict[datetime, list[Candle]] = {}
    for candle in candles:
        stamp = candle.ts.replace(
            minute=(candle.ts.minute // minutes) * minutes, second=0, microsecond=0
        )
        buckets.setdefault(stamp, []).append(candle)

    folded: list[Candle] = []
    for stamp in sorted(buckets):
        group = buckets[stamp]
        folded.append(
            Candle(
                ts=stamp,
                open=group[0].open,
                high=max(c.high for c in group),
                low=min(c.low for c in group),
                close=group[-1].close,
                volume=sum(c.volume for c in group),
            )
        )
    return folded


def _yfinance_provider(symbol: str, interval: str, lookback_days: int) -> list[Candle]:
    import math

    import yfinance as yf

    if interval in DERIVED_INTERVALS:
        base, minutes = DERIVED_INTERVALS[interval]
        return _fold(_yfinance_provider(symbol, base, lookback_days), minutes)

    yf_interval = "60m" if interval == "1h" else interval
    # Ask for more than requested. A one-day window asked for on a Sunday
    # covers no trading at all and comes back empty; sessions are trimmed to
    # the requested count after the fetch instead.
    ceiling = MAX_LOOKBACK_DAYS[interval]
    period_days = min(ceiling, max(lookback_days * 2 + 5, 7))
    history = yf.Ticker(symbol).history(
        period=f"{period_days}d", interval=yf_interval, auto_adjust=False
    )
    if history is None or history.empty:
        return []

    candles: list[Candle] = []
    for index, row in history.iterrows():
        try:
            prices = (row["Open"], row["High"], row["Low"], row["Close"])
            # Same NaN trap as the daily feed: float(nan) does not raise, and
            # a NaN reaching SQLite fails the NOT NULL constraint, killing the
            # whole fetch over one empty minute.
            if any(p is None or math.isnan(float(p)) for p in prices):
                continue
            volume = row.get("Volume", 0)
            volume = 0.0 if volume is None or math.isnan(float(volume)) else float(volume)

            stamp = index.to_pydatetime() if hasattr(index, "to_pydatetime") else index
            candles.append(
                Candle(
                    # Naive local timestamps: the cache key must be stable, and
                    # a tz-aware value round-trips through isoformat differently
                    # depending on the provider's offset handling.
                    ts=stamp.replace(tzinfo=None),
                    open=float(row["Open"]),
                    high=float(row["High"]),
                    low=float(row["Low"]),
                    close=float(row["Close"]),
                    volume=volume,
                )
            )
        except (TypeError, ValueError):
            continue
    return candles


@dataclass(frozen=True)
class IntradayResult:
    symbol: str
    interval: str
    candles: list[Candle]
    #: True when the requested window exceeded what the provider serves.
    clamped: bool
    requested_days: int
    effective_days: int

    @property
    def note(self) -> Optional[str]:
        if not self.clamped:
            return None
        return (
            f"{self.interval} data is only available for {self.effective_days} days "
            f"(you asked for {self.requested_days}) — showing what exists."
        )


def get_candles(
    symbol: str,
    interval: str = "5m",
    lookback_days: int = 30,
    *,
    provider: Optional[Provider] = None,
    force_refresh: bool = False,
    now: Optional[datetime] = None,
) -> IntradayResult:
    """Candles for `symbol`, served from cache and refreshed when stale.

    Staleness is judged in units of the interval itself: 5-minute data more
    than a few bars old is worth refetching, while the same age is irrelevant
    for hourly.
    """
    if interval not in MAX_LOOKBACK_DAYS:
        raise IntervalNotSupported(
            f"{interval!r} is not an intraday interval. Supported: "
            f"{', '.join(SUPPORTED_INTERVALS)}."
        )

    symbol = symbol.upper()
    now = now or datetime.now()
    effective_days, clamped = clamp_lookback(interval, lookback_days)

    latest = latest_cached(symbol, interval)
    stale = latest is None or (now - latest) > timedelta(days=1)

    if force_refresh or stale:
        fetch = provider or _yfinance_provider
        try:
            fetched = fetch(symbol, interval, effective_days)
            if fetched:
                save_candles(symbol, interval, fetched)
        except Exception:
            # A network blip degrades freshness, it does not empty the chart.
            if not load_candles(symbol, interval):
                raise

    # Trim to the last N *sessions*. Calendar-day arithmetic silently drops a
    # Friday when the chart is opened on a Sunday, which reads as "no data"
    # for a perfectly normal symbol.
    everything = load_candles(symbol, interval)
    sessions = sorted({c.session for c in everything})
    keep = set(sessions[-effective_days:]) if sessions else set()
    candles = [c for c in everything if c.session in keep]

    return IntradayResult(
        symbol=symbol,
        interval=interval,
        candles=candles,
        clamped=clamped,
        requested_days=lookback_days,
        effective_days=effective_days,
    )
