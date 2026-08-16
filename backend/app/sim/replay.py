"""Historical replay — the time machine.

The point is repetitions. Live markets give a swing trader perhaps two
hundred decisions a year; replay gives two hundred in an afternoon, each with
an immediate, scored answer. That is the difference between learning to read
a chart and waiting to.

**The right edge is hidden server-side, and that is not a detail.** The API
never returns a bar past the cursor. If future bars reached the browser at all
— even hidden behind a chart's viewport — the whole exercise would be
worthless the first time someone opened devtools, and worthless in a quieter
way long before that, because a person who *knows* the answer is reachable
stops committing to a call. `visible_bars()` slices before serialising, and
every order is priced from the cursor bar or later. There is no client-side
clamp to bypass because there is nothing to clamp.

**Orders fill on the next bar, never the current one.** The cursor bar is the
one you are looking at when you decide; filling on it would let you trade on a
close you have already seen. That single rule is the difference between a
backtest that means something and one that prints money.

Sessions persist so a replay survives a reload, and decisions are immutable
once submitted — you cannot revise a call after seeing what happened.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal, Optional, Sequence

from pydantic import BaseModel, Field

from app import intraday as intraday_data, market_data, paths
from app.market_data import Bar
from app.sim.charges import charges_for_leg

DATA_DIR = paths.data_dir()
DB_FILE = DATA_DIR / "replay.db"

#: Bars shown before the cursor at session start, so there is enough context
#: to read a chart. 200 covers the longest indicator warmup (200-day SMA).
WARMUP_BARS = 200
DEFAULT_CAPITAL = 100_000.0

#: Intervals a replay can run at. Daily reaches back a decade; intraday is
#: bounded by what the price provider keeps — measured, not assumed:
#: 1m and 3m hold about 7 sessions, 5m and 15m about 58, 1h about 400.
#: So intraday replay is for rehearsing recent sessions, and deep historical
#: replay stays a daily-bar exercise.
REPLAY_INTERVALS = ("1d", "1m", "3m", "5m", "15m", "1h")
INTRADAY_LOOKBACK_DAYS = {"1m": 7, "3m": 7, "5m": 60, "15m": 60, "1h": 730}

Side = Literal["buy", "sell"]


class ReplayError(Exception):
    """The session cannot do what was asked."""


class ReplayTrade(BaseModel):
    id: str
    symbol: str
    side: Side
    quantity: int
    price: float
    charges: float
    #: The bar the order filled on — always strictly after the cursor bar the
    #: decision was made from.
    filled_on: date
    decided_on: date
    filled_ts: str = ""
    decided_ts: str = ""
    rationale: str


class ReplayState(BaseModel):
    id: str
    symbol: str
    interval: str = "1d"
    cursor: int
    total_bars: int
    #: The date of the bar currently at the right edge.
    current_date: Optional[date]
    finished: bool

    opening_balance: float
    cash: float
    quantity: int
    avg_price: float
    position_value: Optional[float]
    equity: float
    realized_pnl: float
    unrealized_pnl: float
    total_pnl: float
    total_pnl_pct: float
    charges_paid: float
    trades: list[ReplayTrade]


class VisibleBar(BaseModel):
    date: date
    #: Full timestamp. Intraday charts need it; a date alone would stack every
    #: candle in a session on one x position.
    ts: str = ""
    open: float
    high: float
    low: float
    close: float
    volume: float


# -- persistence ------------------------------------------------------------


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_FILE)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS replay_session (
            id              TEXT PRIMARY KEY,
            symbol          TEXT NOT NULL,
            cursor          INTEGER NOT NULL,
            opening_balance REAL NOT NULL,
            created_at      TEXT NOT NULL,
            trades_json     TEXT NOT NULL DEFAULT '[]',
            active          INTEGER NOT NULL DEFAULT 1
        )
        """
    )
    # Added after the first release; existing local databases predate it.
    columns = {row[1] for row in conn.execute("PRAGMA table_info(replay_session)")}
    if "interval" not in columns:
        conn.execute("ALTER TABLE replay_session ADD COLUMN interval TEXT NOT NULL DEFAULT '1d'")
    return conn


@dataclass(frozen=True)
class _RBar:
    """One replay bar, daily or intraday, in a single shape."""

    ts: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

    @property
    def day(self) -> date:
        return self.ts.date()


@dataclass
class _Session:
    id: str
    symbol: str
    cursor: int
    opening_balance: float
    trades: list[ReplayTrade]
    interval: str = "1d"


