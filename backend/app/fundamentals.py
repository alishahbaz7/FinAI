"""Company fundamentals — valuation, returns and growth.

The technical side of this app answers "what is the price doing". This
answers "what is the business doing", which is the half that matters for a
holding period measured in months.

**Ratios are computed here, not fetched.** `yfinance` supplies market cap,
P/E and book value directly but leaves ROE empty and has no concept of ROCE,
so those are derived from the statements. Deriving them has a second benefit:
every ratio can state its own formula, and a number you can trace is a number
you can argue with.

**Expect small differences against Screener.in and similar.** They are
methodology, not error. Return ratios are computed here on the *average* of
opening and closing capital, because a business that raised equity in
February did not have that capital working all year — using the closing
balance alone understates the return. Screener's figures for C.E. Info
Systems (ROE 12.0%, ROCE 19.1%) sit near ours for the same reason two honest
analysts differ. Each ratio carries a `basis` string saying exactly what went
into it.

Deliberately **not** scraped from Screener: it has no public API, and the
roadmap's stated route for anything deeper is their per-company Excel export
through the existing `.xlsx` import path.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

from pydantic import BaseModel

#: Statement row labels vary by company and filing; the first match wins.
EBIT_ROWS = ("EBIT", "Operating Income", "Total Operating Income As Reported")
NET_INCOME_ROWS = ("Net Income", "Net Income Common Stockholders")
EQUITY_ROWS = ("Stockholders Equity", "Total Equity Gross Minority Interest", "Common Stock Equity")
ASSET_ROWS = ("Total Assets",)
CURRENT_LIABILITY_ROWS = ("Current Liabilities", "Total Current Liabilities")
SHARE_CAPITAL_ROWS = ("Common Stock", "Capital Stock")


class Metric(BaseModel):
    label: str
    value: Optional[float] = None
    #: "currency" | "percent" | "ratio" | "number"
    unit: str = "number"
    #: What produced the number, so it can be checked rather than believed.
    basis: Optional[str] = None


class Fundamentals(BaseModel):
    symbol: str
    name: Optional[str] = None
    sector: Optional[str] = None
    industry: Optional[str] = None
    website: Optional[str] = None
    summary: Optional[str] = None
    fiscal_period: Optional[str] = None

    valuation: list[Metric] = []
    returns: list[Metric] = []
    growth: list[Metric] = []
    #: Set when the provider returned nothing usable, so the UI can say so
    #: rather than rendering a grid of dashes.
    note: Optional[str] = None


def _row(frame: Any, column: Any, names: tuple[str, ...]) -> Optional[float]:
    """First matching row from a statement, or None."""
    if frame is None or getattr(frame, "empty", True):
        return None
    for name in names:
        for index in frame.index:
            if str(index).strip() == name:
                try:
                    value = frame.loc[index, column]
                    return None if value is None else float(value)
                except (KeyError, TypeError, ValueError):
                    continue
    return None


def _average(current: Optional[float], previous: Optional[float]) -> Optional[float]:
    """Mean of opening and closing balance, falling back to whichever exists.

    Capital raised late in the year was not working all year; averaging is
    the standard correction and is why these figures differ slightly from
    sources that use the closing balance.
    """
    if current is None:
        return previous
    if previous is None:
        return current
    return (current + previous) / 2


def _pct(numerator: Optional[float], denominator: Optional[float]) -> Optional[float]:
    if numerator is None or not denominator:
        return None
    return round(numerator / denominator * 100, 2)


def _yfinance_source(symbol: str) -> dict[str, Any]:
    import yfinance as yf

    ticker = yf.Ticker(symbol)
    return {
        "info": ticker.info or {},
        "financials": ticker.financials,
        "balance_sheet": ticker.balance_sheet,
    }


def build(symbol: str, source: Optional[Callable[[str], dict[str, Any]]] = None) -> Fundamentals:
    symbol = symbol.upper()
    fetch = source or _yfinance_source
    data = fetch(symbol)
    info: dict[str, Any] = data.get("info") or {}
    financials = data.get("financials")
    balance = data.get("balance_sheet")

    if not info:
        return Fundamentals(
            symbol=symbol,
            note="No fundamentals available for this symbol — indices and ETFs have none.",
        )

    # Statement columns run newest-first. A pandas Index cannot be truth-
    # tested, so `or []` on it raises rather than defaulting.
    def _columns(frame: Any) -> list[Any]:
        columns = getattr(frame, "columns", None)
        return [] if columns is None else list(columns)

    fin_cols = _columns(financials)
    bs_cols = _columns(balance)
    fin_now = fin_cols[0] if fin_cols else None
    bs_now = bs_cols[0] if bs_cols else None
    bs_prev = bs_cols[1] if len(bs_cols) > 1 else None

    ebit = _row(financials, fin_now, EBIT_ROWS) if fin_now is not None else None
    net_income = _row(financials, fin_now, NET_INCOME_ROWS) if fin_now is not None else None

    equity_now = _row(balance, bs_now, EQUITY_ROWS) if bs_now is not None else None
    equity_prev = _row(balance, bs_prev, EQUITY_ROWS) if bs_prev is not None else None
    assets_now = _row(balance, bs_now, ASSET_ROWS) if bs_now is not None else None
    assets_prev = _row(balance, bs_prev, ASSET_ROWS) if bs_prev is not None else None
    curr_liab_now = _row(balance, bs_now, CURRENT_LIABILITY_ROWS) if bs_now is not None else None
    curr_liab_prev = _row(balance, bs_prev, CURRENT_LIABILITY_ROWS) if bs_prev is not None else None

    avg_equity = _average(equity_now, equity_prev)
    capital_now = (assets_now - curr_liab_now) if assets_now and curr_liab_now else None
    capital_prev = (assets_prev - curr_liab_prev) if assets_prev and curr_liab_prev else None
    avg_capital = _average(capital_now, capital_prev)

    roe = _pct(net_income, avg_equity)
    roce = _pct(ebit, avg_capital)

    # Face value is not published directly; share capital divided by shares
    # outstanding recovers it. Rounded to the usual denominations because the
    # division lands slightly off on rounded inputs.
    share_capital = _row(balance, bs_now, SHARE_CAPITAL_ROWS) if bs_now is not None else None
    shares = info.get("sharesOutstanding")
    face_value = None
    if share_capital and shares:
        raw = share_capital / shares
        for candidate in (1.0, 2.0, 5.0, 10.0):
            if abs(raw - candidate) / candidate < 0.15:
                face_value = candidate
                break
        face_value = face_value or round(raw, 2)

    crore = 10_000_000
    market_cap = info.get("marketCap")
    dividend_yield = info.get("dividendYield")

    valuation = [
        Metric(
            label="Market Cap",
            value=round(market_cap / crore, 0) if market_cap else None,
            unit="crore",
            basis="Shares outstanding × price",
        ),
        Metric(label="Current Price", value=info.get("currentPrice") or info.get("previousClose"), unit="currency"),
        Metric(label="Stock P/E", value=info.get("trailingPE"), unit="ratio", basis="Price ÷ trailing 12-month EPS"),
        Metric(label="Book Value", value=info.get("bookValue"), unit="currency", basis="Net assets ÷ shares"),
        Metric(label="Price / Book", value=info.get("priceToBook"), unit="ratio"),
        Metric(
            label="Dividend Yield",
            # yfinance reports this already in percent for Indian tickers.
            value=round(dividend_yield, 2) if dividend_yield is not None else None,
            unit="percent",
        ),
        Metric(label="Face Value", value=face_value, unit="currency", basis="Share capital ÷ shares outstanding"),
        Metric(label="52-week High", value=info.get("fiftyTwoWeekHigh"), unit="currency"),
        Metric(label="52-week Low", value=info.get("fiftyTwoWeekLow"), unit="currency"),
    ]

    returns = [
        Metric(label="ROCE", value=roce, unit="percent", basis="EBIT ÷ average capital employed (assets − current liabilities)"),
        Metric(label="ROE", value=roe, unit="percent", basis="Net income ÷ average shareholders' equity"),
        Metric(
            label="Debt / Equity",
            # yfinance reports this as a percentage for some tickers and a
            # plain ratio for others; anything above 5 is certainly a percent.
            value=round(info.get("debtToEquity") / 100, 2)
            if isinstance(info.get("debtToEquity"), (int, float)) and info.get("debtToEquity", 0) > 5
            else info.get("debtToEquity"),
            unit="ratio",
        ),
        Metric(label="Profit Margin", value=_pct(info.get("profitMargins"), 1), unit="percent"),
        Metric(label="EPS (TTM)", value=info.get("trailingEps"), unit="currency"),
    ]

    growth = [
        Metric(label="Revenue Growth", value=_pct(info.get("revenueGrowth"), 1), unit="percent", basis="Year on year"),
        Metric(label="Earnings Growth", value=_pct(info.get("earningsGrowth"), 1), unit="percent", basis="Year on year"),
        Metric(label="Revenue (TTM)", value=round(info["totalRevenue"] / crore, 0) if info.get("totalRevenue") else None, unit="crore"),
        Metric(label="Forward P/E", value=info.get("forwardPE"), unit="ratio", basis="Price ÷ forecast EPS"),
    ]

    return Fundamentals(
        symbol=symbol,
        name=info.get("longName") or info.get("shortName"),
        sector=info.get("sector"),
        industry=info.get("industry"),
        website=info.get("website"),
        summary=info.get("longBusinessSummary"),
        fiscal_period=str(fin_now)[:10] if fin_now is not None else None,
        valuation=valuation,
        returns=returns,
        growth=growth,
        note=None
        if any(m.value is not None for m in valuation)
        else "No fundamentals available for this symbol.",
    )
