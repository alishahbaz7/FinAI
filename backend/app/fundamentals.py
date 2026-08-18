"""Financial-statement ratio analysis, computed from reported statements.

The counterpart to indicators.py on the fundamental side, and built on the
same rule: every number carries the numerator and denominator that produced
it. That is not decoration. Ratios with the same name are computed
differently in different places, and a ratio compared against a
differently-defined one is worse than no ratio at all.

**Indian definitions are the default, and they differ.** Schedule III to
the Companies Act, 2013 and SEBI's LODR Regulations require listed Indian
companies to disclose a specific ratio set with specific bases, and two of
them depart from the international textbook:

- Inventory and receivables turnover divide by the **average** balance over
  the year, not the closing balance.
- Inventory turnover uses **revenue** as its numerator, where the US
  convention uses cost of goods sold. The two are not comparable, so both
  are computed and labelled rather than one being silently chosen.
- The revenue they use is the narrower "sale of products and services" line,
  not the P&L's revenue from operations — a ~1% gap that is the difference
  between reconciling with an annual report and not.

Return on equity likewise divides by *average* shareholders' equity, and is
struck on profit *before exceptional items*. Getting these right is what
lets a computed figure be checked against a company's own annual report —
which the tests do, against ITC's FY24 disclosures.

**A ratio that cannot be computed says why.** A turnover ratio needs both
ends of the year to average; asked for the earliest period in a series it
has no opening balance, and reporting "0.0" there would be a fabrication.
Each such ratio returns its reason instead.

**No scores, no verdicts.** The engine computes, trends, and flags. What a
34% ROCE is worth depends on the industry, the cycle, and what you paid —
none of which is in the statements.
"""

from dataclasses import dataclass
from typing import Callable, Optional, Sequence

# --- Ratio families, following the six-way split of the course material ---
LIQUIDITY = "Liquidity"
PROFITABILITY = "Profitability"
LEVERAGE = "Leverage & Solvency"
EFFICIENCY = "Efficiency"
VALUATION = "Valuation"
MARKET = "Market Performance"

FAMILY_ORDER = (LIQUIDITY, PROFITABILITY, LEVERAGE, EFFICIENCY, VALUATION, MARKET)

HIGHER = "higher"
LOWER = "lower"
CONTEXT = "context"

IMPROVING = "improving"
DETERIORATING = "deteriorating"
STABLE = "stable"
MIXED = "mixed"
# Fewer than two values is not a flat trend, it is no trend. Calling it
# "stable" would assert something the data cannot support — and a ratio that
# could not be computed at all would read as reassuringly steady.
INDETERMINATE = "—"

DAYS_IN_YEAR = 365

# A ratio moving less than this share of its own level is noise, not a trend.
STABLE_BAND = 0.05
# Above this, interest cover stops being informative — the company is
# effectively unlevered and the ratio is dividing by nearly nothing.
UNLEVERED_COVER = 100.0
NEGLIGIBLE_DEBT_RATIO = 0.01


class Unavailable(Exception):
    """A ratio's input was not reported, or its denominator is unusable.

    Carried through to the output as a reason string, so a blank cell in a
    table can be distinguished from a genuine zero.
    """


# =========================================================================
# Input
# =========================================================================