def _load(session_id: str) -> _Session:
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT id, symbol, cursor, opening_balance, trades_json, interval "
            "FROM replay_session WHERE id = ?",
            (session_id,),
        ).fetchone()
    if row is None:
        raise ReplayError("No such replay session.")
    return _Session(
        id=row[0],
        symbol=row[1],
        cursor=row[2],
        opening_balance=row[3],
        trades=[ReplayTrade(**t) for t in json.loads(row[4])],
        interval=row[5] or "1d",
    )


def _save(session: _Session) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute(
            "UPDATE replay_session SET cursor = ?, trades_json = ? WHERE id = ?",
            (
                session.cursor,
                json.dumps([json.loads(t.model_dump_json()) for t in session.trades]),
                session.id,
            ),
        )


def active_session_id() -> Optional[str]:
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT id FROM replay_session WHERE active = 1 ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
    return row[0] if row else None


# -- bars -------------------------------------------------------------------


def _bars(symbol: str, interval: str = "1d", lookback_days: int = 3650) -> list[_RBar]:
    if interval != "1d":
        candles = intraday_data.get_candles(
            symbol, interval=interval, lookback_days=INTRADAY_LOOKBACK_DAYS.get(interval, 60)
        ).candles
        if not candles:
            raise ReplayError(
                f"No {interval} history for {symbol.upper()}. Intraday data only "
                "goes back days, not years — try 1d for deep replay."
            )
        if len(candles) < WARMUP_BARS + 20:
            raise ReplayError(
                f"{symbol.upper()} has {len(candles)} {interval} candles — replay "
                f"needs {WARMUP_BARS + 20}. Try a coarser interval or 1d."
            )
        return [
            _RBar(ts=c.ts, open=c.open, high=c.high, low=c.low, close=c.close, volume=c.volume)
            for c in candles
        ]

    bars = market_data.get_bars(symbol, lookback_days)

    # Zero bars is a different failure from a short history, and saying
    # "has only 0 sessions" for it sends people looking for a data problem
    # when they actually typed a company name into a ticker box.
    if not bars:
        raise ReplayError(
            f"No price history for {symbol.upper()} — it may not be a ticker. "
            "Indian tickers need an exchange suffix (TMPV.NS for NSE, "
            "TMPV.BO for BSE); search by company name to find the right one."
        )
    if len(bars) < WARMUP_BARS + 20:
        raise ReplayError(
            f"{symbol.upper()} has only {len(bars)} sessions of history — "
            f"replay needs at least {WARMUP_BARS + 20}. Recently listed or "
            "demerged companies often fall short."
        )
    return [
        _RBar(
            ts=datetime(b.date.year, b.date.month, b.date.day),
            open=b.open, high=b.high, low=b.low, close=b.close, volume=b.volume,
        )
        for b in bars
    ]


def start(
    symbol: str,
    *,
    capital: float = DEFAULT_CAPITAL,
    start_at: Optional[int] = None,
    lookback_days: int = 3650,
    interval: str = "1d",
) -> str:
    """Begin a replay. Returns the session id."""
    symbol = symbol.upper()
    if interval not in REPLAY_INTERVALS:
        raise ReplayError(
            f"{interval!r} is not a replay interval. Use one of: "
            f"{', '.join(REPLAY_INTERVALS)}."
        )
    bars = _bars(symbol, interval, lookback_days)
    cursor = WARMUP_BARS if start_at is None else max(WARMUP_BARS, min(start_at, len(bars) - 2))

    session_id = str(uuid.uuid4())
    with closing(_connect()) as conn, conn:
        conn.execute("UPDATE replay_session SET active = 0")
        conn.execute(
            """
            INSERT INTO replay_session
                (id, symbol, cursor, opening_balance, created_at, trades_json, active, interval)
            VALUES (?,?,?,?,?,'[]',1,?)
            """,
            (
                session_id,
                symbol,
                cursor,
                float(capital),
                datetime.now().isoformat(timespec="seconds"),
                interval,
            ),
        )
    return session_id


def visible_bars(session_id: str) -> list[VisibleBar]:
    """Everything up to and including the cursor — and nothing after it."""
    session = _load(session_id)
    bars = _bars(session.symbol, session.interval)
    # The slice is the whole security model. Do not widen it for convenience.
    return [
        VisibleBar(
            date=b.day,
            ts=b.ts.isoformat(),
            open=b.open,
            high=b.high,
            low=b.low,
            close=b.close,
            volume=b.volume,
        )
        for b in bars[: session.cursor + 1]
    ]


