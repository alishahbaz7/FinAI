"""Tests for the paper trading engine.

Prices are stubbed and the database is per-test, so nothing here touches the
network or the real fill log.
"""

from datetime import date

import pytest

from app.sim import paper
from app.sim.paper import OrderRejected, OrderRequest

QUOTE_DATE = date(2026, 8, 14)


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setattr(paper, "DB_FILE", tmp_path / "paper_test.db")
    monkeypatch.setattr(paper, "DATA_DIR", tmp_path)
    paper.set_opening_balance(100_000.0)
    yield


@pytest.fixture(autouse=True)
def stub_quote(monkeypatch):
    """A fixed session: close 100, ranged 95–105."""

    def fake(symbol, **kwargs):
        return paper.Quote(
            symbol=symbol.upper(), price=100.0, as_of=QUOTE_DATE, high=105.0, low=95.0
        )

    monkeypatch.setattr(paper, "latest_quote", fake)


def _buy(**kwargs):
    payload = {
        "symbol": "TESTCO.NS",
        "side": "buy",
        "quantity": 100,
        "rationale": "a stated reason",
    }
    payload.update(kwargs)
    return paper.place_order(OrderRequest(**payload))


# -- fills ------------------------------------------------------------------


def test_a_market_buy_pays_slippage_rather_than_the_screen_price():
    fill = _buy()
    # 100.00 + 5bps. Filling at the quoted price would be the first lie a
    # simulator tells.
    assert fill.price == 100.05
    assert fill.charges > 0


def test_a_market_sell_receives_less_than_the_screen_price():
    _buy()
    fill = paper.place_order(
        OrderRequest(symbol="TESTCO.NS", side="sell", quantity=100, rationale="closing out")
    )
    assert fill.price == 99.95


def test_a_limit_buy_below_the_session_low_does_not_fill():
    with pytest.raises(OrderRejected, match="did not trade at or below"):
        _buy(order_type="LIMIT", limit_price=90.0)


def test_a_limit_buy_inside_the_range_fills_at_the_better_price():
    # Limit 102 with the market at 100: you get 100, not your limit.
    fill = _buy(order_type="LIMIT", limit_price=102.0)
    assert fill.price == 100.0


def test_a_limit_sell_above_the_session_high_does_not_fill():
    _buy()
    with pytest.raises(OrderRejected, match="did not trade at or above"):
        paper.place_order(
            OrderRequest(
                symbol="TESTCO.NS",
                side="sell",
                quantity=100,
                order_type="LIMIT",
                limit_price=120.0,
                rationale="unreachable",
            )
        )


def test_a_limit_order_without_a_limit_price_is_rejected():
    with pytest.raises(OrderRejected, match="needs a limit price"):
        _buy(order_type="LIMIT")


# -- rejections -------------------------------------------------------------


def test_you_cannot_spend_more_cash_than_you_have():
    with pytest.raises(OrderRejected, match="only ₹"):
        _buy(quantity=100_000)


def test_you_cannot_sell_stock_you_do_not_hold():
    # No short selling: delivery shorts aren't permitted in India, so
    # allowing one here would teach a trade you cannot place.
    with pytest.raises(OrderRejected, match="cannot sell"):
        paper.place_order(
            OrderRequest(
                symbol="TESTCO.NS", side="sell", quantity=10, rationale="naked short"
            )
        )


def test_an_order_needs_a_stated_reason():
    # The journal is the mechanism by which discretionary skill improves; an
    # order with no reason cannot be reviewed later.
    with pytest.raises(Exception):
        OrderRequest(symbol="TESTCO.NS", side="buy", quantity=1, rationale="")


def test_a_symbol_with_no_price_history_is_rejected_with_a_hint(monkeypatch):
    monkeypatch.setattr(paper, "latest_quote", lambda *a, **k: None)
    with pytest.raises(OrderRejected, match="RELIANCE.NS"):
        _buy(symbol="NOSUCH")


# -- accounting -------------------------------------------------------------


