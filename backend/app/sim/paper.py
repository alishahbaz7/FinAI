"""Paper trading: orders, fills, positions and cash against real prices.

The first working slice of the simulator specced in PAPER_TRADING.md. Two
things are deliberately true from the start, because retrofitting either is a
rewrite:

**Fills are pessimistic.** Market orders pay slippage, and a limit order only
fills if the bar traded *through* the limit rather than merely touching it —
touching means you were somewhere in a queue that may never have reached you.

**Charges are real.** Every fill is costed through `sim/charges.py`, so the
P&L on screen is what you would actually have kept. That is the whole point:
a strategy that looks profitable gross and dies after costs should die here,
where it is free, rather than in your account.

State is derived from the fill log rather than stored alongside it. Cash and
positions are both projections of the same immutable list of fills, so they
cannot drift out of agreement with each other — a class of bug that is
miserable to find once a ledger has thousands of rows.

Current limitation, stated plainly: bars are daily, so a market order placed
mid-session fills at the latest available close, not at a live tick. Intraday
realism arrives with minute bars (phase S0 of the roadmap).
"""

from __future__ import annotations

import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app import market_data, paths
from app.sim.charges import ChargeBreakdown, charges_for_leg

DATA_DIR = paths.data_dir()
DB_FILE = DATA_DIR / "paper_trading.db"

DEFAULT_OPENING_BALANCE = 100_000.0

Side = Literal["buy", "sell"]
Product = Literal["CNC", "MIS"]
OrderType = Literal["MARKET", "LIMIT"]
Exchange = Literal["NSE", "BSE"]

#: Slippage as a fraction of price, by order type. Market orders cross the
#: spread; limit orders never fill worse than their limit, so they pay none.
MARKET_SLIPPAGE = 0.0005  # 5 basis points


class OrderRejected(Exception):
    """The order cannot be accepted — insufficient funds, no price, etc."""


# -- models -----------------------------------------------------------------


class OrderRequest(BaseModel):
    symbol: str = Field(min_length=1)
    side: Side
    quantity: int = Field(gt=0)
    product: Product = "CNC"
    order_type: OrderType = "MARKET"
    limit_price: Optional[float] = Field(default=None, gt=0)
    exchange: Exchange = "NSE"
    #: Why you are taking this trade. Required on purpose — an order without
    #: a stated reason cannot be reviewed later, and reviewing your own
    #: reasoning is the entire mechanism by which discretionary skill
    #: improves. Fifteen seconds now, or a journal full of trades you cannot
    #: explain.
    rationale: str = Field(min_length=3)
    target_price: Optional[float] = Field(default=None, gt=0)
    stop_price: Optional[float] = Field(default=None, gt=0)


class Fill(BaseModel):
    id: str
    order_id: str
    symbol: str
    exchange: str
    side: Side
    product: Product
    quantity: int
    price: float
    charges: float
    charge_detail: Optional[ChargeBreakdown] = None
    filled_on: date
    placed_at: datetime
    rationale: str
    target_price: Optional[float] = None
    stop_price: Optional[float] = None


class Position(BaseModel):
    symbol: str
    product: Product
    quantity: int
    avg_price: float
    invested: float
    realized_pnl: float
    last_price: Optional[float] = None
    current_value: Optional[float] = None
    unrealized_pnl: Optional[float] = None
    unrealized_pnl_pct: Optional[float] = None
    #: What this must reach to break even after both legs' charges.
    breakeven_price: Optional[float] = None


class AccountState(BaseModel):
    opening_balance: float
    cash: float
    invested: float
    current_value: float
    realized_pnl: float
    unrealized_pnl: float
    total_charges_paid: float
    equity: float
    total_pnl: float
    total_pnl_pct: float
    trade_count: int
    positions: list[Position]


# -- storage ----------------------------------------------------------------


