"""Parses broker "holdings statement" Excel exports (observed from Groww).

Unlike the transaction/tradebook CSV importer, these files are a point-in-time
snapshot: current quantity, average cost, and closing price/value — with no
per-trade dates. They also carry the broker's own computed returns and XIRR,
which we store as-is rather than re-derive (we don't have the real cashflow
dates to recompute XIRR correctly from a snapshot).

Row positions aren't hardcoded — the header row is located by matching known
column labels — since export layouts can shift when a broker adds a row of
metadata above the table.
"""

import io
import re
from datetime import date, datetime
from typing import Optional

import openpyxl

from app.models import MutualFundHolding, MutualFundsSnapshot, StockHolding, StocksSnapshot

STOCK_HEADER = ["stock name", "isin", "quantity", "average buy price", "buy value", "closing price", "closing value", "unrealised p&l"]
MF_HEADER = ["scheme name", "amc", "category", "sub-category", "folio no.", "source", "units", "invested value", "current value", "returns", "xirr"]


def _load_rows(content: bytes) -> list[tuple]:
    wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
    ws = wb[wb.sheetnames[0]]
    return list(ws.iter_rows(values_only=True))


def _cell_text(value) -> str:
    return str(value).strip().lower() if value is not None else ""


def _find_header_row(rows: list[tuple], expected: list[str]) -> Optional[int]:
    for i, row in enumerate(rows):
        cells = [_cell_text(c) for c in row]
        if cells[: len(expected)] == expected:
            return i
    return None


def _find_labeled_value(rows: list[tuple], label: str):
    for row in rows:
        if row and _cell_text(row[0]) == label.lower():
            return row[1]
    return None


def _to_float(value) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").rstrip("%")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _find_date(rows: list[tuple]) -> Optional[date]:
    for row in rows:
        for cell in row:
            if not isinstance(cell, str):
                continue
            m = re.search(r"as on\s+(\d{2}-\d{2}-\d{4})", cell, re.IGNORECASE)
            if m:
                return datetime.strptime(m.group(1), "%d-%m-%Y").date()
            m = re.search(r"as on\s+(\d{4}-\d{2}-\d{2})", cell, re.IGNORECASE)
            if m:
                return datetime.strptime(m.group(1), "%Y-%m-%d").date()
    return None


def looks_like_stock_statement(rows: list[tuple]) -> bool:
    return _find_header_row(rows, STOCK_HEADER) is not None


def looks_like_mutual_fund_statement(rows: list[tuple]) -> bool:
    return _find_header_row(rows, MF_HEADER) is not None


def parse_stock_holdings(content: bytes) -> StocksSnapshot:
    rows = _load_rows(content)
    header_idx = _find_header_row(rows, STOCK_HEADER)
    if header_idx is None:
        raise ValueError("could not find the stock holdings table header in this file")

    holdings: list[StockHolding] = []
    for row in rows[header_idx + 1 :]:
        if not row or row[0] in (None, ""):
            break
        holdings.append(
            StockHolding(
                name=str(row[0]).strip(),
                isin=str(row[1]).strip() if row[1] else None,
                quantity=_to_float(row[2]) or 0.0,
                avg_buy_price=_to_float(row[3]) or 0.0,
                buy_value=_to_float(row[4]) or 0.0,
                closing_price=_to_float(row[5]) or 0.0,
                closing_value=_to_float(row[6]) or 0.0,
                unrealised_pnl=_to_float(row[7]) or 0.0,
            )
        )

    return StocksSnapshot(
        as_of=_find_date(rows),
        invested_value=_to_float(_find_labeled_value(rows, "Invested Value")),
        closing_value=_to_float(_find_labeled_value(rows, "Closing Value")),
        unrealised_pnl=_to_float(_find_labeled_value(rows, "Unrealised P&L")),
        holdings=holdings,
    )


def parse_mutual_fund_holdings(content: bytes) -> MutualFundsSnapshot:
    rows = _load_rows(content)
    header_idx = _find_header_row(rows, MF_HEADER)
    if header_idx is None:
        raise ValueError("could not find the mutual fund holdings table header in this file")

    holdings: list[MutualFundHolding] = []
    for row in rows[header_idx + 1 :]:
        if not row or row[0] in (None, ""):
            continue
        holdings.append(
            MutualFundHolding(
                scheme_name=str(row[0]).strip(),
                amc=str(row[1]).strip() if row[1] else None,
                category=str(row[2]).strip() if row[2] else None,
                sub_category=str(row[3]).strip() if row[3] else None,
                folio=str(row[4]).strip() if row[4] else None,
                source=str(row[5]).strip() if row[5] else None,
                units=_to_float(row[6]) or 0.0,
                invested_value=_to_float(row[7]) or 0.0,
                current_value=_to_float(row[8]) or 0.0,
                returns=_to_float(row[9]),
                xirr_pct=_to_float(row[10]),
            )
        )

    summary_label_row_idx = None
    for i, row in enumerate(rows):
        if row and _cell_text(row[0]) == "total investments":
            summary_label_row_idx = i
            break
    total_invested = current_value = profit_loss = profit_loss_pct = xirr_pct = None
    if summary_label_row_idx is not None and summary_label_row_idx + 1 < len(rows):
        values = rows[summary_label_row_idx + 1]
        total_invested = _to_float(values[0])
        current_value = _to_float(values[1])
        profit_loss = _to_float(values[2])
        profit_loss_pct = _to_float(values[3])
        xirr_pct = _to_float(values[4])

    return MutualFundsSnapshot(
        as_of=_find_date(rows),
        total_invested=total_invested,
        current_value=current_value,
        profit_loss=profit_loss,
        profit_loss_pct=profit_loss_pct,
        xirr_pct=xirr_pct,
        holdings=holdings,
    )
