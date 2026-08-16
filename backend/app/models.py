from datetime import date
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class TransactionType(str, Enum):
    buy = "buy"
    sell = "sell"


class TransactionIn(BaseModel):
    symbol: str
    date: date
    type: TransactionType
    quantity: float = Field(gt=0)
    price: float = Field(gt=0)


class Transaction(TransactionIn):
    id: str


class PriceUpdate(BaseModel):
    price: float = Field(gt=0)


class HoldingSummary(BaseModel):
    symbol: str
    quantity: float
    avg_buy_price: float
    invested_value: float
    realized_pnl: float
    current_price: Optional[float] = None
    current_value: Optional[float] = None
    unrealized_gain: Optional[float] = None
    unrealized_gain_pct: Optional[float] = None
    xirr_pct: Optional[float] = None


class PortfolioSummary(BaseModel):
    as_of: date
    total_invested: float
    total_current_value: float
    total_realized_pnl: float
    total_unrealized_pnl: float
    absolute_return_pct: Optional[float]
    xirr_pct: Optional[float]
    holdings: list[HoldingSummary]
    unpriced_symbols: list[str]


class ImportResult(BaseModel):
    imported: int
    skipped: list[str]


class StockHolding(BaseModel):
    name: str
    isin: Optional[str] = None
    quantity: float
    avg_buy_price: float
    buy_value: float
    closing_price: float
    closing_value: float
    unrealised_pnl: float


class StocksSnapshot(BaseModel):
    as_of: Optional[date] = None
    invested_value: Optional[float] = None
    closing_value: Optional[float] = None
    unrealised_pnl: Optional[float] = None
    holdings: list[StockHolding] = []


class MutualFundHolding(BaseModel):
    scheme_name: str
    amc: Optional[str] = None
    category: Optional[str] = None
    sub_category: Optional[str] = None
    folio: Optional[str] = None
    source: Optional[str] = None
    units: float
    invested_value: float
    current_value: float
    returns: Optional[float] = None
    xirr_pct: Optional[float] = None


class MutualFundsSnapshot(BaseModel):
    as_of: Optional[date] = None
    total_invested: Optional[float] = None
    current_value: Optional[float] = None
    profit_loss: Optional[float] = None
    profit_loss_pct: Optional[float] = None
    xirr_pct: Optional[float] = None
    holdings: list[MutualFundHolding] = []


class SnapshotImportResult(BaseModel):
    kind: str
    holdings_found: int
