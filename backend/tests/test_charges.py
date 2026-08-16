"""Golden tests for the charge model — every expected number is hand-computed.

These are deliberately spelled out rather than generated. The whole simulator
inherits its accuracy from this module, so an assertion here has to be
independently checkable against a real contract note, not against the code
that produced it.
"""

from datetime import date

import pytest

from app.sim.charges import ChargeBook, ChargeConfigError, charges_for_leg, round_trip

TRADE_DATE = date(2026, 8, 14)


# -- Delivery (CNC) ---------------------------------------------------------


def test_cnc_buy_leg_itemised():
    # 100 shares @ 2,850 = 285,000 turnover.
    leg = charges_for_leg(
        side="buy", product="CNC", quantity=100, price=2850.0, trade_date=TRADE_DATE
    )

    assert leg.brokerage == 0.0  # zero-brokerage delivery
    assert leg.stt == 285.0  # 0.1% of 285,000, to the nearest rupee
    assert leg.exchange_txn == 8.75  # 0.00307% of 285,000 = 8.7495
    assert leg.sebi_turnover == 0.29  # Rs 10/crore = 0.285, half-up
    assert leg.stamp_duty == 43.0  # 0.015% = 42.75, to the nearest rupee
    assert leg.gst == 1.63  # 18% of (8.75 + 0.29)
    assert leg.dp_charge == 0.0  # DP is a sell-side charge
    assert leg.total == 338.67
    assert leg.approximated is False


def test_cnc_sell_leg_includes_flat_dp_charge():
    # 100 shares @ 2,900 = 290,000 turnover.
    leg = charges_for_leg(
        side="sell", product="CNC", quantity=100, price=2900.0, trade_date=TRADE_DATE
    )

    assert leg.stt == 290.0
    assert leg.exchange_txn == 8.90
    assert leg.sebi_turnover == 0.29
    assert leg.stamp_duty == 0.0  # stamp duty is buy-side only
    assert leg.gst == 1.65
    assert leg.dp_charge == 15.34
    assert leg.total == 316.18


def test_cnc_round_trip_net_pnl():
    trip = round_trip(
        product="CNC",
        quantity=100,
        buy_price=2850.0,
        sell_price=2900.0,
        buy_date=TRADE_DATE,
        sell_date=TRADE_DATE,
    )

    assert trip.total_charges == 654.85  # 338.67 + 316.18
    assert trip.gross_pnl == 5000.0
    assert trip.net_pnl == 4345.15
    # Charges ate 13% of a healthy Rs 5,000 gain.
    assert trip.charges_pct_of_gross_pnl == pytest.approx(13.10, abs=0.01)


# -- Intraday (MIS) ---------------------------------------------------------


def test_mis_brokerage_is_capped_at_flat_fee():
    # 0.03% of 500,000 = 150, so the Rs 20 flat cap applies.
    leg = charges_for_leg(
        side="buy", product="MIS", quantity=500, price=1000.0, trade_date=TRADE_DATE
    )

    assert leg.brokerage == 20.0
    assert leg.stt == 0.0  # intraday STT is sell-side only
    assert leg.exchange_txn == 15.35
    assert leg.sebi_turnover == 0.50
    assert leg.stamp_duty == 15.0  # 0.003% of 500,000
    assert leg.gst == 6.45  # 18% of (20 + 15.35 + 0.50)
    assert leg.total == 57.30


def test_mis_brokerage_is_percentage_on_small_orders():
    # 0.03% of 10,000 = Rs 3, which is below the Rs 20 cap.
    leg = charges_for_leg(
        side="buy", product="MIS", quantity=100, price=100.0, trade_date=TRADE_DATE
    )
    assert leg.brokerage == 3.0


def test_mis_sell_leg_has_stt_but_no_dp_charge():
    leg = charges_for_leg(
        side="sell", product="MIS", quantity=500, price=1002.0, trade_date=TRADE_DATE
    )

    assert leg.stt == 125.0  # 0.025% of 501,000 = 125.25 -> nearest rupee
    assert leg.dp_charge == 0.0  # nothing leaves the demat account intraday
    assert leg.total == 167.34