@dataclass(frozen=True)
class Period:
    """One reporting period's statements, in any single consistent unit.

    Every field is optional because real inputs are partial — a broker's
    export carries different lines than an annual report, and a ratio whose
    inputs are missing should be reported as unavailable rather than block
    the twenty that are computable.

    `revenue` is revenue from operations — the P&L's top line, excluding
    other income. Keeping other income out is what makes margins
    comparable: bundling it in flatters the operating margin of any company
    with a large treasury, which for Indian conglomerates is most of them.
    Every margin in the cascade is struck on this one denominator so the
    margins nest.

    `gross_revenue` is the narrower "sale of products and services" line and
    is optional; see `turnover_revenue` for why it exists.
    """

    label: str

    # --- Income statement ---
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

    # --- Balance sheet ---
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

    # --- Cash flow ---
    cfo: Optional[float] = None
    cfi: Optional[float] = None
    cff: Optional[float] = None
    capex: Optional[float] = None

    # --- Market and per-share ---
    shares_outstanding: Optional[float] = None
    price: Optional[float] = None
    dividend_per_share: Optional[float] = None

    # --- Derived: income statement cascade (the Lemonade Stand walk-down) ---

    @property
    def turnover_revenue(self) -> Optional[float]:
        """The revenue line Schedule III turnover ratios are struck against.

        Indian issuers disclose inventory and receivables turnover against
        "gross revenue from the sale of products and services", which
        excludes other operating revenue and therefore differs from the
        P&L's revenue-from-operations line — by about 1% for a large FMCG
        company, enough to make a computed ratio miss a disclosed one.

        Falls back to `revenue` when the finer line is not supplied, so the
        distinction costs nothing when it is not available.
        """
        return self.gross_revenue if self.gross_revenue is not None else self.revenue

    @property
    def gross_profit(self) -> Optional[float]:
        return _sub(self.revenue, self.cogs)

    @property
    def ebitda(self) -> Optional[float]:
        return _sub(self.gross_profit, _add(self.employee_cost, self.other_expenses))

    @property
    def operating_profit(self) -> Optional[float]:
        """EBIT from operations, before other income.

        Other income is excluded on purpose: interest on a cash pile is not
        operating performance, and folding it in is the single most common
        way an operating margin gets overstated.
        """
        return _sub(self.ebitda, self.depreciation)

    @property
    def pbt(self) -> Optional[float]:
        """Operating profit bridged to profit before tax.

        The three bridge lines default to nil when absent, unlike the
        components of operating profit above, and the asymmetry is
        deliberate. Every trading company has a cost of materials and
        operating expenses, so a statement that omits them has omitted
        them. But plenty of companies genuinely have no other income, no
        borrowings to pay interest on, and no exceptional items — a P&L
        without those lines is asserting they are nil, and reading it that
        way is what a human does. Treating them as unknown instead would
        make PBT uncomputable for any debt-free business.
        """
        if self.operating_profit is None:
            return None
        return (
            self.operating_profit
            + _or_zero(self.other_income)
            - _or_zero(self.finance_cost)
            + _or_zero(self.exceptional_items)
        )

    @property
    def pat(self) -> Optional[float]:
        if self.net_profit is not None:
            return self.net_profit
        return _sub(self.pbt, self.tax_expense)

    @property
    def pat_normalised(self) -> Optional[float]:
        """Profit before exceptional items — the base Schedule III uses.

        Stripped pre-tax, without unwinding the tax on the exceptional item,
        because the tax attributable to it is rarely disclosed separately.
        Where exceptional items are small the difference is immaterial;
        where they are large, that is itself the finding, and the flag for
        it says so.
        """
        if self.pat is None:
            return None
        if self.exceptional_items is None:
            return self.pat
        return self.pat - self.exceptional_items

    # --- Derived: balance sheet ---

    @property
    def total_debt(self) -> Optional[float]:
        """Borrowings plus lease liabilities.

        Leases are included because Ind AS 116 moved operating leases onto
        the balance sheet in FY20: a pre-FY20 debt figure that excludes
        them is not comparable with a post-FY20 one that does, and for a
        retailer or hotel chain the gap is most of the debt. A missing
        lease line is read as nil for the same reason as the PBT bridge,
        but a missing borrowings line leaves debt unknown.
        """
        if self.borrowings is None:
            return None
        return self.borrowings + _or_zero(self.lease_liabilities)

    @property
    def working_capital(self) -> Optional[float]:
        return _sub(self.current_assets, self.current_liabilities)

    @property
    def capital_employed(self) -> Optional[float]:
        """Total assets less current liabilities.

        One of several bases in use — some issuers net off investments or
        cash, so a computed ROCE can differ from a disclosed one by a few
        percentage points without either being wrong. The label travels
        with the number for exactly that reason.
        """
        return _sub(self.total_assets, self.current_liabilities)

    @property
    def free_cash_flow(self) -> Optional[float]:
        return _sub(self.cfo, self.capex)

    @property
    def market_cap(self) -> Optional[float]:
        return _mul(self.price, self.shares_outstanding)

    @property
    def enterprise_value(self) -> Optional[float]:
        base = _add(self.market_cap, self.total_debt)
        return _sub(base, self.cash)

    @property
    def eps(self) -> Optional[float]:
        return _div(self.pat, self.shares_outstanding)

    @property
    def book_value_per_share(self) -> Optional[float]:
        return _div(self.total_equity, self.shares_outstanding)


def _or_zero(value: Optional[float]) -> float:
    """Read an absent bridge line as nil. See `Period.pbt` for why."""
    return 0.0 if value is None else value


def _add(a: Optional[float], b: Optional[float]) -> Optional[float]:
    # A missing component makes the total unknown, not smaller: returning
    # `a` when `b` is absent would silently understate every derived line.
    if a is None or b is None:
        return None
    return a + b


