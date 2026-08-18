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
    obv: list[Optional[float]] = []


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


class CandlestickPattern(BaseModel):
    """One recognised pattern, with the geometry and context behind it.

    `context_agrees` is the field that stops this being a pattern-badge
    generator: a bullish reversal in a rally has the right shape and the
    wrong setup, and saying so is more useful than reporting it flat.
    `confirmed` is null while the next session has yet to test the trigger.
    """

    name: str
    kind: str            # reversal | continuation | indecision | confirmation
    direction: str       # bullish | bearish | neutral
    date: date
    bars_spanned: int
    detail: str
    context: str
    context_agrees: bool
    trigger: Optional[float] = None
    confirmed: Optional[bool] = None
    volume_ratio: Optional[float] = None
    strength: float = 0.0


class TrendlineRead(BaseModel):
    """A fitted trendline. `from_date`/`from_value` and the last bar's
    `current_value` are the two points needed to draw it."""

    kind: str            # support | resistance
    slope_pct_per_bar: float
    touches: int
    from_date: date
    to_date: date
    from_value: float
    current_value: float
    distance_pct: float
    broken: bool
    break_date: Optional[date] = None
    break_volume_ratio: Optional[float] = None


class ChannelRead(BaseModel):
    direction: str       # ascending | descending | horizontal
    slope_pct_per_bar: float
    upper_start: float
    lower_start: float
    upper_now: float
    lower_now: float
    width_pct: float
    position_pct: float
    touches_upper: int
    touches_lower: int


class LevelRead(BaseModel):
    """A clustered price zone rather than a single swing print.

    `touches` is how many swings formed it and `flipped` records a change
    in polarity — a level built from lows that now sits above price.
    """

    price: float
    kind: str
    touches: int
    first_touch: date
    last_touch: date
    distance_pct: float
    flipped: bool
    note: str


class MarketStructure(BaseModel):
    support_trendline: Optional[TrendlineRead] = None
    resistance_trendline: Optional[TrendlineRead] = None
    channel: Optional[ChannelRead] = None
    levels: list[LevelRead] = []


class TimeframeRead(BaseModel):
    """One timeframe's own read, for the multi-timeframe comparison.

    Weekly and monthly bars are rolled up from the same daily series rather
    than fetched separately, so a disagreement between timeframes is always
    about the market and never about two vendors' data.
    """

    label: str
    bars: int
    trend: str
    detail: str


class Observation(BaseModel):
    """One thing worth noticing about the analysis as a whole.

    Distinct from a Signal: a signal is one measure's read, an observation
    looks across measures and names a tension, a quality problem, or a
    limit. Never a verdict.
    """

    key: str
    title: str
    detail: str
    kind: str            # agreement | conflict | quality | cost | limit
    value: Optional[float] = None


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
    patterns: list[CandlestickPattern] = []
    pattern_note: str = ""
    structure: MarketStructure = MarketStructure()
    timeframes: list[TimeframeRead] = []
    reading: list[Observation] = []


class StatementPeriod(BaseModel):
    """One period of reported statements, as posted to the API.

    Mirrors `fundamentals.Period`; every line is optional because real
    inputs are partial, and a ratio whose inputs are missing is reported as
    unavailable rather than blocking the ones that are computable. Use any
    single consistent unit — ₹ crores throughout, or ₹ throughout.
    """

    label: str

    revenue: Optional[float] = None
    gross_revenue: Optional[float] = None
    other_income: Optional[float] = None
    cogs: Optional[float] = None
    employee_cost: Optional[float] = None
    other_expenses: Optional[float] = None
    depreciation: Optional[float] = None
    finance_cost: Optional[float] = None
    exceptional_items: Optional[float] = None
    tax_expense: Optional[float] = None
    net_profit: Optional[float] = None

    current_assets: Optional[float] = None
    current_liabilities: Optional[float] = None
    inventory: Optional[float] = None
    trade_receivables: Optional[float] = None
    trade_payables: Optional[float] = None
    cash: Optional[float] = None
    total_assets: Optional[float] = None
    total_equity: Optional[float] = None
    borrowings: Optional[float] = None
    lease_liabilities: Optional[float] = None
    fixed_assets: Optional[float] = None

    cfo: Optional[float] = None
    cfi: Optional[float] = None
    cff: Optional[float] = None
    capex: Optional[float] = None

    shares_outstanding: Optional[float] = None
    price: Optional[float] = None
    dividend_per_share: Optional[float] = None


class StatementsIn(BaseModel):
    """Periods must be ordered oldest first — the average-balance ratios
    read the previous period as their opening balance."""

    company: str
    periods: list[StatementPeriod] = Field(min_length=1)


class RatioValueRead(BaseModel):
    period: str
    value: Optional[float] = None
    reason: Optional[str] = None      # why it is absent, when it is


class RatioRead(BaseModel):
    """One ratio across every period, with its definition attached.

    `numerator` and `denominator` are the audit trail: the same ratio name
    is computed differently in different places, and a figure here can only
    be lined up against a company's disclosed one if the basis travels with
    it.
    """

    key: str
    name: str
    family: str
    unit: str            # x | % | days
    numerator: str
    denominator: str
    better: str          # higher | lower | context
    values: list[RatioValueRead]
    latest: Optional[float] = None
    change: Optional[float] = None
    trend: str
    note: str = ""


class LineTrendRead(BaseModel):
    name: str
    values: list[Optional[float]]
    first: Optional[float] = None
    latest: Optional[float] = None
    change_pct: Optional[float] = None
    cagr_pct: Optional[float] = None
    note: str = ""


class DuPontRead(BaseModel):
    """ROE split into margin, turnover, and leverage — where the three
    statements meet, and the only way to tell a better business from a more
    heavily borrowed one."""

    period: str
    net_margin_pct: Optional[float] = None
    asset_turnover: Optional[float] = None
    equity_multiplier: Optional[float] = None
    roe_pct: Optional[float] = None
    note: str = ""


class FlagRead(BaseModel):
    severity: str        # risk | watch | caveat
    title: str
    detail: str


class FundamentalReport(BaseModel):
    company: str
    periods: list[str]
    families: list[str]
    ratios: list[RatioRead]
    line_trends: list[LineTrendRead]
    dupont: list[DuPontRead]
    flags: list[FlagRead]
    note: str = ""


class ResolvedHolding(BaseModel):
    name: str
    isin: Optional[str] = None
    symbol: Optional[str] = None
    resolved_via: Optional[str] = None
    asset_class: str


class SymbolOverride(BaseModel):
    key: str
    symbol: str
