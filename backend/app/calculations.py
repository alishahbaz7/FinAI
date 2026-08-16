"""Portfolio math: average-cost holding aggregation and money-weighted (XIRR) returns.

Uses the average-cost method (not FIFO/LIFO tax lots) — correct for tracking
performance, not for tax-lot-precise capital gains reporting.
"""

from datetime import date
from typing import Optional

from app.models import HoldingSummary, PortfolioSummary, Transaction


def xirr(cashflows: list[tuple[date, float]], guess: float = 0.1) -> Optional[float]:
    """Money-weighted rate of return for irregular cashflows.

    Newton-Raphson with a bisection fallback. Returns None if it can't
    converge (e.g. all cashflows the same sign, or a degenerate series).
    """
    if len(cashflows) < 2:
        return None
    signs = {1 if amount > 0 else -1 for _, amount in cashflows}
    if len(signs) < 2:
        return None

    t0 = cashflows[0][0]
    years = [(d - t0).days / 365.0 for d, _ in cashflows]
    amounts = [amount for _, amount in cashflows]

    def npv(rate: float) -> float:
        return sum(a / (1 + rate) ** y for a, y in zip(amounts, years))

    def dnpv(rate: float) -> float:
        return sum(-y * a / (1 + rate) ** (y + 1) for a, y in zip(amounts, years) if y > 0)

    rate = guess
    for _ in range(100):
        f = npv(rate)
        df = dnpv(rate)
        if df == 0:
            break
        new_rate = rate - f / df
        if new_rate <= -0.999:
            new_rate = (rate - 0.999) / 2
        if abs(new_rate - rate) < 1e-7:
            return round(new_rate * 100, 4)
        rate = new_rate

    # Newton didn't converge cleanly — bisection fallback over a wide, sane range.
    low, high = -0.999, 10.0
    f_low, f_high = npv(low), npv(high)
    if f_low * f_high > 0:
        return None
    for _ in range(200):
        mid = (low + high) / 2
        f_mid = npv(mid)
        if abs(f_mid) < 1e-6:
            return round(mid * 100, 4)
        if f_low * f_mid < 0:
            high, f_high = mid, f_mid
        else:
            low, f_low = mid, f_mid
    return round(((low + high) / 2) * 100, 4)


def build_portfolio_summary(
    transactions: list[Transaction], prices: dict[str, float], today: Optional[date] = None
) -> PortfolioSummary:
    today = today or date.today()
    by_symbol: dict[str, list[Transaction]] = {}
    for txn in transactions:
        by_symbol.setdefault(txn.symbol.upper(), []).append(txn)

    holdings: list[HoldingSummary] = []
    portfolio_cashflows: list[tuple[date, float]] = []
    unpriced_symbols: list[str] = []

    total_invested = 0.0
    priced_invested = 0.0
    total_current_value = 0.0
    total_realized_pnl = 0.0
    total_unrealized_pnl = 0.0

    for symbol, txns in sorted(by_symbol.items()):
        txns_sorted = sorted(txns, key=lambda t: t.date)
        qty = 0.0
        cost_basis = 0.0
        realized_pnl = 0.0
        symbol_cashflows: list[tuple[date, float]] = []

        for txn in txns_sorted:
            amount = txn.quantity * txn.price
            if txn.type == "buy":
                qty += txn.quantity
                cost_basis += amount
                symbol_cashflows.append((txn.date, -amount))
            else:  # sell
                sell_qty = min(txn.quantity, qty)
                avg_cost = cost_basis / qty if qty > 0 else 0.0
                realized_pnl += (txn.price - avg_cost) * sell_qty
                cost_basis -= avg_cost * sell_qty
                qty -= sell_qty
                symbol_cashflows.append((txn.date, txn.quantity * txn.price))

        avg_buy_price = cost_basis / qty if qty > 0 else 0.0
        current_price = prices.get(symbol)
        current_value = qty * current_price if current_price is not None and qty > 0 else None
        unrealized_gain = (current_value - cost_basis) if current_value is not None else None
        unrealized_gain_pct = (
            round(unrealized_gain / cost_basis * 100, 2)
            if unrealized_gain is not None and cost_basis > 0
            else None
        )

        symbol_xirr_flows = list(symbol_cashflows)
        if current_value is not None and current_value > 0:
            symbol_xirr_flows.append((today, current_value))
        symbol_xirr = xirr(symbol_xirr_flows)

        if qty > 0 and current_price is None:
            unpriced_symbols.append(symbol)

        holdings.append(
            HoldingSummary(
                symbol=symbol,
                quantity=round(qty, 4),
                avg_buy_price=round(avg_buy_price, 4),
                invested_value=round(cost_basis, 2),
                realized_pnl=round(realized_pnl, 2),
                current_price=current_price,
                current_value=round(current_value, 2) if current_value is not None else None,
                unrealized_gain=round(unrealized_gain, 2) if unrealized_gain is not None else None,
                unrealized_gain_pct=unrealized_gain_pct,
                xirr_pct=symbol_xirr,
            )
        )

        portfolio_cashflows.extend(symbol_cashflows)
        total_invested += cost_basis
        total_realized_pnl += realized_pnl
        if current_value is not None:
            total_current_value += current_value
            total_unrealized_pnl += unrealized_gain or 0.0
            priced_invested += cost_basis

    if total_current_value > 0:
        portfolio_cashflows.append((today, total_current_value))
    portfolio_xirr = xirr(portfolio_cashflows)

    # Measured against only the priced portion of the portfolio — mixing in
    # unpriced holdings' cost basis (with no current value to offset it)
    # would understate the return, down to a spurious -100% if everything
    # held were unpriced.
    absolute_return_pct = (
        round((total_current_value - priced_invested) / priced_invested * 100, 2)
        if priced_invested > 0
        else None
    )

    return PortfolioSummary(
        as_of=today,
        total_invested=round(total_invested, 2),
        total_current_value=round(total_current_value, 2),
        total_realized_pnl=round(total_realized_pnl, 2),
        total_unrealized_pnl=round(total_unrealized_pnl, 2),
        absolute_return_pct=absolute_return_pct,
        xirr_pct=portfolio_xirr,
        holdings=holdings,
        unpriced_symbols=unpriced_symbols,
    )
