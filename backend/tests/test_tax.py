"""Tests for capital gains tax.

Hand-computed expectations throughout — a tax number that agrees only with
the code that produced it is worth nothing.
"""

from datetime import date

import pytest

from app.tax import (
    LTCG_ANNUAL_EXEMPTION,
    TaxLot,
    classify,
    days_to_long_term,
    financial_year,
    holding_view,
    long_term_from,
    summarise,
)


def _lot(gain, entry=date(2026, 1, 5), exit=date(2026, 3, 5), symbol="TESTCO.NS"):
    return TaxLot(
        symbol=symbol,
        entry_date=entry,
        exit_date=exit,
        gain=gain,
        term=classify(entry, exit),
    )


# -- the twelve-month boundary ---------------------------------------------


def test_long_term_needs_more_than_twelve_months_not_exactly_twelve():
    entry = date(2025, 4, 10)
    assert classify(entry, date(2026, 4, 10)) == "short_term"  # exactly 12m
    assert classify(entry, date(2026, 4, 11)) == "long_term"


def test_the_boundary_is_calendar_months_not_365_days():
    # 2028 is a leap year, so a day-count rule would land a day off.
    assert long_term_from(date(2027, 3, 1)) == date(2028, 3, 2)


def test_a_29_february_entry_falls_back_to_28_february():
    assert long_term_from(date(2028, 2, 29)) == date(2029, 3, 1)


def test_days_to_long_term_counts_down_and_floors_at_zero():
    entry = date(2026, 1, 1)
    assert days_to_long_term(entry, as_of=date(2026, 12, 1)) == 32
    assert days_to_long_term(entry, as_of=date(2027, 6, 1)) == 0


def test_financial_year_runs_april_to_march():
    assert financial_year(date(2026, 4, 1)) == "2026-27"
    assert financial_year(date(2026, 3, 31)) == "2025-26"


# -- rates ------------------------------------------------------------------


def test_short_term_gains_are_taxed_at_twenty_percent():
    card = summarise([_lot(50_000)])
    assert card.stcg_tax == pytest.approx(10_000.0)
    assert card.ltcg_tax == 0.0
    assert card.net_gain_after_tax == pytest.approx(40_000.0)


def test_long_term_gains_use_the_annual_exemption_first():
    long_lot = _lot(100_000, entry=date(2024, 1, 5), exit=date(2026, 3, 5))
    card = summarise([long_lot])
    # Entirely inside the ₹1.25L exemption.
    assert card.ltcg_tax == 0.0
    assert card.ltcg_exemption_used == pytest.approx(100_000.0)


def test_long_term_gains_above_the_exemption_are_taxed_at_12_5_percent():
    long_lot = _lot(225_000, entry=date(2024, 1, 5), exit=date(2026, 3, 5))
    card = summarise([long_lot])
    taxable = 225_000 - LTCG_ANNUAL_EXEMPTION
    assert card.taxable_long_term == pytest.approx(taxable)
    assert card.ltcg_tax == pytest.approx(taxable * 0.125)


# -- set-off rules ----------------------------------------------------------


def test_a_short_term_loss_can_offset_long_term_gains():
    lots = [
        _lot(-40_000),
        _lot(200_000, entry=date(2024, 1, 5), exit=date(2026, 3, 5)),
    ]
    card = summarise(lots)
    assert card.stcl_set_off_against_ltcg == pytest.approx(40_000.0)
    # 200k - 40k offset - 125k exemption = 35k taxable.
    assert card.taxable_long_term == pytest.approx(35_000.0)


def test_a_long_term_loss_cannot_offset_short_term_gains():
    # The asymmetry that netting everything together gets wrong: this must
    # NOT reduce the short-term bill.
    lots = [
        _lot(100_000),
        _lot(-60_000, entry=date(2024, 1, 5), exit=date(2026, 3, 5)),
    ]
    card = summarise(lots)

    assert card.taxable_short_term == pytest.approx(100_000.0)
    assert card.stcg_tax == pytest.approx(20_000.0)
    assert card.unusable_long_term_loss == pytest.approx(60_000.0)
    assert "carries forward" in card.note


def test_a_losing_year_owes_nothing():
    card = summarise([_lot(-25_000)])
    assert card.total_tax == 0.0
    assert "carried forward" in card.note


# -- financial-year scoping -------------------------------------------------


def test_only_trades_in_the_requested_year_are_counted():
    lots = [
        _lot(50_000, entry=date(2025, 5, 1), exit=date(2025, 6, 1)),  # FY 2025-26
        _lot(30_000, entry=date(2026, 5, 1), exit=date(2026, 6, 1)),  # FY 2026-27
    ]
    assert summarise(lots, year="2025-26").short_term_gain == pytest.approx(50_000)
    assert summarise(lots, year="2026-27").short_term_gain == pytest.approx(30_000)


def test_an_empty_year_reports_cleanly():
    card = summarise([], year="2026-27")
    assert card.total_tax == 0.0
    assert "No closed trades" in card.note


# -- open positions ---------------------------------------------------------


def test_holding_view_prices_the_twelve_month_cliff():
    view = holding_view(
        "TESTCO.NS",
        entry_date=date(2026, 1, 1),
        unrealised_gain=100_000.0,
        as_of=date(2026, 12, 1),
    )
    # 20% now vs 12.5% later on ₹1L = ₹7,500 for waiting 32 days.
    assert view.tax_if_sold_today == pytest.approx(20_000.0)
    assert view.tax_if_held_to_long_term == pytest.approx(12_500.0)
    assert view.saving_by_waiting == pytest.approx(7_500.0)
    assert view.days_to_long_term == 32


def test_a_position_already_long_term_shows_no_saving():
    view = holding_view(
        "TESTCO.NS",
        entry_date=date(2024, 1, 1),
        unrealised_gain=50_000.0,
        as_of=date(2026, 1, 1),
    )
    assert view.term_if_sold_today == "long_term"
    assert view.saving_by_waiting == 0.0


def test_a_position_at_a_loss_reports_no_tax_numbers():
    view = holding_view("TESTCO.NS", entry_date=date(2026, 1, 1), unrealised_gain=-5_000.0)
    assert view.tax_if_sold_today is None