def test_intraday_scalp_gives_up_a_fifth_of_a_small_move():
    # A 0.2% move on Rs 5 lakh: the kind of trade that looks free and isn't.
    trip = round_trip(
        product="MIS",
        quantity=500,
        buy_price=1000.0,
        sell_price=1002.0,
        buy_date=TRADE_DATE,
        sell_date=TRADE_DATE,
    )

    assert trip.gross_pnl == 1000.0
    assert trip.total_charges == 224.64
    assert trip.net_pnl == 775.36


# -- The lessons the module exists to teach ---------------------------------


def test_flat_dp_charge_dominates_a_small_delivery_trade():
    # Rs 3,000 of stock, sold for a 2% gain. The Rs 15.34 DP charge alone is
    # half a percent of the position.
    trip = round_trip(
        product="CNC",
        quantity=10,
        buy_price=300.0,
        sell_price=306.0,
        buy_date=TRADE_DATE,
        sell_date=TRADE_DATE,
    )

    assert trip.gross_pnl == 60.0
    assert trip.total_charges == 21.56
    assert trip.net_pnl == 38.44
    # Over a third of the gain gone, on a trade that "made 2%".
    assert trip.charges_pct_of_gross_pnl > 35.0


def test_breakeven_requires_a_real_move_on_small_delivery_trades():
    trip = round_trip(
        product="CNC",
        quantity=10,
        buy_price=300.0,
        sell_price=306.0,
        buy_date=TRADE_DATE,
        sell_date=TRADE_DATE,
    )

    # You must sell 0.72% higher just to get your money back.
    assert trip.breakeven_price == 302.16
    assert trip.breakeven_move_pct == pytest.approx(0.72, abs=0.01)


def test_breakeven_price_actually_breaks_even():
    # Selling at the breakeven price must not lose money — the rounding goes
    # up for exactly this reason.
    trip = round_trip(
        product="CNC",
        quantity=10,
        buy_price=300.0,
        sell_price=302.16,
        buy_date=TRADE_DATE,
        sell_date=TRADE_DATE,
    )
    assert trip.net_pnl >= 0
    assert trip.net_pnl < 1.0  # and only just


def test_flat_charges_scale_away_but_proportional_ones_never_do():
    # Same 2% gain, 100x the size. Size dilutes the flat DP charge to nothing,
    # which is the intuitive half of the lesson. The counter-intuitive half:
    # delivery STT is 0.1% on *both* legs, so a delivery round trip has a hard
    # floor of ~0.11% of turnover no matter how big you go.
    small = round_trip(
        product="CNC", quantity=10, buy_price=300.0, sell_price=306.0, buy_date=TRADE_DATE
    )
    large = round_trip(
        product="CNC", quantity=1000, buy_price=300.0, sell_price=306.0, buy_date=TRADE_DATE
    )

    # DP charge: 71% of the small trade's costs, under 3% of the large one's.
    assert small.sell.dp_charge / small.total_charges > 0.70
    assert large.sell.dp_charge / large.total_charges < 0.03

    # Cost as a share of turnover falls, but only down to the STT floor.
    assert small.charges_pct_of_turnover == pytest.approx(0.356, abs=0.005)
    assert large.charges_pct_of_turnover == pytest.approx(0.114, abs=0.005)

    # So even at size, a 2% gain still gives up 11% of itself.
    assert large.charges_pct_of_gross_pnl == pytest.approx(11.48, abs=0.05)


# -- Rules and edges --------------------------------------------------------


def test_gst_never_applies_to_stt_or_stamp_duty():
    leg = charges_for_leg(
        side="buy", product="CNC", quantity=100, price=2850.0, trade_date=TRADE_DATE
    )
    # If STT (285) or stamp duty (43) were in the GST base, GST would be
    # ~60, not 1.63.
    assert leg.gst == round(0.18 * (leg.brokerage + leg.exchange_txn + leg.sebi_turnover), 2)


def test_bse_transaction_charge_is_higher_than_nse():
    nse = charges_for_leg(
        side="buy", product="CNC", quantity=100, price=1000.0, exchange="NSE", trade_date=TRADE_DATE
    )
    bse = charges_for_leg(
        side="buy", product="CNC", quantity=100, price=1000.0, exchange="BSE", trade_date=TRADE_DATE
    )
    assert bse.exchange_txn > nse.exchange_txn


