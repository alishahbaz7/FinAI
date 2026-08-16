"""Grade your trading, not your stock picking.

The base-rate engine found essentially no edge in classic indicator signals
across RELIANCE, TCS, HDFCBANK, INFY and the Nifty. If the edge is not in the
signals, it is in position sizing, risk control and execution — none of which
any chart shows you. This measures those.

Every paper order already captures a rationale, a target and a stop. Until
now nothing read them back. The gap between *what you said you would do* and
*what you did* is the single most useful thing in the fill log, and it was
sitting there unexamined.

**Trades are matched FIFO, not by average cost.** The portfolio views use
average cost, which is right for "what is this holding worth". It is wrong
here: a scorecard needs a *trade* — one entry, carrying one thesis, closed at
one exit. Averaging two entries together destroys the link between a decision
and its outcome, which is the only thing being graded.

**Expectancy is reported in R**, multiples of the risk you defined by your own
stop. Rupee P&L confuses skill with position size; R does not. A trader making
+0.4R on average is doing well whether they risk ₹500 or ₹50,000 a trade.
Trades placed without a stop have no R, and are counted separately rather than
assumed to have risked nothing.
"""

from __future__ import annotations

import statistics
from collections import deque
from dataclasses import dataclass, field
from datetime import date
from typing import Optional, Sequence

from pydantic import BaseModel

from app.sim.paper import Fill, load_fills

#: A same-day re-entry after a loss. Not proof of tilt, but the pattern worth
#: showing someone who insists they are calm.
REVENGE_WINDOW_DAYS = 0
#: Below this many closed trades, every ratio here is noise.
MIN_TRADES_FOR_STATS = 5


class ClosedTrade(BaseModel):
    symbol: str
    product: str
    quantity: int
    entry_date: date
    exit_date: date
    #: Includes the entry charges apportioned per share, so it is the price
    #: that actually had to be cleared.
    entry_price: float
    exit_price: float
    gross_pnl: float
    charges: float
    net_pnl: float
    return_pct: float
    holding_days: int

    rationale: str
    target_price: Optional[float] = None
    stop_price: Optional[float] = None
    #: Net P&L as a multiple of the risk the stop defined. None without a stop.
    r_multiple: Optional[float] = None
    outcome: str


class Flag(BaseModel):
    code: str
    severity: str  # "info" | "watch" | "serious"
    message: str


class Breakdown(BaseModel):
    key: str
    trades: int
    win_rate_pct: float
    net_pnl: float
    expectancy_r: Optional[float] = None


class Scorecard(BaseModel):
    trades: int
    open_positions: int
    wins: int
    losses: int
    win_rate_pct: float

    net_pnl: float
    gross_pnl: float
    total_charges: float
    #: What proportion of your gross winnings went to costs. The quietest way
    #: an account bleeds out.
    charges_pct_of_gross: Optional[float]

    avg_win: float
    avg_loss: float
    profit_factor: Optional[float]
    #: Mean R across trades that defined a stop — the number that predicts
    #: survival better than win rate does.
    expectancy_r: Optional[float]
    r_trades: int

    max_drawdown: float
    best_trade: Optional[float]
    worst_trade: Optional[float]

    avg_holding_days: Optional[float]
    avg_holding_days_winners: Optional[float]
    avg_holding_days_losers: Optional[float]

    #: Share of trades with a plan that were exited the way the plan said.
    plan_adherence_pct: Optional[float]
    planned_trades: int

    flags: list[Flag]
    by_symbol: list[Breakdown]
    by_outcome: list[Breakdown]
    note: str
    sufficient: bool


@dataclass
class _Lot:
    """One buy, still open, carrying the thesis it was placed on."""

    quantity: int
    price: float  # per share, entry charges included
    entered: date
    rationale: str
    target: Optional[float]
    stop: Optional[float]


def _classify(trade_exit: float, entry: float, target: Optional[float], stop: Optional[float]) -> str:
    """What actually happened, against what was planned."""
    if target is None and stop is None:
        return "no plan"
    if target is not None and trade_exit >= target:
        return "target hit"
    if stop is not None and trade_exit <= stop:
        return "stopped out"
    if trade_exit >= entry:
        # Closed in profit but short of the target — the classic move that
        # feels disciplined and quietly caps every winner.
        return "cut winner early"
    return "cut loss early"