def _connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_FILE)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS paper_settings (
            id              INTEGER PRIMARY KEY CHECK (id = 1),
            opening_balance REAL NOT NULL,
            created_at      TEXT NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS paper_fill (
            id           TEXT PRIMARY KEY,
            order_id     TEXT NOT NULL,
            symbol       TEXT NOT NULL,
            exchange     TEXT NOT NULL,
            side         TEXT NOT NULL,
            product      TEXT NOT NULL,
            quantity     INTEGER NOT NULL,
            price        REAL NOT NULL,
            charges      REAL NOT NULL,
            filled_on    TEXT NOT NULL,
            placed_at    TEXT NOT NULL,
            rationale    TEXT NOT NULL DEFAULT '',
            target_price REAL,
            stop_price   REAL
        )
        """
    )
    return conn


def opening_balance() -> float:
    with closing(_connect()) as conn:
        row = conn.execute("SELECT opening_balance FROM paper_settings WHERE id = 1").fetchone()
    return float(row[0]) if row else DEFAULT_OPENING_BALANCE


def set_opening_balance(amount: float) -> None:
    """Set starting capital.

    Default it to what you could actually invest. Practising position sizing
    with ten times your real capital trains a habit you cannot afford.
    """
    if amount <= 0:
        raise ValueError("opening balance must be positive")
    with closing(_connect()) as conn, conn:
        conn.execute(
            """
            INSERT INTO paper_settings (id, opening_balance, created_at)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET opening_balance = excluded.opening_balance
            """,
            (float(amount), datetime.now().isoformat(timespec="seconds")),
        )


def load_fills() -> list[Fill]:
    """Fills in the order they were booked.

    Ordered by rowid, not by `placed_at`: two orders placed in the same
    second carry identical timestamps, and any secondary sort on a random
    UUID can put a sell ahead of the buy that funded it — which silently
    produces a sale from an empty book and wrong P&L for the whole account.
    Insertion order is the only ordering that is always right here.
    """
    with closing(_connect()) as conn:
        rows = conn.execute(
            """
            SELECT id, order_id, symbol, exchange, side, product, quantity, price,
                   charges, filled_on, placed_at, rationale, target_price, stop_price
            FROM paper_fill ORDER BY rowid ASC
            """
        ).fetchall()
    return [
        Fill(
            id=r[0],
            order_id=r[1],
            symbol=r[2],
            exchange=r[3],
            side=r[4],
            product=r[5],
            quantity=r[6],
            price=r[7],
            charges=r[8],
            filled_on=date.fromisoformat(r[9]),
            placed_at=datetime.fromisoformat(r[10]),
            rationale=r[11],
            target_price=r[12],
            stop_price=r[13],
        )
        for r in rows
    ]


def _save_fill(fill: Fill) -> None:
    with closing(_connect()) as conn, conn:
        conn.execute(
            """
            INSERT INTO paper_fill (id, order_id, symbol, exchange, side, product,
                                    quantity, price, charges, filled_on, placed_at,
                                    rationale, target_price, stop_price)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                fill.id,
                fill.order_id,
                fill.symbol,
                fill.exchange,
                fill.side,
                fill.product,
                fill.quantity,
                fill.price,
                fill.charges,
                fill.filled_on.isoformat(),
                fill.placed_at.isoformat(timespec="seconds"),
                fill.rationale,
                fill.target_price,
                fill.stop_price,
            ),
        )


def reset(keep_balance: bool = True) -> None:
    """Wipe the fill log.

    A reset is a real event, not a clean slate — see PAPER_TRADING.md §7 on
    why unlimited do-overs teach the wrong lesson. Kept simple for now; the
    lifetime record across resets belongs with the scorecard.
    """
    balance = opening_balance() if keep_balance else DEFAULT_OPENING_BALANCE
    with closing(_connect()) as conn, conn:
        conn.execute("DELETE FROM paper_fill")
    set_opening_balance(balance)


# -- pricing ----------------------------------------------------------------


@dataclass(frozen=True)
class Quote:
    symbol: str
    price: float
    as_of: date
    high: float
    low: float


def latest_quote(symbol: str, *, lookback_days: int = 30) -> Optional[Quote]:
    bars = market_data.get_bars(symbol, lookback_days)
    if not bars:
        return None
    bar = bars[-1]
    return Quote(symbol=symbol.upper(), price=bar.close, as_of=bar.date, high=bar.high, low=bar.low)


def _fill_price(request: OrderRequest, quote: Quote) -> float:
    """What this order actually gets, not what the screen shows.

    A market order pays the spread. A limit order fills only if the session
    traded through the limit — and then at the better of the limit and where
    the market actually was, never at a price the market never printed.
    """
    if request.order_type == "MARKET":
        drift = quote.price * MARKET_SLIPPAGE
        return round(quote.price + drift if request.side == "buy" else quote.price - drift, 2)

    limit = request.limit_price
    if limit is None:
        raise OrderRejected("A limit order needs a limit price.")

    if request.side == "buy":
        if quote.low > limit:
            raise OrderRejected(
                f"Not filled: {request.symbol.upper()} did not trade at or below "
                f"₹{limit:,.2f} on {quote.as_of:%d %b %Y} (session low ₹{quote.low:,.2f})."
            )
        return round(min(limit, quote.price), 2)

    if quote.high < limit:
        raise OrderRejected(
            f"Not filled: {request.symbol.upper()} did not trade at or above "
            f"₹{limit:,.2f} on {quote.as_of:%d %b %Y} (session high ₹{quote.high:,.2f})."
        )
    return round(max(limit, quote.price), 2)


# -- derived state ----------------------------------------------------------