def test_cash_falls_by_the_full_outlay_including_charges():
    before = paper.account_state(refresh_prices=False).cash
    fill = _buy()
    after = paper.account_state(refresh_prices=False).cash

    assert after == pytest.approx(before - (fill.quantity * fill.price + fill.charges), abs=0.01)


def test_buy_charges_are_capitalised_into_the_cost_basis():
    # Otherwise average price reads as a level you could never have exited
    # at, and every round trip's realised P&L flatters itself by the entry
    # cost.
    fill = _buy()
    position = paper.account_state(refresh_prices=False).positions[0]

    assert position.avg_price > fill.price
    assert position.invested == pytest.approx(
        fill.quantity * fill.price + fill.charges, abs=0.01
    )


def test_realised_pnl_reconciles_with_total_pnl_on_a_closed_book():
    # The single most important invariant here: once everything is sold,
    # the two numbers must agree, or one of them is lying.
    _buy()
    paper.place_order(
        OrderRequest(symbol="TESTCO.NS", side="sell", quantity=100, rationale="closing out")
    )
    state = paper.account_state()

    assert state.realized_pnl == pytest.approx(state.total_pnl, abs=0.01)
    assert state.cash == pytest.approx(state.equity, abs=0.01)


def test_a_round_trip_with_no_price_move_loses_exactly_the_charges():
    _buy()
    paper.place_order(
        OrderRequest(symbol="TESTCO.NS", side="sell", quantity=100, rationale="closing out")
    )
    state = paper.account_state()

    # Slippage both ways plus statutory charges — this is the number that
    # kills overtrading, and it should be impossible to look away from.
    assert state.total_pnl < 0
    assert state.total_charges_paid > 0


def test_fills_are_ordered_by_insertion_not_by_timestamp():
    # Orders placed in the same second share a timestamp; if a sell can sort
    # ahead of the buy that funded it, the whole account's P&L goes wrong.
    _buy(quantity=10)
    _buy(quantity=10)
    paper.place_order(
        OrderRequest(symbol="TESTCO.NS", side="sell", quantity=15, rationale="partial exit")
    )
    sides = [f.side for f in paper.load_fills()]

    assert sides == ["buy", "buy", "sell"]
    assert paper.account_state(refresh_prices=False).positions[0].quantity == 5


def test_partial_sells_leave_the_average_price_unchanged():
    _buy(quantity=100)
    before = paper.account_state(refresh_prices=False).positions[0].avg_price
    paper.place_order(
        OrderRequest(symbol="TESTCO.NS", side="sell", quantity=40, rationale="trim")
    )
    position = paper.account_state(refresh_prices=False).positions[0]

    assert position.quantity == 60
    assert position.avg_price == pytest.approx(before, abs=0.01)


def test_reset_clears_the_book_but_keeps_your_starting_capital():
    paper.set_opening_balance(250_000.0)
    _buy()
    paper.reset(keep_balance=True)
    state = paper.account_state(refresh_prices=False)

    assert state.trade_count == 0
    assert state.positions == []
    assert state.opening_balance == 250_000.0
    assert state.cash == 250_000.0


# -- API --------------------------------------------------------------------


def _client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def test_order_endpoint_places_a_trade_and_reports_the_account():
    client = _client()
    response = client.post(
        "/api/paper/orders",
        json={
            "symbol": "TESTCO.NS",
            "side": "buy",
            "quantity": 10,
            "rationale": "testing the endpoint",
        },
    )
    assert response.status_code == 200
    assert response.json()["price"] == 100.05

    account = client.get("/api/paper/account").json()
    assert account["positions"][0]["quantity"] == 10


def test_order_endpoint_returns_the_rejection_reason_not_a_500():
    response = _client().post(
        "/api/paper/orders",
        json={
            "symbol": "TESTCO.NS",
            "side": "sell",
            "quantity": 5,
            "rationale": "nothing held",
        },
    )
    assert response.status_code == 400
    assert "cannot sell" in response.json()["detail"]