def closed_trades(fills: Optional[Sequence[Fill]] = None) -> list[ClosedTrade]:
    """Match sells against buys FIFO into completed trades."""
    fills = list(fills) if fills is not None else load_fills()
    books: dict[tuple[str, str], deque[_Lot]] = {}
    trades: list[ClosedTrade] = []

    for fill in fills:
        key = (fill.symbol, fill.product)
        book = books.setdefault(key, deque())
        per_share_charge = fill.charges / fill.quantity if fill.quantity else 0.0

        if fill.side == "buy":
            book.append(
                _Lot(
                    quantity=fill.quantity,
                    price=fill.price + per_share_charge,
                    entered=fill.filled_on,
                    rationale=fill.rationale,
                    target=fill.target_price,
                    stop=fill.stop_price,
                )
            )
            continue

        remaining = fill.quantity
        while remaining > 0 and book:
            lot = book[0]
            matched = min(remaining, lot.quantity)
            gross = (fill.price - lot.price) * matched
            charge_share = per_share_charge * matched
            net = gross - charge_share
            invested = lot.price * matched

            r_multiple = None
            if lot.stop and lot.price > lot.stop:
                risk_per_share = lot.price - lot.stop
                r_multiple = round(net / matched / risk_per_share, 2)

            trades.append(
                ClosedTrade(
                    symbol=fill.symbol,
                    product=fill.product,
                    quantity=matched,
                    entry_date=lot.entered,
                    exit_date=fill.filled_on,
                    entry_price=round(lot.price, 2),
                    exit_price=round(fill.price, 2),
                    gross_pnl=round(gross, 2),
                    charges=round(charge_share, 2),
                    net_pnl=round(net, 2),
                    return_pct=round(net / invested * 100, 2) if invested else 0.0,
                    holding_days=(fill.filled_on - lot.entered).days,
                    rationale=lot.rationale,
                    target_price=lot.target,
                    stop_price=lot.stop,
                    r_multiple=r_multiple,
                    outcome=_classify(fill.price, lot.price, lot.target, lot.stop),
                )
            )

            lot.quantity -= matched
            remaining -= matched
            if lot.quantity == 0:
                book.popleft()

    return trades


def _mean(values: Sequence[float]) -> Optional[float]:
    return round(statistics.fmean(values), 2) if values else None


def _breakdowns(trades: Sequence[ClosedTrade], attribute: str) -> list[Breakdown]:
    groups: dict[str, list[ClosedTrade]] = {}
    for trade in trades:
        groups.setdefault(str(getattr(trade, attribute)), []).append(trade)

    out: list[Breakdown] = []
    for key, group in groups.items():
        wins = [t for t in group if t.net_pnl > 0]
        rs = [t.r_multiple for t in group if t.r_multiple is not None]
        out.append(
            Breakdown(
                key=key,
                trades=len(group),
                win_rate_pct=round(len(wins) / len(group) * 100, 1),
                net_pnl=round(sum(t.net_pnl for t in group), 2),
                expectancy_r=_mean(rs),
            )
        )
    return sorted(out, key=lambda b: -b.trades)


def _flags(trades: Sequence[ClosedTrade]) -> list[Flag]:
    """Behavioural patterns worth seeing. Descriptive, never scolding."""
    flags: list[Flag] = []
    if not trades:
        return flags

    losers = [t for t in trades if t.net_pnl < 0]
    winners = [t for t in trades if t.net_pnl > 0]

    # Holding losers longer than winners is the most common destructive
    # habit in retail trading, and it is invisible without this comparison.
    if winners and losers:
        win_hold = statistics.fmean(t.holding_days for t in winners)
        loss_hold = statistics.fmean(t.holding_days for t in losers)
        if loss_hold > win_hold * 1.5 and loss_hold - win_hold >= 1:
            flags.append(
                Flag(
                    code="losers_held_longer",
                    severity="serious",
                    message=(
                        f"You hold losers {loss_hold:.1f} days on average but winners "
                        f"{win_hold:.1f} — cutting gains short while hoping losses back."
                    ),
                )
            )

    # Same-day re-entry straight after a loss.
    revenge = 0
    for previous, following in zip(trades, trades[1:]):
        if previous.net_pnl < 0 and (following.entry_date - previous.exit_date).days <= REVENGE_WINDOW_DAYS:
            revenge += 1
    if revenge:
        flags.append(
            Flag(
                code="revenge_entries",
                severity="watch",
                message=(
                    f"{revenge} trade(s) opened the same day a loss was closed. "
                    "Worth checking whether those were planned or reactive."
                ),
            )
        )

    # Size increasing after a win — the shape of a streak becoming a hole.
    escalations = sum(
        1
        for previous, following in zip(trades, trades[1:])
        if previous.net_pnl > 0 and following.quantity > previous.quantity * 1.5
    )
    if escalations >= 2:
        flags.append(
            Flag(
                code="size_creep",
                severity="watch",
                message=(
                    f"Position size jumped sharply after a win {escalations} times. "
                    "Sizing up on confidence rather than on plan is how good runs end."
                ),
            )
        )

    no_plan = [t for t in trades if t.stop_price is None]
    if len(no_plan) > len(trades) / 2:
        flags.append(
            Flag(
                code="no_stop_defined",
                severity="serious",
                message=(
                    f"{len(no_plan)} of {len(trades)} trades had no stop. Without one "
                    "there is no defined risk, and no R to measure skill in."
                ),
            )
        )

    gross = sum(t.gross_pnl for t in trades if t.gross_pnl > 0)
    charges = sum(t.charges for t in trades)
    if gross > 0 and charges / gross > 0.3:
        flags.append(
            Flag(
                code="cost_drag",
                severity="serious",
                message=(
                    f"Charges took {charges / gross * 100:.0f}% of gross winnings. "
                    "Either trade size is too small or the trade frequency is too high."
                ),
            )
        )

    if not flags:
        flags.append(
            Flag(
                code="clean",
                severity="info",
                message="No destructive patterns detected in this sample.",
            )
        )
    return flags