def _sub(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None:
        return None
    return a - b


def _mul(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None:
        return None
    return a * b


def _div(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None or b == 0:
        return None
    return a / b


# =========================================================================
# Output
# =========================================================================


@dataclass(frozen=True)
class RatioValue:
    period: str
    value: Optional[float]
    reason: Optional[str] = None      # why it is absent, when it is


@dataclass(frozen=True)
class Ratio:
    """One ratio across every period, with its definition attached.

    `numerator` and `denominator` are the audit trail, written the way an
    annual report's own ratio note writes them, so a figure here can be
    lined up against a disclosed one and any difference traced to the
    basis rather than argued about.
    """

    key: str
    name: str
    family: str
    unit: str                          # "x" | "%" | "days"
    numerator: str
    denominator: str
    better: str                        # higher | lower | context
    values: list[RatioValue]           # oldest first
    latest: Optional[float]
    change: Optional[float]            # latest minus earliest, in `unit`
    trend: str
    note: str = ""


@dataclass(frozen=True)
class LineTrend:
    """Growth in a statement line item, which unlike a ratio has a CAGR."""

    name: str
    values: list[Optional[float]]
    first: Optional[float]
    latest: Optional[float]
    change_pct: Optional[float]
    cagr_pct: Optional[float]
    note: str = ""


@dataclass(frozen=True)
class DuPont:
    """ROE split into margin, turnover, and leverage.

    Where the three statements meet: net margin is the income statement,
    asset turnover the balance sheet against it, and the equity multiplier
    the funding mix. It answers the question a bare ROE cannot — whether a
    rising return came from the business earning more or from borrowing
    more, which are opposite findings that a single number hides.
    """

    period: str
    net_margin_pct: Optional[float]
    asset_turnover: Optional[float]
    equity_multiplier: Optional[float]
    roe_pct: Optional[float]
    note: str = ""


@dataclass(frozen=True)
class Flag:
    """Something in the numbers worth a second look, with its evidence."""

    severity: str                      # "risk" | "watch" | "caveat"
    title: str
    detail: str


@dataclass(frozen=True)
class FundamentalAnalysis:
    company: str
    periods: list[str]
    ratios: list[Ratio]
    line_trends: list[LineTrend]
    dupont: list[DuPont]
    flags: list[Flag]
    note: str = ""

    def by_family(self) -> dict[str, list[Ratio]]:
        grouped: dict[str, list[Ratio]] = {f: [] for f in FAMILY_ORDER}
        for ratio in self.ratios:
            grouped.setdefault(ratio.family, []).append(ratio)
        return {f: rs for f, rs in grouped.items() if rs}


# =========================================================================
# Computation helpers used by the definitions
# =========================================================================


def req(value: Optional[float], label: str) -> float:
    if value is None:
        raise Unavailable(f"{label} not reported")
    return value


def ratio_of(numerator: Optional[float], denominator: Optional[float], labels: str) -> float:
    n = req(numerator, labels.split("/")[0].strip())
    d = req(denominator, labels.split("/")[-1].strip())
    if d == 0:
        raise Unavailable(f"{labels.split('/')[-1].strip()} is zero")
    return n / d


def average(
    current: Optional[float], prior: Optional[Period], attribute: str, label: str
) -> float:
    """Mean of a balance-sheet balance across the period.

    Schedule III strikes turnover and return ratios against the average
    balance, not the closing one — a company that doubled its inventory on
    the last day of the year has not doubled its inventory days. The
    earliest period in any series therefore cannot support these ratios,
    and says so rather than quietly falling back to the closing balance.
    """
    closing = req(current, label)
    if prior is None:
        raise Unavailable(
            f"no prior period — an average {label} needs both the opening and closing balance"
        )
    opening = req(getattr(prior, attribute), f"prior-period {label}")
    total = closing + opening
    if total == 0:
        raise Unavailable(f"average {label} is zero")
    return total / 2


def days_from_turnover(turnover: float) -> float:
    if turnover == 0:
        raise Unavailable("turnover is zero, so a days figure is undefined")
    return DAYS_IN_YEAR / turnover


# =========================================================================
# The ratio definitions
# =========================================================================

Compute = Callable[[Period, Optional[Period]], float]


@dataclass(frozen=True)
class Definition:
    key: str
    name: str
    family: str
    unit: str
    numerator: str
    denominator: str
    better: str
    compute: Compute
    note: str = ""


def _pct(value: float) -> float:
    return value * 100


DEFINITIONS: tuple[Definition, ...] = (
    # --- Liquidity ------------------------------------------------------
    Definition(
        "current_ratio", "Current Ratio", LIQUIDITY, "x",
        "Current Assets", "Current Liabilities", HIGHER,
        lambda c, p: ratio_of(c.current_assets, c.current_liabilities,
                              "Current Assets / Current Liabilities"),
        note="Schedule III basis. High is not automatically safe — see the "
             "inventory-heavy flag.",
    ),
    Definition(
        "quick_ratio", "Quick Ratio (Acid Test)", LIQUIDITY, "x",
        "Current Assets − Inventory", "Current Liabilities", HIGHER,
        lambda c, p: ratio_of(_sub(c.current_assets, c.inventory), c.current_liabilities,
                              "Current Assets less Inventory / Current Liabilities"),
        note="Strips out the current asset that cannot be sold quickly without "
             "a discount.",
    ),
    Definition(
        "cash_ratio", "Cash Ratio", LIQUIDITY, "x",
        "Cash & Equivalents", "Current Liabilities", HIGHER,
        lambda c, p: ratio_of(c.cash, c.current_liabilities,
                              "Cash / Current Liabilities"),
    ),
    Definition(
        "ocf_ratio", "Operating Cash Flow Ratio", LIQUIDITY, "x",
        "Cash Flow from Operations", "Current Liabilities", HIGHER,
        lambda c, p: ratio_of(c.cfo, c.current_liabilities,
                              "CFO / Current Liabilities"),
        note="Liquidity from cash actually generated rather than from balances "
             "held.",
    ),

    # --- Profitability --------------------------------------------------
    Definition(
        "gross_margin", "Gross Profit Margin", PROFITABILITY, "%",
        "Gross Profit", "Revenue", HIGHER,
        lambda c, p: _pct(ratio_of(c.gross_profit, c.revenue, "Gross Profit / Revenue")),
    ),
    Definition(
        "ebitda_margin", "EBITDA Margin", PROFITABILITY, "%",
        "EBITDA", "Revenue", HIGHER,
        lambda c, p: _pct(ratio_of(c.ebitda, c.revenue, "EBITDA / Revenue")),
    ),
    Definition(
        "operating_margin", "Operating Profit Margin", PROFITABILITY, "%",
        "Operating Profit (EBIT)", "Revenue", HIGHER,
        lambda c, p: _pct(ratio_of(c.operating_profit, c.revenue,
                                   "Operating Profit / Revenue")),
        note="Excludes other income, so treasury returns cannot flatter the "
             "operating line.",
    ),
    Definition(
        "net_margin", "Net Profit Margin", PROFITABILITY, "%",
        "Profit for the year (before exceptional items)", "Revenue", HIGHER,
        lambda c, p: _pct(ratio_of(c.pat_normalised, c.revenue,
                                   "Profit before exceptional items / Revenue")),
        note="SEBI LODR basis: struck before exceptional items so one-off gains "
             "do not read as earnings power.",
    ),
    Definition(
        "roa", "Return on Assets", PROFITABILITY, "%",
        "Profit for the year", "Average Total Assets", HIGHER,
        lambda c, p: _pct(
            req(c.pat, "profit") / average(c.total_assets, p, "total_assets", "total assets")
        ),
    ),
    Definition(
        "roe", "Return on Equity", PROFITABILITY, "%",
        "Profit for the year (before exceptional items)", "Average Shareholders' Equity", HIGHER,
        lambda c, p: _pct(
            req(c.pat_normalised, "profit before exceptional items")
            / average(c.total_equity, p, "total_equity", "shareholders' equity")
        ),
        note="Schedule III basis exactly: profit before exceptional items over "
             "*average* equity. Decomposed in the DuPont table.",
    ),
    Definition(
        "roce", "Return on Capital Employed", PROFITABILITY, "%",
        "Profit before exceptional items, interest and tax", "Average Capital Employed", HIGHER,
        lambda c, p: _pct(
            req(_add(c.operating_profit, c.other_income), "EBIT")
            / average(c.capital_employed, p, "capital_employed", "capital employed")
        ),
        note="Capital employed taken as total assets less current liabilities. "
             "Issuers using a different basis will disclose a different figure.",
    ),
    Definition(
        "pbt_margin", "PBT Margin", PROFITABILITY, "%",
        "Profit Before Tax", "Revenue", HIGHER,
        lambda c, p: _pct(ratio_of(c.pbt, c.revenue, "PBT / Revenue")),
    ),
    Definition(
        "cash_conversion", "Cash Conversion (CFO / PAT)", PROFITABILITY, "x",
        "Cash Flow from Operations", "Profit for the year", HIGHER,
        lambda c, p: ratio_of(c.cfo, c.pat, "CFO / Profit"),
        note="Earnings quality: profit is an opinion until it turns into cash. "
             "Persistently below 1 deserves an explanation.",
    ),

    # --- Leverage & solvency --------------------------------------------
    Definition(
        "debt_equity", "Debt to Equity", LEVERAGE, "x",
        "Borrowings + Lease Liabilities", "Shareholders' Equity", LOWER,
        lambda c, p: ratio_of(c.total_debt, c.total_equity, "Total Debt / Equity"),
        note="Issuers with negligible debt disclose this as not relevant; the "
             "computed figure is shown anyway, with a flag.",
    ),
    Definition(
        "debt_ratio", "Debt Ratio", LEVERAGE, "x",
        "Total Debt", "Total Assets", LOWER,
        lambda c, p: ratio_of(c.total_debt, c.total_assets, "Total Debt / Total Assets"),
    ),
    Definition(
        "equity_ratio", "Equity Ratio", LEVERAGE, "x",
        "Shareholders' Equity", "Total Assets", HIGHER,
        lambda c, p: ratio_of(c.total_equity, c.total_assets, "Equity / Total Assets"),
    ),
    Definition(
        "interest_cover", "Interest Coverage", LEVERAGE, "x",
        "Operating Profit (EBIT)", "Finance Cost", HIGHER,
        lambda c, p: ratio_of(c.operating_profit, c.finance_cost, "EBIT / Finance Cost"),
        note="Below about 3 the cushion is thin; above 100 the company is "
             "effectively unlevered and the ratio stops meaning much.",
    ),
    Definition(
        "dscr", "Debt Service Coverage", LEVERAGE, "x",
        "EBITDA", "Finance Cost + Current Borrowings", HIGHER,
        lambda c, p: ratio_of(c.ebitda, _add(c.finance_cost, c.borrowings),
                              "EBITDA / debt service"),
    ),
    Definition(
        "cashflow_to_debt", "Cash Flow to Debt", LEVERAGE, "x",
        "Cash Flow from Operations", "Total Debt", HIGHER,
        lambda c, p: ratio_of(c.cfo, c.total_debt, "CFO / Total Debt"),
    ),
    Definition(
        "capitalization", "Capitalization Ratio", LEVERAGE, "x",
        "Total Debt", "Total Debt + Equity", LOWER,
        lambda c, p: ratio_of(c.total_debt, _add(c.total_debt, c.total_equity),
                              "Debt / (Debt + Equity)"),
    ),

    # --- Efficiency -----------------------------------------------------
    Definition(
        "inventory_turnover", "Inventory Turnover (Schedule III)", EFFICIENCY, "x",
        "Revenue", "Average Inventory", HIGHER,
        lambda c, p: req(c.turnover_revenue, "revenue")
        / average(c.inventory, p, "inventory", "inventory"),
        note="Indian disclosure basis: revenue over average inventory. Not "
             "comparable with the COGS-based figure below or with most "
             "non-Indian filings.",
    ),
    Definition(
        "inventory_turnover_cogs", "Inventory Turnover (COGS basis)", EFFICIENCY, "x",
        "Cost of Goods Sold", "Average Inventory", HIGHER,
        lambda c, p: req(c.cogs, "COGS") / average(c.inventory, p, "inventory", "inventory"),
        note="International convention. Use this one when comparing against a "
             "non-Indian peer.",
    ),
    Definition(
        "dio", "Days Inventory Outstanding", EFFICIENCY, "days",
        "365", "Inventory Turnover (COGS basis)", LOWER,
        lambda c, p: days_from_turnover(
            req(c.cogs, "COGS") / average(c.inventory, p, "inventory", "inventory")
        ),
        note="Built on the COGS basis, since days of stock is a question about "
             "cost held, not revenue booked.",
    ),
    Definition(
        "receivables_turnover", "Trade Receivables Turnover", EFFICIENCY, "x",
        "Revenue", "Average Trade Receivables", HIGHER,
        lambda c, p: req(c.turnover_revenue, "revenue")
        / average(c.trade_receivables, p, "trade_receivables", "trade receivables"),
    ),
    Definition(
        "dso", "Days Sales Outstanding", EFFICIENCY, "days",
        "365", "Trade Receivables Turnover", LOWER,
        lambda c, p: days_from_turnover(
            req(c.turnover_revenue, "revenue")
            / average(c.trade_receivables, p, "trade_receivables", "trade receivables")
        ),
    ),
    Definition(
        "payables_turnover", "Trade Payables Turnover", EFFICIENCY, "x",
        "COGS + Other Expenses", "Average Trade Payables", CONTEXT,
        lambda c, p: req(_add(c.cogs, c.other_expenses), "COGS and other expenses")
        / average(c.trade_payables, p, "trade_payables", "trade payables"),
        note="Neither direction is good on its own: slow payment funds working "
             "capital cheaply and strains suppliers.",
    ),
    Definition(
        "dpo", "Days Payable Outstanding", EFFICIENCY, "days",
        "365", "Trade Payables Turnover", CONTEXT,
        lambda c, p: days_from_turnover(
            req(_add(c.cogs, c.other_expenses), "COGS and other expenses")
            / average(c.trade_payables, p, "trade_payables", "trade payables")
        ),
    ),
    Definition(
        "asset_turnover", "Asset Turnover", EFFICIENCY, "x",
        "Revenue", "Average Total Assets", HIGHER,
        lambda c, p: req(c.revenue, "revenue")
        / average(c.total_assets, p, "total_assets", "total assets"),
    ),
    Definition(
        "fixed_asset_turnover", "Fixed Asset Turnover", EFFICIENCY, "x",
        "Revenue", "Average Fixed Assets", HIGHER,
        lambda c, p: req(c.revenue, "revenue")
        / average(c.fixed_assets, p, "fixed_assets", "fixed assets"),
    ),
    Definition(
        "net_capital_turnover", "Net Capital Turnover", EFFICIENCY, "x",
        "Revenue", "Working Capital", HIGHER,
        lambda c, p: ratio_of(c.turnover_revenue, c.working_capital, "Revenue / Working Capital"),
        note="Schedule III basis, on closing working capital rather than an "
             "average.",
    ),
    Definition(
        "operating_cycle", "Operating Cycle", EFFICIENCY, "days",
        "DIO + DSO", "—", LOWER,
        lambda c, p: days_from_turnover(
            req(c.cogs, "COGS") / average(c.inventory, p, "inventory", "inventory")
        )
        + days_from_turnover(
            req(c.turnover_revenue, "revenue")
            / average(c.trade_receivables, p, "trade_receivables", "trade receivables")
        ),
    ),
    Definition(
        "cash_conversion_cycle", "Cash Conversion Cycle", EFFICIENCY, "days",
        "DIO + DSO − DPO", "—", LOWER,
        lambda c, p: days_from_turnover(
            req(c.cogs, "COGS") / average(c.inventory, p, "inventory", "inventory")
        )
        + days_from_turnover(
            req(c.turnover_revenue, "revenue")
            / average(c.trade_receivables, p, "trade_receivables", "trade receivables")
        )
        - days_from_turnover(
            req(_add(c.cogs, c.other_expenses), "COGS and other expenses")
            / average(c.trade_payables, p, "trade_payables", "trade payables")
        ),
        note="Negative is a strong position: suppliers are funding the working "
             "capital rather than the shareholders.",
    ),

    # --- Valuation ------------------------------------------------------
    Definition(
        "pe", "Price to Earnings", VALUATION, "x",
        "Price per Share", "Earnings per Share", CONTEXT,
        lambda c, p: ratio_of(c.price, c.eps, "Price / EPS"),
        note="A low P/E is not automatically cheap and a high one not "
             "automatically dear — it prices expected growth.",
    ),
    Definition(
        "pb", "Price to Book", VALUATION, "x",
        "Price per Share", "Book Value per Share", CONTEXT,
        lambda c, p: ratio_of(c.price, c.book_value_per_share, "Price / Book Value"),
    ),
    Definition(
        "ps", "Price to Sales", VALUATION, "x",
        "Market Capitalisation", "Revenue", CONTEXT,
        lambda c, p: ratio_of(c.market_cap, c.revenue, "Market Cap / Revenue"),
    ),
    Definition(
        "pcf", "Price to Cash Flow", VALUATION, "x",
        "Market Capitalisation", "Cash Flow from Operations", CONTEXT,
        lambda c, p: ratio_of(c.market_cap, c.cfo, "Market Cap / CFO"),
    ),
    Definition(
        "pfcf", "Price to Free Cash Flow", VALUATION, "x",
        "Market Capitalisation", "Free Cash Flow", CONTEXT,
        lambda c, p: ratio_of(c.market_cap, c.free_cash_flow, "Market Cap / FCF"),
    ),
    Definition(
        "ev_ebitda", "EV / EBITDA", VALUATION, "x",
        "Enterprise Value", "EBITDA", CONTEXT,
        lambda c, p: ratio_of(c.enterprise_value, c.ebitda, "EV / EBITDA"),
        note="Neutral to capital structure, so it compares a levered company "
             "with an unlevered one more fairly than P/E does.",
    ),
    Definition(
        "ev_sales", "EV / Sales", VALUATION, "x",
        "Enterprise Value", "Revenue", CONTEXT,
        lambda c, p: ratio_of(c.enterprise_value, c.revenue, "EV / Revenue"),
    ),
    Definition(
        "dividend_yield", "Dividend Yield", VALUATION, "%",
        "Dividend per Share", "Price per Share", HIGHER,
        lambda c, p: _pct(ratio_of(c.dividend_per_share, c.price, "DPS / Price")),
    ),

    # --- Market performance ---------------------------------------------
    Definition(
        "eps", "Earnings per Share", MARKET, "x",
        "Profit for the year", "Shares Outstanding", HIGHER,
        lambda c, p: ratio_of(c.pat, c.shares_outstanding, "Profit / Shares"),
        note="Compare across years only after adjusting for bonus issues and "
             "splits — an unadjusted series misreads a 1:2 bonus as a fall.",
    ),
    Definition(
        "book_value_per_share", "Book Value per Share", MARKET, "x",
        "Shareholders' Equity", "Shares Outstanding", HIGHER,
        lambda c, p: ratio_of(c.total_equity, c.shares_outstanding, "Equity / Shares"),
    ),
    Definition(
        "dividend_payout", "Dividend Payout Ratio", MARKET, "%",
        "Dividend per Share", "Earnings per Share", CONTEXT,
        lambda c, p: _pct(ratio_of(c.dividend_per_share, c.eps, "DPS / EPS")),
    ),
    Definition(
        "retention_ratio", "Retention (Plowback) Ratio", MARKET, "%",
        "1 − Dividend Payout", "—", CONTEXT,
        lambda c, p: _pct(1 - ratio_of(c.dividend_per_share, c.eps, "DPS / EPS")),
        note="What is kept to fund growth. The mirror of payout, not an "
             "independent measure.",
    ),
    Definition(
        "dividend_cover", "Dividend Cover", MARKET, "x",
        "Earnings per Share", "Dividend per Share", HIGHER,
        lambda c, p: ratio_of(c.eps, c.dividend_per_share, "EPS / DPS"),
    ),
    Definition(
        "market_to_book", "Market to Book", MARKET, "x",
        "Market Capitalisation", "Shareholders' Equity", CONTEXT,
        lambda c, p: ratio_of(c.market_cap, c.total_equity, "Market Cap / Equity"),
    ),
)


# =========================================================================
# Trend classification
# =========================================================================


def classify_trend(values: Sequence[Optional[float]], better: str) -> str:
    """Direction of travel across the periods, read against what is good.

    Deliberately blunt: a ratio series over three or five annual periods is
    far too short to fit anything to, and a regression on five points would
    dress up noise as a finding. Counting favourable steps is honest about
    how little the data supports.
    """
    known = [v for v in values if v is not None]
    if len(known) < 2:
        return INDETERMINATE

    scale = sum(abs(v) for v in known) / len(known)
    band = STABLE_BAND * scale

    net = known[-1] - known[0]
    if abs(net) <= band:
        return STABLE

    # Checked before direction, not after: nothing can be "improving" when
    # neither direction is good, so for a context ratio only the fact of
    # movement is reportable.
    if better == CONTEXT:
        return MIXED

    steps = [b - a for a, b in zip(known, known[1:])]
    if better == LOWER:
        steps = [-s for s in steps]

    if all(s > 0 for s in steps):
        return IMPROVING
    if all(s < 0 for s in steps):
        return DETERIORATING
    # Moved, but not in one direction. A ratio that rose then fell back is
    # not improving however its endpoints compare.
    return MIXED


def cagr_pct(first: Optional[float], last: Optional[float], years: float) -> Optional[float]:
    """Compound annual growth, or None where it is not defined.

    A CAGR across a sign change is meaningless — there is no constant rate
    that takes a loss to a profit — so it is withheld rather than computed
    from an absolute value and quietly presented as growth.
    """
    if first is None or last is None or years <= 0:
        return None
    if first <= 0 or last <= 0:
        return None
    return ((last / first) ** (1 / years) - 1) * 100


# =========================================================================
# Analysis
# =========================================================================


def _compute_ratio(definition: Definition, periods: Sequence[Period]) -> Ratio:
    values: list[RatioValue] = []
    for i, period in enumerate(periods):
        prior = periods[i - 1] if i > 0 else None
        try:
            values.append(RatioValue(period.label, round(definition.compute(period, prior), 2)))
        except Unavailable as exc:
            values.append(RatioValue(period.label, None, str(exc)))
        except ZeroDivisionError:
            values.append(RatioValue(period.label, None, "a denominator is zero"))

    known = [v.value for v in values if v.value is not None]
    return Ratio(
        key=definition.key,
        name=definition.name,
        family=definition.family,
        unit=definition.unit,
        numerator=definition.numerator,
        denominator=definition.denominator,
        better=definition.better,
        values=values,
        latest=known[-1] if known else None,
        change=round(known[-1] - known[0], 2) if len(known) >= 2 else None,
        trend=classify_trend([v.value for v in values], definition.better),
        note=definition.note,
    )


LINE_ITEMS: tuple[tuple[str, Callable[[Period], Optional[float]]], ...] = (
    ("Revenue", lambda p: p.revenue),
    ("Gross Profit", lambda p: p.gross_profit),
    ("EBITDA", lambda p: p.ebitda),
    ("Operating Profit (EBIT)", lambda p: p.operating_profit),
    ("Profit Before Tax", lambda p: p.pbt),
    ("Profit After Tax", lambda p: p.pat),
    ("Total Assets", lambda p: p.total_assets),
    ("Shareholders' Equity", lambda p: p.total_equity),
    ("Total Debt", lambda p: p.total_debt),
    ("Inventory", lambda p: p.inventory),
    ("Trade Receivables", lambda p: p.trade_receivables),
    ("Cash Flow from Operations", lambda p: p.cfo),
    ("Free Cash Flow", lambda p: p.free_cash_flow),
)


def _line_trends(periods: Sequence[Period]) -> list[LineTrend]:
    span_years = max(len(periods) - 1, 0)
    trends: list[LineTrend] = []

    for name, extract in LINE_ITEMS:
        values = [extract(p) for p in periods]
        known = [v for v in values if v is not None]
        if not known:
            continue

        first, last = known[0], known[-1]
        change_pct = ((last / first - 1) * 100) if first not in (None, 0) else None
        growth = cagr_pct(first, last, span_years) if span_years else None

        note = ""
        if growth is None and change_pct is not None and span_years:
            note = "CAGR withheld: the series crosses zero, so no constant growth rate describes it."
        trends.append(
            LineTrend(
                name=name,
                values=[None if v is None else round(v, 2) for v in values],
                first=round(first, 2),
                latest=round(last, 2),
                change_pct=None if change_pct is None else round(change_pct, 2),
                cagr_pct=None if growth is None else round(growth, 2),
                note=note,
            )
        )
    return trends


def _dupont(periods: Sequence[Period]) -> list[DuPont]:
    rows: list[DuPont] = []
    for i, period in enumerate(periods):
        prior = periods[i - 1] if i > 0 else None

        margin = turnover = multiplier = roe = None
        note = ""
        try:
            margin = _pct(
                req(period.pat_normalised, "profit") / req(period.revenue, "revenue")
            )
            avg_assets = average(period.total_assets, prior, "total_assets", "total assets")
            avg_equity = average(period.total_equity, prior, "total_equity", "equity")
            turnover = req(period.revenue, "revenue") / avg_assets
            multiplier = avg_assets / avg_equity
            roe = margin * turnover * multiplier / 100 * 100
        except Unavailable as exc:
            note = str(exc)

        if roe is not None:
            rows.append(
                DuPont(
                    period=period.label,
                    net_margin_pct=round(margin, 2),
                    asset_turnover=round(turnover, 3),
                    equity_multiplier=round(multiplier, 3),
                    roe_pct=round(roe, 2),
                )
            )
        else:
            rows.append(DuPont(period.label, None, None, None, None, note))
    return rows


def _flags(periods: Sequence[Period], ratios: Sequence[Ratio]) -> list[Flag]:
    """Findings that need two numbers read together, plus standing caveats.

    Each of the first group is a case where one ratio alone reads fine and
    the pair does not — which is the whole argument for reading ratios as a
    set. The caveats at the end always apply and are stated rather than
    assumed, because both are ways a correct number leads to a wrong
    conclusion.
    """
    found: list[Flag] = []
    latest = periods[-1]
    by_key = {r.key: r for r in ratios}

    def value(key: str) -> Optional[float]:
        ratio = by_key.get(key)
        return ratio.latest if ratio else None

    # Liquidity that is only liquid on paper.
    current, quick = value("current_ratio"), value("quick_ratio")
    if (
        current is not None and quick is not None and current >= 1.5 and quick < 1.0
        and latest.inventory is not None and latest.current_assets
    ):
        share = latest.inventory / latest.current_assets * 100
        found.append(Flag(
            "watch",
            "Comfortable current ratio, thin quick ratio",
            f"Current ratio {current:.2f} looks healthy, but stripping inventory leaves "
            f"{quick:.2f} — inventory is {share:.0f}% of current assets. Short-term cover "
            f"depends on selling stock, which is exactly what a company under pressure "
            f"struggles to do at book value.",
        ))

    # Profit that is not turning into cash.
    conversion = value("cash_conversion")
    if conversion is not None and conversion < 0.7:
        found.append(Flag(
            "risk",
            "Profit is outrunning cash",
            f"Operating cash flow is {conversion:.2f}× profit. Over a single year this can be "
            f"working-capital timing; sustained, it points at earnings that exist on the "
            f"income statement and not in the bank.",
        ))

    # Receivables or inventory growing faster than the business.
    if len(periods) >= 2:
        first, last = periods[0], periods[-1]
        span = max(len(periods) - 1, 1)
        revenue_growth = cagr_pct(first.revenue, last.revenue, span)
        # Each balance outgrowing revenue means something different, so each
        # gets its own reading rather than a shared sentence.
        outgrowing = (
            (
                "Receivables", "trade_receivables",
                "Either credit terms are loosening or the balance is not as collectable as "
                "it looks — and revenue booked but not collected still counts as revenue.",
            ),
            (
                "Inventory", "inventory",
                "Stock is building faster than it is selling. That is a deliberate build "
                "ahead of demand, or it is goods that are not moving and will eventually be "
                "written down.",
            ),
        )
        for label, attribute, reading in outgrowing:
            growth = cagr_pct(getattr(first, attribute), getattr(last, attribute), span)
            if revenue_growth is not None and growth is not None and growth > revenue_growth + 5:
                found.append(Flag(
                    "watch",
                    f"{label} growing faster than revenue",
                    f"{label} compounded at {growth:.1f}% a year against revenue at "
                    f"{revenue_growth:.1f}%. {reading}",
                ))

    # Solvency.
    cover = value("interest_cover")
    if cover is not None and cover < 3:
        found.append(Flag(
            "risk",
            "Thin interest cover",
            f"Operating profit covers finance costs {cover:.2f}×. A downturn in earnings hits "
            f"the ability to service debt before it hits the dividend.",
        ))
    elif cover is not None and cover > UNLEVERED_COVER:
        found.append(Flag(
            "caveat",
            "Effectively unlevered",
            f"Interest cover computes to {cover:,.0f}× because finance costs are negligible. "
            f"Indian issuers in this position disclose debt-equity and coverage as \"not "
            f"relevant\", and reading these two ratios here tells you nothing.",
        ))

    if latest.total_debt is not None and latest.total_equity:
        if latest.total_debt / latest.total_equity < NEGLIGIBLE_DEBT_RATIO:
            found.append(Flag(
                "caveat",
                "Debt is immaterial",
                f"Total debt is under {NEGLIGIBLE_DEBT_RATIO:.0%} of equity, so every leverage "
                f"ratio below is arithmetically true and practically empty.",
            ))

    # Working capital.
    if latest.working_capital is not None and latest.working_capital < 0:
        found.append(Flag(
            "watch",
            "Negative working capital",
            f"Current liabilities exceed current assets by "
            f"{abs(latest.working_capital):,.2f}. For a cash retailer this is strength — "
            f"suppliers fund the business. Elsewhere it is a funding gap. Which one it is "
            f"depends on the industry, not the number.",
        ))

    # Exceptional items large enough to distort the reported bottom line.
    if latest.exceptional_items and latest.pat:
        share = abs(latest.exceptional_items) / abs(latest.pat) * 100
        if share >= 5:
            found.append(Flag(
                "watch",
                "Material exceptional items",
                f"Exceptional items are {share:.1f}% of reported profit. Margins here are "
                f"struck before them; a headline figure taken from elsewhere probably is not, "
                f"so the two will not agree.",
            ))

    # Payout above earnings.
    payout = value("dividend_payout")
    if payout is not None and payout > 100:
        found.append(Flag(
            "watch",
            "Dividend exceeds earnings",
            f"Payout is {payout:.0f}% of earnings — funded from reserves or borrowing rather "
            f"than from the year's profit, which cannot continue indefinitely.",
        ))

    # DuPont crosscheck: leverage doing the work that margin is credited for.
    roe_ratio, margin_ratio = by_key.get("roe"), by_key.get("net_margin")
    equity_ratio = by_key.get("equity_ratio")
    if (
        roe_ratio and margin_ratio and equity_ratio
        and roe_ratio.trend == IMPROVING
        and margin_ratio.trend in (STABLE, DETERIORATING)
        and equity_ratio.trend == DETERIORATING
    ):
        found.append(Flag(
            "watch",
            "Rising ROE without rising margin",
            "Return on equity improved while net margin did not, and the equity share of the "
            "balance sheet fell. The extra return came from leverage rather than from the "
            "business — the same ROE at more risk.",
        ))

    # Standing caveats: true of every ratio table, and both are ways to get
    # the arithmetic right and the conclusion wrong.
    found.append(Flag(
        "caveat",
        "Ratios do not travel across industries",
        "A 2.9 current ratio and a 6× inventory turnover mean different things in FMCG, "
        "banking, and construction. Read every figure here against the same company's "
        "history and its own sector's peers, never against a general rule of thumb.",
    ))
    found.append(Flag(
        "caveat",
        "Accounting policy moves ratios without the business moving",
        "Depreciation method, inventory valuation, lease treatment, and revenue recognition "
        "all shift these figures. Two companies performing identically can report different "
        "ratios, and one company can report a break in its own series from a standard "
        "change rather than a change in trade.",
    ))
    return found


def analyse(
    company: str,
    periods: Sequence[Period],
    *,
    keys: Optional[Sequence[str]] = None,
) -> FundamentalAnalysis:
    """Every computable ratio, trend, and flag for a series of periods.

    Periods must be ordered oldest first: the average-balance ratios read
    the previous period as their opening balance, so the order is load
    bearing rather than cosmetic.
    """
    if not periods:
        raise ValueError("at least one period is required")

    wanted = DEFINITIONS if keys is None else tuple(d for d in DEFINITIONS if d.key in set(keys))
    ratios = [_compute_ratio(d, periods) for d in wanted]
    # Keep the six families in a fixed reading order regardless of the order
    # definitions happen to be declared in.
    ratios.sort(key=lambda r: FAMILY_ORDER.index(r.family) if r.family in FAMILY_ORDER else 99)

    computed = sum(1 for r in ratios if r.latest is not None)
    return FundamentalAnalysis(
        company=company,
        periods=[p.label for p in periods],
        ratios=ratios,
        line_trends=_line_trends(periods),
        dupont=_dupont(periods),
        flags=_flags(periods, ratios),
        note=(
            f"{computed} of {len(ratios)} ratios computed from {len(periods)} "
            f"period{'s' if len(periods) != 1 else ''}. Ratios needing an opening balance are "
            f"unavailable for the earliest period by definition, not by omission."
        ),
    )
