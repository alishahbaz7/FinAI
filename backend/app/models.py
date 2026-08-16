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


class XirrScope(BaseModel):
    """A money-weighted return, and the book it actually covers.

    XIRR is only defined where dated cashflows exist. Rather than blend
    scopes into one misleading number, each is reported with its own label.
    """

    scope: str
    label: str
    xirr_pct: float


class AllocationSlice(BaseModel):
    label: str
    current_value: float
    pct: float


class CategoryRow(BaseModel):
    name: str
    value: float


class CategoryGroup(BaseModel):
    label: str
    rows: list[CategoryRow]


class SourceSummary(BaseModel):
    kind: str
    label: str
    detail: str
    as_of: Optional[date] = None
    count: int


class PortfolioOverview(BaseModel):
    as_of: date
    total_invested: float
    total_current_value: float
    total_pnl: float
    absolute_return_pct: Optional[float]
    xirr: list[XirrScope]
    xirr_note: str
    allocation: list[AllocationSlice]
    categories: list[CategoryGroup]
    unpriced_symbols: list[str]
    sources: list[SourceSummary]


class PriceBar(BaseModel):
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: float


class IndicatorSeries(BaseModel):
    """Indicator values aligned index-for-index with the returned bars.

    None marks a period where the indicator isn't defined yet (an SMA-50 has
    no value until the 50th bar), so charts can skip rather than plot zero.
    """

    sma_50: list[Optional[float]] = []
    sma_200: list[Optional[float]] = []
    ema_20: list[Optional[float]] = []
    rsi_14: list[Optional[float]] = []
    macd: list[Optional[float]] = []
    macd_signal: list[Optional[float]] = []
    macd_histogram: list[Optional[float]] = []
    bb_upper: list[Optional[float]] = []
    bb_middle: list[Optional[float]] = []
    bb_lower: list[Optional[float]] = []
    atr_14: list[Optional[float]] = []


class Signal(BaseModel):
    """One indicator's read, with the number that produced it.

    `detail` exists so every signal can be traced back to its input — a
    reading you can't explain isn't worth acting on.
    """

    name: str
    direction: str  # "bullish" | "bearish" | "neutral"
    detail: str
    value: Optional[float] = None


class SignalSummary(BaseModel):
    bullish: int
    bearish: int
    neutral: int
    note: str


class StockAnalysis(BaseModel):
    symbol: str
    name: Optional[str] = None
    resolved_via: Optional[str] = None
    as_of: date
    last_close: float
    change_pct: Optional[float] = None
    period_high: float
    period_low: float
    bars: list[PriceBar]
    indicators: IndicatorSeries
    signals: list[Signal]
    summary: SignalSummary
    support: list[float] = []
    resistance: list[float] = []


class ResolvedHolding(BaseModel):
    name: str
    isin: Optional[str] = None
    symbol: Optional[str] = None
    resolved_via: Optional[str] = None
    asset_class: str


class SymbolOverride(BaseModel):
    key: str
    symbol: str