def build(fills: Optional[Sequence[Fill]] = None, open_positions: int = 0) -> Scorecard:
    trades = closed_trades(fills)

    if not trades:
        return Scorecard(
            trades=0,
            open_positions=open_positions,
            wins=0,
            losses=0,
            win_rate_pct=0.0,
            net_pnl=0.0,
            gross_pnl=0.0,
            total_charges=0.0,
            charges_pct_of_gross=None,
            avg_win=0.0,
            avg_loss=0.0,
            profit_factor=None,
            expectancy_r=None,
            r_trades=0,
            max_drawdown=0.0,
            best_trade=None,
            worst_trade=None,
            avg_holding_days=None,
            avg_holding_days_winners=None,
            avg_holding_days_losers=None,
            plan_adherence_pct=None,
            planned_trades=0,
            flags=[],
            by_symbol=[],
            by_outcome=[],
            note="No closed trades yet. Close a position and the scorecard fills in.",
            sufficient=False,
        )

    wins = [t for t in trades if t.net_pnl > 0]
    losses = [t for t in trades if t.net_pnl < 0]
    net = sum(t.net_pnl for t in trades)
    gross = sum(t.gross_pnl for t in trades)
    charges = sum(t.charges for t in trades)

    gross_wins = sum(t.net_pnl for t in wins)
    gross_losses = abs(sum(t.net_pnl for t in losses))

    # Equity curve over closed trades, so a run of small wins followed by one
    # large loss reads as the drawdown it is.
    peak = running = 0.0
    max_drawdown = 0.0
    for trade in trades:
        running += trade.net_pnl
        peak = max(peak, running)
        max_drawdown = min(max_drawdown, running - peak)

    rs = [t.r_multiple for t in trades if t.r_multiple is not None]
    planned = [t for t in trades if t.stop_price is not None or t.target_price is not None]
    followed = [t for t in planned if t.outcome in {"target hit", "stopped out"}]

    sufficient = len(trades) >= MIN_TRADES_FOR_STATS
    note = (
        f"{len(trades)} closed trade(s). Ratios below are indicative until you have "
        f"at least {MIN_TRADES_FOR_STATS}."
        if not sufficient
        else f"{len(trades)} closed trades measured, net of all charges."
    )

    return Scorecard(
        trades=len(trades),
        open_positions=open_positions,
        wins=len(wins),
        losses=len(losses),
        win_rate_pct=round(len(wins) / len(trades) * 100, 1),
        net_pnl=round(net, 2),
        gross_pnl=round(gross, 2),
        total_charges=round(charges, 2),
        charges_pct_of_gross=(
            round(charges / gross * 100, 1) if gross > 0 else None
        ),
        avg_win=_mean([t.net_pnl for t in wins]) or 0.0,
        avg_loss=_mean([t.net_pnl for t in losses]) or 0.0,
        profit_factor=(
            round(gross_wins / gross_losses, 2) if gross_losses > 0 else None
        ),
        expectancy_r=_mean(rs),
        r_trades=len(rs),
        max_drawdown=round(max_drawdown, 2),
        best_trade=max(t.net_pnl for t in trades),
        worst_trade=min(t.net_pnl for t in trades),
        avg_holding_days=_mean([t.holding_days for t in trades]),
        avg_holding_days_winners=_mean([t.holding_days for t in wins]),
        avg_holding_days_losers=_mean([t.holding_days for t in losses]),
        plan_adherence_pct=(
            round(len(followed) / len(planned) * 100, 1) if planned else None
        ),
        planned_trades=len(planned),
        flags=_flags(trades),
        by_symbol=_breakdowns(trades, "symbol"),
        by_outcome=_breakdowns(trades, "outcome"),
        note=note,
        sufficient=sufficient,
    )
