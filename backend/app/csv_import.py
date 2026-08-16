"""Tolerant CSV import for broker transaction/tradebook exports.

Different brokers name columns differently (Zerodha, Groww, Upstox, a plain
CAS-derived export, ...). Rather than demand one exact schema, this maps a
set of known header aliases onto our internal fields and skips rows it can't
confidently parse instead of failing the whole import.
"""

import csv
import io
from datetime import datetime

from app.models import TransactionIn, TransactionType

COLUMN_ALIASES: dict[str, list[str]] = {
    "symbol": ["symbol", "tradingsymbol", "trading symbol", "scrip", "stock", "instrument", "isin"],
    "date": ["date", "trade date", "order date", "transaction date", "execution date"],
    "type": ["type", "trade type", "transaction type", "buy/sell", "txn type"],
    "quantity": ["quantity", "qty", "shares", "units"],
    "price": ["price", "trade price", "avg price", "average price", "rate"],
}

DATE_FORMATS = ["%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y", "%d-%b-%Y", "%d %b %Y"]


def _normalize_header(header: str) -> str:
    return header.strip().lower().rstrip(".")


def _map_columns(fieldnames: list[str]) -> dict[str, str]:
    normalized = {_normalize_header(f): f for f in fieldnames}
    mapping: dict[str, str] = {}
    for field, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in normalized:
                mapping[field] = normalized[alias]
                break
    return mapping


def _parse_date(value: str):
    value = value.strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognized date format: {value!r}")


def _parse_type(value: str) -> TransactionType:
    value = value.strip().lower()
    if value in ("buy", "b", "purchase"):
        return TransactionType.buy
    if value in ("sell", "s", "sale"):
        return TransactionType.sell
    raise ValueError(f"unrecognized transaction type: {value!r}")


def parse_transactions_csv(content: bytes) -> tuple[list[TransactionIn], list[str]]:
    """Returns (parsed transactions, human-readable skip reasons)."""
    text = content.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return [], ["file has no header row"]

    mapping = _map_columns(reader.fieldnames)
    missing = [f for f in COLUMN_ALIASES if f not in mapping]
    if missing:
        return [], [f"could not find columns for: {', '.join(missing)}"]

    parsed: list[TransactionIn] = []
    skipped: list[str] = []
    for i, row in enumerate(reader, start=2):  # header is row 1
        try:
            symbol = row[mapping["symbol"]].strip().upper()
            txn_date = _parse_date(row[mapping["date"]])
            txn_type = _parse_type(row[mapping["type"]])
            quantity = abs(float(str(row[mapping["quantity"]]).replace(",", "")))
            price = abs(float(str(row[mapping["price"]]).replace(",", "")))
            if not symbol or quantity <= 0 or price <= 0:
                raise ValueError("empty symbol or non-positive quantity/price")
            parsed.append(
                TransactionIn(symbol=symbol, date=txn_date, type=txn_type, quantity=quantity, price=price)
            )
        except (ValueError, KeyError) as exc:
            skipped.append(f"row {i}: {exc}")

    return parsed, skipped