def _positions_and_cash(
    fills: list[Fill], prices: Optional[dict[str, float]] = None
) -> tuple[list[Position], float, float, float]:
    """Fold the fill log into positions, cash spent, realised P&L and charges."""
    prices = prices or {}
    books: dict[tuple[str, str], dict] = {}
    cash_delta = 0.0
    total_charges = 0.0

    for fill in fills:
        key = (fill.symbol, fill.product)
        book = books.setdefault(
            key, {"quantity": 0, "cost": 0.0, "realized": 0.0}
        )
        gross = fill.quantity * fill.price
        total_charges += fill.charges

        if fill.side == "buy":
            book["quantity"] += fill.quantity
            # Buy-side charges are capitalised into the cost basis, the way a
            # broker reports it. Booking them to cash alone would leave
            # realised P&L flattering every round trip by the entry cost —
            # and the average price on screen would be one you could never
            # actually have got back out at.
            book["cost"] += gross + fill.charges
            cash_delta -= gross + fill.charges
        else:
            sold = min(fill.quantity, book["quantity"])
            avg = book["cost"] / book["quantity"] if book["quantity"] else 0.0
            # Charges are booked against the realised result, so a "winning"
            # trade that only wins gross shows up here as the loss it is.
            book["realized"] += (fill.price - avg) * sold - fill.charges
            book["cost"] -= avg * sold
            book["quantity"] -= sold
            cash_delta += gross - fill.charges

    positions: list[Position] = []
    realized_total = 0.0
    for (symbol, product), book in sorted(books.items()):
        realized_total += book["realized"]
        quantity = int(book["quantity"])
        avg_price = book["cost"] / quantity if quantity else 0.0
        last = prices.get(symbol)

        position = Position(
            symbol=symbol,
            product=product,  # type: ignore[arg-type]
            quantity=quantity,
            avg_price=round(avg_price, 2),
            invested=round(book["cost"], 2),
            realized_pnl=round(book["realized"], 2),
        )
        if quantity > 0 and last is not None:
            value = quantity * last
            unrealized = value - book["cost"]
            position = position.model_copy(
                update={
                    "last_price": round(last, 2),
                    "current_value": round(value, 2),
                    "unrealized_pnl": round(unrealized, 2),
                    "unrealized_pnl_pct": (
                        round(unrealized / book["cost"] * 100, 2) if book["cost"] else None
                    ),
                }
            )
        if quantity > 0:
            positions.append(position)
        elif book["realized"]:
            positions.append(position)

    return positions, cash_delta, realized_total, total_charges


def account_state(*, refresh_prices: bool = True) -> AccountState:
    fills = load_fills()
    open_symbols = sorted({f.symbol for f in fills})

    prices: dict[str, float] = {}
    if refresh_prices:
        for symbol in open_symbols:
            quote = latest_quote(symbol)
            if quote:
                prices[symbol] = quote.price

    positions, cash_delta, realized, charges = _positions_and_cash(fills, prices)
    opening = opening_balance()
    cash = opening + cash_delta

    invested = sum(p.invested for p in positions if p.quantity > 0)
    current_value = sum(p.current_value or 0.0 for p in positions if p.quantity > 0)
    unrealized = sum(p.unrealized_pnl or 0.0 for p in positions if p.quantity > 0)
    equity = cash + current_value
    total_pnl = equity - opening

    return AccountState(
        opening_balance=round(opening, 2),
        cash=round(cash, 2),
        invested=round(invested, 2),
        current_value=round(current_value, 2),
        realized_pnl=round(realized, 2),
        unrealized_pnl=round(unrealized, 2),
        total_charges_paid=round(charges, 2),
        equity=round(equity, 2),
        total_pnl=round(total_pnl, 2),
        total_pnl_pct=round(total_pnl / opening * 100, 2) if opening else 0.0,
        trade_count=len(fills),
        positions=positions,
    )


# -- placing orders ---------------------------------------------------------


def place_order(request: OrderRequest) -> Fill:
    """Validate, price, cost and book an order. Raises OrderRejected."""
    symbol = request.symbol.upper()
    quote = latest_quote(symbol)
    if quote is None:
        raise OrderRejected(
            f"No price history for {symbol}. Indian tickers need an exchange suffix — "
            "RELIANCE.NS for NSE, RELIANCE.BO for BSE."
        )

    price = _fill_price(request.model_copy(update={"symbol": symbol}), quote)

    state = account_state(refresh_prices=False)
    if request.side == "sell":
        held = next(
            (
                p.quantity
                for p in state.positions
                if p.symbol == symbol and p.product == request.product
            ),
            0,
        )
        # No short selling: delivery shorts are not permitted in India, and
        # allowing them here would teach a trade you cannot place.
        if request.quantity > held:
            raise OrderRejected(
                f"You hold {held} share(s) of {symbol} in {request.product}, "
                f"so you cannot sell {request.quantity}."
            )

    charge = charges_for_leg(
        side=request.side,
        product=request.product,
        quantity=request.quantity,
        price=price,
        trade_date=quote.as_of,
        exchange=request.exchange,
    )

    if request.side == "buy":
        outlay = request.quantity * price + charge.total
        if outlay > state.cash:
            raise OrderRejected(
                f"Costs ₹{outlay:,.2f} including ₹{charge.total:,.2f} charges, "
                f"but only ₹{state.cash:,.2f} is available."
            )

    fill = Fill(
        id=str(uuid.uuid4()),
        order_id=str(uuid.uuid4()),
        symbol=symbol,
        exchange=request.exchange,
        side=request.side,
        product=request.product,
        quantity=request.quantity,
        price=price,
        charges=charge.total,
        charge_detail=charge,
        filled_on=quote.as_of,
        placed_at=datetime.now().replace(microsecond=0),
        rationale=request.rationale.strip(),
        target_price=request.target_price,
        stop_price=request.stop_price,
    )
    _save_fill(fill)
    return fill