def test_dp_charge_can_be_suppressed_for_a_same_day_repeat_sell():
    # DP is per scrip per day, so a second sell of the same scrip is free.
    first = charges_for_leg(
        side="sell", product="CNC", quantity=10, price=300.0, trade_date=TRADE_DATE
    )
    second = charges_for_leg(
        side="sell",
        product="CNC",
        quantity=10,
        price=300.0,
        trade_date=TRADE_DATE,
        apply_dp=False,
    )
    assert first.dp_charge == 15.34
    assert second.dp_charge == 0.0
    assert first.total - second.total == pytest.approx(15.34, abs=0.01)


def test_trade_before_earliest_schedule_is_flagged_approximated():
    leg = charges_for_leg(
        side="buy", product="CNC", quantity=100, price=1000.0, trade_date=date(2019, 5, 1)
    )
    # Still computes — but the caller is told the rates are indicative.
    assert leg.approximated is True
    assert leg.total > 0


def test_schedule_in_force_is_selected_by_trade_date():
    book = ChargeBook(
        [
            {
                "effective_from": "2020-01-01",
                "segment": "equity",
                "products": {
                    "CNC": {
                        "brokerage": {"type": "zero"},
                        "stt": {"buy": 0.002, "round": "rupee"},
                    }
                },
            },
            {
                "effective_from": "2025-04-01",
                "segment": "equity",
                "products": {
                    "CNC": {
                        "brokerage": {"type": "zero"},
                        "stt": {"buy": 0.001, "round": "rupee"},
                    }
                },
            },
        ]
    )

    old = book.charges_for_leg(
        side="buy", product="CNC", quantity=100, price=1000.0, trade_date=date(2021, 6, 1)
    )
    new = book.charges_for_leg(
        side="buy", product="CNC", quantity=100, price=1000.0, trade_date=date(2026, 6, 1)
    )

    assert old.stt == 200.0
    assert new.stt == 100.0
    assert old.schedule_effective_from == date(2020, 1, 1)
    assert new.schedule_effective_from == date(2025, 4, 1)
    assert old.approximated is False


def test_unknown_exchange_raises_rather_than_charging_zero():
    with pytest.raises(ChargeConfigError):
        charges_for_leg(
            side="buy",
            product="CNC",
            quantity=10,
            price=100.0,
            exchange="MCX",  # type: ignore[arg-type]
            trade_date=TRADE_DATE,
        )


def test_non_positive_quantity_or_price_is_rejected():
    with pytest.raises(ValueError):
        charges_for_leg(side="buy", product="CNC", quantity=0, price=100.0)
    with pytest.raises(ValueError):
        charges_for_leg(side="buy", product="CNC", quantity=10, price=0)


def test_shipped_config_loads_and_covers_both_products():
    book = ChargeBook.from_file()
    schedule, approximated = book.schedule_for(TRADE_DATE)
    assert approximated is False
    assert set(schedule["products"]) == {"CNC", "MIS"}


# -- API --------------------------------------------------------------------


def _client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def test_estimate_endpoint_returns_itemised_costs():
    response = _client().post(
        "/api/charges/estimate",
        json={
            "quantity": 100,
            "buy_price": 2850.0,
            "sell_price": 2900.0,
            "product": "CNC",
            "buy_date": "2026-08-14",
            "sell_date": "2026-08-14",
        },
    )
    assert response.status_code == 200
    body = response.json()

    assert body["total_charges"] == 654.85
    assert body["net_pnl"] == 4345.15
    assert body["buy"]["stt"] == 285.0
    assert body["sell"]["dp_charge"] == 15.34


def test_estimate_without_sell_price_costs_the_trade_at_breakeven():
    response = _client().post(
        "/api/charges/estimate",
        json={"quantity": 10, "buy_price": 300.0, "buy_date": "2026-08-14"},
    )
    assert response.status_code == 200
    body = response.json()

    assert body["breakeven_price"] == 302.16
    # Costed at breakeven, so the trade nets ~zero by construction.
    assert 0 <= body["net_pnl"] < 1.0


def test_schedule_endpoint_exposes_the_rate_card():
    response = _client().get("/api/charges/schedule", params={"on": "2026-08-14"})
    assert response.status_code == 200
    body = response.json()

    assert body["effective_from"] == "2025-04-01"
    assert body["approximated"] is False
    assert body["products"]["CNC"]["stt"]["buy"] == 0.001


def test_estimate_rejects_non_positive_quantity():
    response = _client().post(
        "/api/charges/estimate", json={"quantity": 0, "buy_price": 100.0}
    )
    assert response.status_code == 422
