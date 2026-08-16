import io

import openpyxl
import pytest

from app.xlsx_import import (
    looks_like_mutual_fund_statement,
    looks_like_stock_statement,
    parse_mutual_fund_holdings,
    parse_stock_holdings,
)


def _workbook_bytes(rows: list[tuple]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _stock_statement_rows():
    return [
        ("Name", "Test User"),
        ("Unique Client Code", "1234567890"),
        (None,),
        ("Holdings statement for stocks as on 01-06-2026",),
        (None,),
        ("Summary",),
        ("Invested Value", 10000.0),
        ("Closing Value", 11000.0),
        ("Unrealised P&L", 1000.0),
        (None,),
        ("Stock Name", "ISIN", "Quantity", "Average buy price", "Buy value", "Closing price", "Closing value", "Unrealised P&L"),
        ("ACME LTD", "INE000A00000", 10.0, 100.0, 1000.0, 110.0, 1100.0, 100.0),
        ("WIDGET CORP", "INE000B00000", 5.0, 200.0, 1000.0, 220.0, 1100.0, 100.0),
    ]


def _mf_statement_rows():
    return [
        (None,),
        (None,),
        ("Personal Details",),
        ("Name", "Test User"),
        ("Mobile Number", "9999999999"),
        ("PAN", "AAAAA0000A"),
        (None,),
        (None,),
        (None,),
        ("HOLDING SUMMARY",),
        (None,),
        (None,),
        ("Total Investments", "Current Portfolio Value", "Profit/Loss", "Profit/Loss %", "XIRR"),
        ("10000.0", "11000.0", "1000.0", "10%", "8.5%"),
        (None,),
        (None,),
        (None,),
        ("HOLDINGS AS ON 2026-06-01",),
        (None,),
        (None,),
        ("Scheme Name", "AMC", "Category", "Sub-category", "Folio No.", "Source", "Units", "Invested Value", "Current Value", "Returns", "XIRR"),
        (None,),
        ("Test Equity Fund Direct Growth", "Test AMC", "Equity", "ELSS", "12345", "External", 50.0, "5000.0", "5500.0", 500.0, "9%"),
        ("Test Debt Fund Direct Growth", "Test AMC", "Debt", "Short Duration", "67890", "Groww", 100.0, "5000.0", "5500.0", 500.0, "8%"),
    ]


def test_detects_stock_statement():
    content = _workbook_bytes(_stock_statement_rows())
    from app.xlsx_import import _load_rows

    rows = _load_rows(content)
    assert looks_like_stock_statement(rows)
    assert not looks_like_mutual_fund_statement(rows)


def test_parses_stock_statement():
    content = _workbook_bytes(_stock_statement_rows())
    snapshot = parse_stock_holdings(content)

    assert snapshot.as_of.isoformat() == "2026-06-01"
    assert snapshot.invested_value == 10000.0
    assert snapshot.closing_value == 11000.0
    assert snapshot.unrealised_pnl == 1000.0
    assert len(snapshot.holdings) == 2
    assert snapshot.holdings[0].name == "ACME LTD"
    assert snapshot.holdings[0].isin == "INE000A00000"
    assert snapshot.holdings[1].closing_value == 1100.0


def test_detects_mutual_fund_statement():
    content = _workbook_bytes(_mf_statement_rows())
    from app.xlsx_import import _load_rows

    rows = _load_rows(content)
    assert looks_like_mutual_fund_statement(rows)
    assert not looks_like_stock_statement(rows)


def test_parses_mutual_fund_statement():
    content = _workbook_bytes(_mf_statement_rows())
    snapshot = parse_mutual_fund_holdings(content)

    assert snapshot.as_of.isoformat() == "2026-06-01"
    assert snapshot.total_invested == 10000.0
    assert snapshot.current_value == 11000.0
    assert snapshot.profit_loss_pct == 10.0
    assert snapshot.xirr_pct == 8.5
    assert len(snapshot.holdings) == 2
    assert snapshot.holdings[0].scheme_name == "Test Equity Fund Direct Growth"
    assert snapshot.holdings[0].folio == "12345"
    assert snapshot.holdings[1].xirr_pct == 8.0


def test_unrecognized_file_raises():
    content = _workbook_bytes([("foo", "bar"), (1, 2)])
    with pytest.raises(ValueError):
        parse_stock_holdings(content)
    with pytest.raises(ValueError):
        parse_mutual_fund_holdings(content)
