"""Tests for the trade journal and scorecard."""

from datetime import date, datetime

import pytest

from app import scorecard
from app.scorecard import build, closed_trades
from app.sim.paper import Fill


def _fill(
    side,
    quantity,
    price,
    day,
    *,
    charges=20.0,
    symbol="TESTCO.NS",
    rationale="a reason",
    target=None,
    stop=None,
):
    return Fill(
        id=f"{side}-{day}-{quantity}-{price}",
        order_id="o",
        symbol=symbol,
        exchange="NSE",
        side=side,
        product="CNC",
        quantity=quantity,
        price=price,
        charges=charges,
        filled_on=date(2026, 8, day),
        placed_at=datetime(2026, 8, day, 10, 0, 0),
        rationale=rationale,
        target_price=target,
        stop_price=stop,
    )


# -- FIFO matching ----------------------------------------------------------


def test_a_buy_and_a_sell_make_one_closed_trade():
    trades = closed_trades([_fill("buy", 10, 100.0, 1), _fill("sell", 10, 110.0, 5)])

    assert len(trades) == 1
    trade = trades[0]
    assert trade.quantity == 10
    assert trade.holding_days == 4
    # Entry price carries the entry charges: 100 + 20/10.
    assert trade.entry_price == 102.0
    assert trade.gross_pnl == pytest.approx((110 - 102) * 10)
    assert trade.net_pnl == pytest.approx(80 - 20)


def test_lots_are_matched_first_in_first_out_not_averaged():
    # Averaging would fuse two decisions into one and destroy the link
    # between a thesis and its outcome.
    trades = closed_trades(
        [
            _fill("buy", 10, 100.0, 1, charges=0.0, rationale="first thesis"),
            _fill("buy", 10, 200.0, 2, charges=0.0, rationale="second thesis"),
            _fill("sell", 10, 250.0, 3, charges=0.0),
        ]
    )

    assert len(trades) == 1
    assert trades[0].entry_price == 100.0
    assert trades[0].rationale == "first thesis"


def test_one_sell_can_close_several_lots():
    trades = closed_trades(
        [
            _fill("buy", 10, 100.0, 1, charges=0.0),
            _fill("buy", 10, 120.0, 2, charges=0.0),
            _fill("sell", 20, 130.0, 3, charges=0.0),
        ]
    )

    assert [t.entry_price for t in trades] == [100.0, 120.0]
    assert sum(t.net_pnl for t in trades) == pytest.approx(300 + 100)


def test_a_partial_sell_leaves_the_rest_open():
    trades = closed_trades(
        [_fill("buy", 10, 100.0, 1, charges=0.0), _fill("sell", 4, 110.0, 3, charges=0.0)]
    )

    assert len(trades) == 1
    assert trades[0].quantity == 4


def test_an_unsold_position_produces_no_closed_trade():
    assert closed_trades([_fill("buy", 10, 100.0, 1)]) == []


# -- R multiples and outcomes ----------------------------------------------


def test_r_multiple_measures_result_against_the_stop_you_set():
    # Entry 100 (no charges), stop 90 -> risk 10/share. Exit 120 -> +2R.
    trades = closed_trades(
        [
            _fill("buy", 10, 100.0, 1, charges=0.0, stop=90.0),
            _fill("sell", 10, 120.0, 4, charges=0.0),
        ]
    )
    assert trades[0].r_multiple == pytest.approx(2.0)


def test_a_trade_without_a_stop_has_no_r_multiple():
    # Better to report nothing than to assume the risk was zero.
    trades = closed_trades(
        [_fill("buy", 10, 100.0, 1, charges=0.0), _fill("sell", 10, 120.0, 4, charges=0.0)]
    )
    assert trades[0].r_multiple is None


def test_outcomes_are_classified_against_the_stated_plan():
    def outcome(exit_price, **plan):
        return closed_trades(
            [
                _fill("buy", 10, 100.0, 1, charges=0.0, **plan),
                _fill("sell", 10, exit_price, 4, charges=0.0),
            ]
        )[0].outcome

    assert outcome(130.0, target=120.0, stop=90.0) == "target hit"
    assert outcome(85.0, target=120.0, stop=90.0) == "stopped out"
    assert outcome(110.0, target=120.0, stop=90.0) == "cut winner early"
    assert outcome(95.0, target=120.0, stop=90.0) == "cut loss early"
    assert outcome(110.0) == "no plan"


# -- aggregate metrics ------------------------------------------------------


def test_expectancy_is_the_mean_r_across_planned_trades():
    fills = [
        _fill("buy", 10, 100.0, 1, charges=0.0, stop=90.0),
        _fill("sell", 10, 120.0, 2, charges=0.0),  # +2R
        _fill("buy", 10, 100.0, 3, charges=0.0, stop=90.0),
        _fill("sell", 10, 90.0, 4, charges=0.0),  # -1R
    ]
    card = build(fills)

    assert card.r_trades == 2
    assert card.expectancy_r == pytest.approx(0.5)


