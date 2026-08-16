from datetime import date

from app.calculations import build_portfolio_summary, xirr
from app.models import Transaction


def test_xirr_matches_known_simple_rate():
    # Invest 100,000 today, receive exactly 110,000 back in 365 days -> ~10% XIRR.
    flows = [(date(2025, 1, 1), -100_000.0), (date(2026, 1, 1), 110_000.0)]
    result = xirr(flows)
    assert result is not None
    assert abs(result - 10.0) < 0.05


def test_xirr_returns_none_for_single_sign():
    flows = [(date(2025, 1, 1), -100.0), (date(2025, 6, 1), -50.0)]
    assert xirr(flows) is None


def test_average_cost_two_buys_one_sell():
    transactions = [
        Transaction(id="1", symbol="TCS", date=date(2025, 1, 1), type="buy", quantity=10, price=100.0),
        Transaction(id="2", symbol="TCS", date=date(2025, 2, 1), type="buy", quantity=10, price=200.0),
        Transaction(id="3", symbol="TCS", date=date(2025, 3, 1), type="sell", quantity=5, price=250.0),
    ]
    summary = build_portfolio_summary(transactions, prices={"TCS": 300.0}, today=date(2025, 4, 1))
    holding = summary.holdings[0]

    # avg cost across 20 shares @ (100+200)/2 = 150 before the sell.
    assert holding.avg_buy_price == 150.0
    # realized pnl on the 5 sold @ 250 vs 150 avg cost = 500.
    assert holding.realized_pnl == 500.0
    assert holding.quantity == 15
    # remaining cost basis: 15 shares * 150 = 2250.
    assert holding.invested_value == 2250.0
    assert holding.current_value == 15 * 300.0


def test_selling_more_than_held_is_capped_not_negative():
    transactions = [
        Transaction(id="1", symbol="XYZ", date=date(2025, 1, 1), type="buy", quantity=5, price=100.0),
        Transaction(id="2", symbol="XYZ", date=date(2025, 2, 1), type="sell", quantity=10, price=120.0),
    ]
    summary = build_portfolio_summary(transactions, prices={}, today=date(2025, 3, 1))
    holding = summary.holdings[0]
    assert holding.quantity == 0
    assert holding.invested_value == 0.0


def test_unpriced_symbol_is_flagged():
    transactions = [
        Transaction(id="1", symbol="ABC", date=date(2025, 1, 1), type="buy", quantity=5, price=100.0),
    ]
    summary = build_portfolio_summary(transactions, prices={}, today=date(2025, 3, 1))
    assert "ABC" in summary.unpriced_symbols
    assert summary.holdings[0].current_value is None


def test_unpriced_holding_does_not_drag_down_absolute_return():
    # A priced holding at breakeven, plus an unpriced holding, should not
    # report a return of -100% just because the unpriced side has no
    # current value to offset its cost basis.
    transactions = [
        Transaction(id="1", symbol="PRICED", date=date(2025, 1, 1), type="buy", quantity=10, price=100.0),
        Transaction(id="2", symbol="UNPRICED", date=date(2025, 1, 1), type="buy", quantity=10, price=100.0),
    ]
    summary = build_portfolio_summary(transactions, prices={"PRICED": 100.0}, today=date(2025, 2, 1))
    assert summary.absolute_return_pct == 0.0