def step(session_id: str, bars_forward: int = 1) -> ReplayState:
    """Advance the clock. There is deliberately no way to go back."""
    if bars_forward < 1:
        raise ReplayError("Replay only moves forward.")
    session = _load(session_id)
    bars = _bars(session.symbol, session.interval)
    session.cursor = min(session.cursor + bars_forward, len(bars) - 1)
    _save(session)
    return _state(session, bars)


# -- trading ----------------------------------------------------------------


def place(
    session_id: str, side: Side, quantity: int, rationale: str
) -> ReplayTrade:
    """Trade at the replay cursor, filling on the *next* bar's open."""
    if quantity <= 0:
        raise ReplayError("Quantity must be positive.")
    if len(rationale.strip()) < 3:
        raise ReplayError("Say why you're taking this trade.")

    session = _load(session_id)
    bars = _bars(session.symbol, session.interval)

    if session.cursor + 1 >= len(bars):
        raise ReplayError("The replay has reached the end of available history.")

    decision_bar = bars[session.cursor]
    fill_bar = bars[session.cursor + 1]
    # Next bar's open, not the cursor bar's close: you decided while looking
    # at the close, so filling there would be trading on information you only
    # had after the fact.
    price = round(fill_bar.open, 2)

    state = _state(session, bars)
    if side == "sell" and quantity > state.quantity:
        raise ReplayError(f"You hold {state.quantity} share(s); cannot sell {quantity}.")

    charge = charges_for_leg(
        side=side,
        product="CNC" if session.interval == "1d" else "MIS",
        quantity=quantity,
        price=price,
        trade_date=fill_bar.day,
    )
    if side == "buy" and quantity * price + charge.total > state.cash:
        raise ReplayError(
            f"Costs ₹{quantity * price + charge.total:,.2f} but only "
            f"₹{state.cash:,.2f} is available."
        )

    trade = ReplayTrade(
        id=str(uuid.uuid4()),
        symbol=session.symbol,
        side=side,
        quantity=quantity,
        price=price,
        charges=charge.total,
        filled_on=fill_bar.day,
        decided_on=decision_bar.day,
        filled_ts=fill_bar.ts.isoformat(),
        decided_ts=decision_bar.ts.isoformat(),
        rationale=rationale.strip(),
    )
    session.trades.append(trade)
    _save(session)
    return trade


def _state(session: _Session, bars: Sequence[_RBar]) -> ReplayState:
    quantity = 0
    cost = 0.0
    realized = 0.0
    cash = session.opening_balance
    charges = 0.0

    for trade in session.trades:
        gross = trade.quantity * trade.price
        charges += trade.charges
        if trade.side == "buy":
            quantity += trade.quantity
            cost += gross + trade.charges  # entry charges capitalised
            cash -= gross + trade.charges
        else:
            sold = min(trade.quantity, quantity)
            avg = cost / quantity if quantity else 0.0
            realized += (trade.price - avg) * sold - trade.charges
            cost -= avg * sold
            quantity -= sold
            cash += gross - trade.charges

    cursor_bar = bars[min(session.cursor, len(bars) - 1)]
    position_value = quantity * cursor_bar.close if quantity else None
    unrealized = (position_value - cost) if position_value is not None else 0.0
    equity = cash + (position_value or 0.0)
    total_pnl = equity - session.opening_balance

    return ReplayState(
        id=session.id,
        symbol=session.symbol,
        interval=session.interval,
        cursor=session.cursor,
        total_bars=len(bars),
        current_date=cursor_bar.day,
        finished=session.cursor >= len(bars) - 1,
        opening_balance=round(session.opening_balance, 2),
        cash=round(cash, 2),
        quantity=quantity,
        avg_price=round(cost / quantity, 2) if quantity else 0.0,
        position_value=round(position_value, 2) if position_value is not None else None,
        equity=round(equity, 2),
        realized_pnl=round(realized, 2),
        unrealized_pnl=round(unrealized, 2),
        total_pnl=round(total_pnl, 2),
        total_pnl_pct=round(total_pnl / session.opening_balance * 100, 2),
        charges_paid=round(charges, 2),
        trades=session.trades,
    )


def state(session_id: str) -> ReplayState:
    session = _load(session_id)
    return _state(session, _bars(session.symbol, session.interval))