def test_max_drawdown_tracks_the_closed_trade_equity_curve():
    fills = [
        _fill("buy", 10, 100.0, 1, charges=0.0),
        _fill("sell", 10, 110.0, 2, charges=0.0),  # +100
        _fill("buy", 10, 100.0, 3, charges=0.0),
        _fill("sell", 10, 70.0, 4, charges=0.0),  # -300
    ]
    card = build(fills)

    assert card.net_pnl == pytest.approx(-200)
    assert card.max_drawdown == pytest.approx(-300)


def test_profit_factor_and_win_rate():
    fills = [
        _fill("buy", 10, 100.0, 1, charges=0.0),
        _fill("sell", 10, 120.0, 2, charges=0.0),  # +200
        _fill("buy", 10, 100.0, 3, charges=0.0),
        _fill("sell", 10, 90.0, 4, charges=0.0),  # -100
    ]
    card = build(fills)

    assert card.win_rate_pct == 50.0
    assert card.profit_factor == pytest.approx(2.0)


def test_charges_share_of_gross_winnings_is_reported():
    fills = [
        _fill("buy", 10, 100.0, 1, charges=30.0),
        _fill("sell", 10, 110.0, 2, charges=30.0),
    ]
    card = build(fills)
    assert card.charges_pct_of_gross is not None
    assert card.total_charges == pytest.approx(30.0)  # exit-side charge on the trade


def test_an_empty_book_returns_a_usable_empty_card():
    card = build([])
    assert card.trades == 0
    assert card.sufficient is False
    assert "No closed trades yet" in card.note


# -- behavioural flags ------------------------------------------------------


def test_holding_losers_longer_than_winners_is_flagged():
    fills = [
        _fill("buy", 10, 100.0, 1, charges=0.0),
        _fill("sell", 10, 110.0, 2, charges=0.0),  # winner, 1 day
        _fill("buy", 10, 100.0, 3, charges=0.0),
        _fill("sell", 10, 90.0, 25, charges=0.0),  # loser, 22 days
    ]
    codes = {f.code for f in build(fills).flags}
    assert "losers_held_longer" in codes


def test_trading_without_stops_is_flagged():
    fills = [
        _fill("buy", 10, 100.0, 1, charges=0.0),
        _fill("sell", 10, 110.0, 2, charges=0.0),
        _fill("buy", 10, 100.0, 3, charges=0.0),
        _fill("sell", 10, 105.0, 4, charges=0.0),
    ]
    codes = {f.code for f in build(fills).flags}
    assert "no_stop_defined" in codes


def test_costs_eating_the_winnings_is_flagged():
    # Tiny trade sizes: the flat DP charge dominates, exactly the lesson.
    fills = [
        _fill("buy", 1, 100.0, 1, charges=16.0, stop=90.0),
        _fill("sell", 1, 130.0, 2, charges=16.0),
    ]
    codes = {f.code for f in build(fills).flags}
    assert "cost_drag" in codes


def test_a_clean_record_says_so_rather_than_inventing_a_problem():
    fills = [
        _fill("buy", 100, 100.0, 1, charges=10.0, stop=90.0, target=130.0),
        _fill("sell", 100, 130.0, 10, charges=10.0),
    ]
    codes = {f.code for f in build(fills).flags}
    assert codes == {"clean"}


def test_plan_adherence_counts_exits_that_followed_the_plan():
    fills = [
        _fill("buy", 10, 100.0, 1, charges=0.0, stop=90.0, target=120.0),
        _fill("sell", 10, 125.0, 2, charges=0.0),  # target hit -> adhered
        _fill("buy", 10, 100.0, 3, charges=0.0, stop=90.0, target=120.0),
        _fill("sell", 10, 105.0, 4, charges=0.0),  # cut early -> did not
    ]
    card = build(fills)

    assert card.planned_trades == 2
    assert card.plan_adherence_pct == 50.0


# -- breakdowns and API -----------------------------------------------------


def test_breakdowns_group_by_symbol_and_outcome():
    fills = [
        _fill("buy", 10, 100.0, 1, charges=0.0, symbol="AAA.NS"),
        _fill("sell", 10, 110.0, 2, charges=0.0, symbol="AAA.NS"),
        _fill("buy", 10, 100.0, 3, charges=0.0, symbol="BBB.NS"),
        _fill("sell", 10, 90.0, 4, charges=0.0, symbol="BBB.NS"),
    ]
    card = build(fills)

    assert {b.key for b in card.by_symbol} == {"AAA.NS", "BBB.NS"}
    assert {b.key for b in card.by_outcome} == {"no plan"}


def test_scorecard_endpoint_serves(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app
    from app.sim import paper

    monkeypatch.setattr(paper, "DB_FILE", tmp_path / "paper.db")
    monkeypatch.setattr(paper, "DATA_DIR", tmp_path)

    response = TestClient(app).get("/api/journal/scorecard")
    assert response.status_code == 200
    assert response.json()["trades"] == 0
