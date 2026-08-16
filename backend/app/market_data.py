"""OHLCV price history, cached locally in SQLite.

The cache is the point, not an optimisation: it keeps the app usable
offline, keeps request volume low enough not to get rate-limited, and means
a chart redraw never waits on the network. Bars are immutable once a
session closes, so cached history stays valid indefinitely — only the
trailing edge needs refreshing.

The provider is injected rather than imported at call sites, so the cache
logic is testable without touching the network, and swapping yfinance for a
broker API later touches only `_yfinance_provider`.
"""

import math
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Optional, Sequence

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
CACHE_FILE = DATA_DIR / "market_cache.db"

# Weekend-tolerant: a Monday request shouldn't refetch because Saturday and
# Sunday produced no bars.
STALE_AFTER_DAYS = 4


@dataclass(frozen=True)
class Bar:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: float


Provider = Callable[[str, int], Sequence[Bar]]


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(CACHE_FILE)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS price_bars (
            symbol TEXT NOT NULL,
            date   TEXT NOT NULL,
            open   REAL NOT NULL,
            high   REAL NOT NULL,
            low    REAL NOT NULL,
            close  REAL NOT NULL,
            volume REAL NOT NULL,
            PRIMARY KEY (symbol, date)
        )
        """
    )
    # How deep we have ever fetched per symbol. Without this, a symbol first
    # requested with a short lookback would stay short forever: its trailing
    # edge is fresh, so nothing triggers a refetch, and a later request for
    # more history would silently return the short series.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS fetch_depth (
            symbol       TEXT PRIMARY KEY,
            max_lookback INTEGER NOT NULL
        )
        """
    )
    return conn


def fetched_depth(symbol: str) -> int:
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT max_lookback FROM fetch_depth WHERE symbol = ?", (symbol.upper(),)
        ).fetchone()
    return int(row[0]) if row else 0


def _record_depth(symbol: str, lookback_days: int) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute(
            """
            INSERT INTO fetch_depth (symbol, max_lookback) VALUES (?, ?)
            ON CONFLICT(symbol) DO UPDATE SET
                max_lookback = MAX(max_lookback, excluded.max_lookback)
            """,
            (symbol.upper(), int(lookback_days)),
        )


def save_bars(symbol: str, bars: Sequence[Bar]) -> int:
    if not bars:
        return 0
    rows = [
        (symbol.upper(), b.date.isoformat(), b.open, b.high, b.low, b.close, b.volume)
        for b in bars
    ]
    with closing(_connect()) as conn, conn:
        conn.executemany(
            """
            INSERT INTO price_bars (symbol, date, open, high, low, close, volume)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(symbol, date) DO UPDATE SET
                open=excluded.open, high=excluded.high, low=excluded.low,
                close=excluded.close, volume=excluded.volume
            """,
            rows,
        )
    return len(rows)


def load_bars(symbol: str, since: Optional[date] = None) -> list[Bar]:
    query = "SELECT date, open, high, low, close, volume FROM price_bars WHERE symbol = ?"
    params: list = [symbol.upper()]
    if since is not None:
        query += " AND date >= ?"
        params.append(since.isoformat())
    query += " ORDER BY date ASC"

    with closing(_connect()) as conn:
        rows = conn.execute(query, params).fetchall()

    return [
        Bar(
            date=date.fromisoformat(row[0]),
            open=row[1],
            high=row[2],
            low=row[3],
            close=row[4],
            volume=row[5],
        )
        for row in rows
    ]


def latest_cached_date(symbol: str) -> Optional[date]:
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT MAX(date) FROM price_bars WHERE symbol = ?", (symbol.upper(),)
        ).fetchone()
    return date.fromisoformat(row[0]) if row and row[0] else None


def cached_symbols() -> list[str]:
    with closing(_connect()) as conn:
        rows = conn.execute(
            "SELECT symbol, COUNT(*), MAX(date) FROM price_bars GROUP BY symbol ORDER BY symbol"
        ).fetchall()
    return [row[0] for row in rows]


def _yfinance_provider(symbol: str, lookback_days: int) -> list[Bar]:
    import yfinance as yf

    # Ask for a little more than requested: non-trading days mean calendar
    # days and bars are not one-to-one.
    period_days = max(lookback_days + 10, 30)
    history = yf.Ticker(symbol).history(period=f"{period_days}d", auto_adjust=False)
    if history is None or history.empty:
        return []

    bars: list[Bar] = []
    for index, row in history.iterrows():
        bar_date = index.date() if hasattr(index, "date") else datetime.fromisoformat(str(index)).date()
        try:
            prices = (row["Open"], row["High"], row["Low"], row["Close"])
            # A NaN price is a data gap — routine on thinly traded BSE
            # symbols, which quote a session with no trades. It has to be
            # tested for explicitly because float(nan) does not raise: left
            # alone the NaN reaches SQLite as NULL, fails the NOT NULL
            # constraint, and takes the entire fetch down with it.
            if any(p is None or math.isnan(float(p)) for p in prices):
                continue

            volume = row.get("Volume", 0)
            volume = (
                0.0 if volume is None or math.isnan(float(volume)) else float(volume)
            )

            bars.append(
                Bar(
                    date=bar_date,
                    open=float(row["Open"]),
                    high=float(row["High"]),
                    low=float(row["Low"]),
                    close=float(row["Close"]),
                    volume=volume,
                )
            )
        except (TypeError, ValueError):
            continue
    return bars


def is_stale(symbol: str, today: Optional[date] = None) -> bool:
    today = today or date.today()
    latest = latest_cached_date(symbol)
    if latest is None:
        return True
    return (today - latest) > timedelta(days=STALE_AFTER_DAYS)


def get_bars(
    symbol: str,
    lookback_days: int = 400,
    *,
    provider: Optional[Provider] = None,
    force_refresh: bool = False,
    today: Optional[date] = None,
) -> list[Bar]:
    """Bars for `symbol`, served from cache and refreshed when stale.

    If a refresh fails but cached bars exist, the cached bars are returned —
    a network blip should degrade the chart's freshness, not break it.
    """
    today = today or date.today()
    symbol = symbol.upper()

    # Refetch when the trailing edge is stale, or when this request reaches
    # further back than anything fetched for this symbol before.
    needs_deeper_history = lookback_days > fetched_depth(symbol)

    if force_refresh or needs_deeper_history or is_stale(symbol, today=today):
        fetch = provider or _yfinance_provider
        try:
            fetched = fetch(symbol, lookback_days)
            if fetched:
                save_bars(symbol, fetched)
            # Record the attempt either way: a symbol that genuinely has less
            # history than requested must not refetch on every single call.
            _record_depth(symbol, lookback_days)
        except Exception:
            if not load_bars(symbol):
                raise

    since = today - timedelta(days=lookback_days)
    return load_bars(symbol, since=since)
