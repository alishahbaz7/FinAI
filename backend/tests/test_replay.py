"""Tests for historical replay.

The hidden right edge is the security property that makes replay worth
anything, so most of these exist to prove it cannot be seen around.
"""

from datetime import date, datetime, timedelta

import pytest

from app.sim import replay
from app.sim.replay import ReplayError, _RBar

START = date(2020, 1, 1)

#: Captured before the autouse fixture replaces it, so the two tests that
#: exercise the real bar-loading errors can reach past the stub.
_REAL_BARS = replay._bars


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(replay, "DB_FILE", tmp_path / "replay_test.db")
    monkeypatch.setattr(replay, "DATA_DIR", tmp_path)

    # A deterministic ramp: close on bar i is 100 + i, so a fill price tells
    # you exactly which bar it came from.
    bars = [
        _RBar(
            ts=datetime(START.year, START.month, START.day) + timedelta(days=i),
            open=100.0 + i,
            high=101.0 + i,
            low=99.0 + i,
            close=100.0 + i,
            volume=10_000,
        )
        for i in range(400)
    ]
    monkeypatch.setattr(
        replay, "_bars", lambda symbol, interval="1d", lookback_days=3650: bars
    )
    yield bars


def _session():
    return replay.start("TESTCO.NS", capital=200_000.0)


# -- the hidden right edge --------------------------------------------------


def test_only_bars_up_to_the_cursor_are_served():
    sid = _session()
    visible = replay.visible_bars(sid)
    assert len(visible) == replay.WARMUP_BARS + 1


def test_stepping_reveals_exactly_one_more_bar():
    sid = _session()
    before = len(replay.visible_bars(sid))
    replay.step(sid, 1)
    assert len(replay.visible_bars(sid)) == before + 1


def test_the_future_is_never_reachable_through_the_bars_endpoint():
    # The whole exercise is worthless if a future bar reaches the client at
    # all, hidden or not.
    sid = _session()
    state = replay.state(sid)
    visible = replay.visible_bars(sid)
    assert visible[-1].date == state.current_date
    assert all(b.date <= state.current_date for b in visible)


def test_replay_cannot_be_rewound():
    sid = _session()
    with pytest.raises(ReplayError, match="only moves forward"):
        replay.step(sid, 0)


def test_the_cursor_stops_at_the_end_of_history():
    sid = _session()
    replay.step(sid, 50)
    replay.step(sid, 50)
    for _ in range(20):
        state = replay.step(sid, 50)
    assert state.finished is True
    assert state.cursor == state.total_bars - 1


# -- fills ------------------------------------------------------------------


def test_orders_fill_on_the_next_bar_not_the_one_you_looked_at():
    # Bar 200 closes at 300; bar 201 opens at 301. Filling at 300 would be
    # trading on a close you have already seen.
    sid = _session()
    trade = replay.place(sid, "buy", 10, "testing the fill rule")
    assert trade.price == 301.0
    assert trade.decided_on < trade.filled_on


def test_selling_more_than_held_is_rejected():
    sid = _session()
    replay.place(sid, "buy", 10, "opening")
    with pytest.raises(ReplayError, match="cannot sell"):
        replay.place(sid, "sell", 25, "overselling")


def test_running_out_of_cash_is_rejected():
    sid = _session()
    with pytest.raises(ReplayError, match="only ₹"):
        replay.place(sid, "buy", 100_000, "too big")


def test_an_order_needs_a_reason():
    sid = _session()
    with pytest.raises(ReplayError, match="why"):
        replay.place(sid, "buy", 1, "")


# -- accounting -------------------------------------------------------------


def test_a_profitable_replay_trade_reports_gains_net_of_charges():
    sid = _session()
    replay.place(sid, "buy", 10, "entering the ramp")
    replay.step(sid, 20)
    replay.place(sid, "sell", 10, "taking the gain")
    state = replay.state(sid)

    assert state.quantity == 0
    assert state.charges_paid > 0
    # Ramp rises 1/bar over 20 bars on 10 shares = ~200 gross, less charges.
    assert 150 < state.realized_pnl < 200


def test_equity_reconciles_with_cash_once_flat():
    sid = _session()
    replay.place(sid, "buy", 10, "entering")
    replay.step(sid, 5)
    replay.place(sid, "sell", 10, "exiting")
    state = replay.state(sid)
    assert state.equity == pytest.approx(state.cash, abs=0.01)


def test_state_survives_being_reloaded():
    sid = _session()
    replay.place(sid, "buy", 5, "persisted")
    replay.step(sid, 3)
    reloaded = replay.state(sid)
    assert reloaded.quantity == 5
    assert len(reloaded.trades) == 1


def test_starting_a_session_deactivates_the_previous_one():
    first = _session()
    second = _session()
    assert replay.active_session_id() == second
    assert first != second


def test_a_company_name_is_not_mistaken_for_a_short_history(monkeypatch):
    # Typing "TATA MOTORS LIMITED" into a ticker box yields zero bars, and
    # reporting that as "has only 0 sessions of history" sends people hunting
    # for a data problem they do not have.
    from app import market_data

    monkeypatch.setattr(market_data, "get_bars", lambda *a, **k: [])

    with pytest.raises(ReplayError, match="may not be a ticker"):
        _REAL_BARS("TATA MOTORS LIMITED")


def test_a_genuinely_short_history_says_so(monkeypatch):
    from datetime import date as _date, timedelta as _td

    from app import market_data
    from app.market_data import Bar as _Bar

    short = [
        _Bar(date=_date(2026, 1, 1) + _td(days=i), open=10, high=11, low=9, close=10, volume=1)
        for i in range(30)
    ]
    monkeypatch.setattr(market_data, "get_bars", lambda *a, **k: short)

    with pytest.raises(ReplayError, match="only 30 sessions"):
        _REAL_BARS("NEWLISTING.NS")
