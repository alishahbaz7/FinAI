"""Tests for fundamentals.

Statements are stubbed with a fixed pandas frame so the ratio arithmetic is
checkable by hand — the point is the formulas, not the provider.
"""

import pandas as pd
import pytest

from app.fundamentals import build

INFO = {
    "longName": "C. E. Info Systems Limited",
    "sector": "Technology",
    "industry": "Software - Infrastructure",
    "marketCap": 54_197_018_624,
    "trailingPE": 39.37,
    "bookValue": 165.25,
    "priceToBook": 5.99,
    "dividendYield": 0.35,
    "fiftyTwoWeekHigh": 1998.0,
    "fiftyTwoWeekLow": 795.0,
    "sharesOutstanding": 54_000_000,
    "debtToEquity": 0.778,
    "profitMargins": 0.28,
    "revenueGrowth": 0.149,
    "trailingEps": 25.14,
    "totalRevenue": 4_922_100_224,
}

FINANCIALS = pd.DataFrame(
    {pd.Timestamp("2026-03-31"): [1_903_700_000.0, 1_341_600_000.0]},
    index=["EBIT", "Net Income"],
)

BALANCE = pd.DataFrame(
    {
        pd.Timestamp("2026-03-31"): [9_049_500_000.0, 10_360_400_000.0, 1_152_900_000.0, 108_000_000.0],
        pd.Timestamp("2025-03-31"): [7_000_000_000.0, 8_000_000_000.0, 1_000_000_000.0, 108_000_000.0],
    },
    index=["Stockholders Equity", "Total Assets", "Current Liabilities", "Common Stock"],
)


def _source(symbol):
    return {"info": dict(INFO), "financials": FINANCIALS, "balance_sheet": BALANCE}


def _metric(group, label):
    return next(m for m in group if m.label == label)


def test_headline_valuation_matches_the_provider():
    f = build("MAPMYINDIA.NS", source=_source)
    assert _metric(f.valuation, "Market Cap").value == 5420  # rupees -> crore
    assert _metric(f.valuation, "Stock P/E").value == 39.37
    assert _metric(f.valuation, "Book Value").value == 165.25


def test_roe_uses_average_equity_not_the_closing_balance():
    # 1,341.6m / mean(9,049.5m, 7,000m) = 16.71%. Using the closing balance
    # alone would read 14.8% and overstate nothing that was actually earned.
    f = build("MAPMYINDIA.NS", source=_source)
    assert _metric(f.returns, "ROE").value == pytest.approx(16.71, abs=0.05)


def test_roce_uses_average_capital_employed():
    # EBIT 1,903.7m / mean(10,360.4−1,152.9, 8,000−1,000) = 23.49%.
    f = build("MAPMYINDIA.NS", source=_source)
    assert _metric(f.returns, "ROCE").value == pytest.approx(23.49, abs=0.05)


def test_every_derived_ratio_states_its_formula():
    # A number you cannot trace is a number you cannot argue with.
    f = build("MAPMYINDIA.NS", source=_source)
    assert _metric(f.returns, "ROE").basis
    assert _metric(f.returns, "ROCE").basis
    assert _metric(f.valuation, "Face Value").basis


def test_face_value_is_recovered_and_snapped_to_a_real_denomination():
    # 108,000,000 / 54,000,000 = exactly 2.
    f = build("MAPMYINDIA.NS", source=_source)
    assert _metric(f.valuation, "Face Value").value == 2.0


def test_percentages_are_scaled_consistently():
    f = build("MAPMYINDIA.NS", source=_source)
    assert _metric(f.growth, "Revenue Growth").value == pytest.approx(14.9)
    assert _metric(f.returns, "Profit Margin").value == pytest.approx(28.0)


def test_a_debt_ratio_reported_as_a_percentage_is_normalised():
    # yfinance gives 77.8 for some tickers and 0.778 for others.
    info = dict(INFO, debtToEquity=77.8)
    f = build("X.NS", source=lambda s: {"info": info, "financials": FINANCIALS, "balance_sheet": BALANCE})
    assert _metric(f.returns, "Debt / Equity").value == pytest.approx(0.78, abs=0.01)


def test_missing_statements_leave_ratios_empty_rather_than_wrong():
    f = build("X.NS", source=lambda s: {"info": dict(INFO), "financials": None, "balance_sheet": None})
    assert _metric(f.returns, "ROE").value is None
    assert _metric(f.returns, "ROCE").value is None
    # Provider-supplied valuation still works.
    assert _metric(f.valuation, "Stock P/E").value == 39.37


def test_a_symbol_with_no_fundamentals_says_so():
    f = build("^NSEI", source=lambda s: {"info": {}, "financials": None, "balance_sheet": None})
    assert f.note
    assert f.valuation == []


def test_endpoint_serves(monkeypatch):
    from fastapi.testclient import TestClient

    from app import fundamentals as module
    from app.main import app

    monkeypatch.setattr(module, "_yfinance_source", _source)
    response = TestClient(app).get("/api/fundamentals/MAPMYINDIA.NS")
    assert response.status_code == 200
    assert response.json()["name"] == "C. E. Info Systems Limited"
