"""Capital gains tax on Indian equity — the cost that dwarfs the others.

This codebase models a ₹15.34 DP charge to the paisa. For anyone holding for
days or months rather than minutes, that precision is aimed at the wrong
number: on a ₹5,000 gain, short-term tax takes ₹1,000 where the entire
trading cost stack took a few hundred. Ignoring it while agonising over
brokerage is a rounding error being audited while the elephant walks past.

Rates (verified against Budget 2026, unchanged for FY 2026-27):

    Short-term (held ≤ 12 months)   20%    §111A
    Long-term  (held > 12 months)   12.5%  §112A, above ₹1.25 lakh a year

**The twelve-month cliff is the actionable part.** Selling at day 360 versus
day 370 changes the rate on the whole gain from 20% to 12.5%, and hands you a
₹1.25 lakh annual exemption you otherwise never touch. That is a 7.5-point
swing available for the price of waiting a fortnight, and it is invisible
unless something counts the days for you. `days_to_long_term()` does.

**Loss set-off follows the actual rules**, which are asymmetric and routinely
got wrong: a short-term *loss* may be set against either kind of gain, but a
long-term loss may only be set against long-term gains. Netting everything
together — the intuitive thing — understates tax whenever long-term losses
exist alongside short-term gains.

Scope: listed equity with STT paid, which is what this app deals in. It is a
planning aid, not a tax return — no carry-forward from prior years, no
surcharge or cess, no set-off against other heads of income.
"""

from __future__ import annotations

from datetime import date
from typing import Iterable, Literal, Optional, Sequence

from pydantic import BaseModel

#: Equity held beyond twelve months is long-term. Calendar months, so the
#: exact boundary shifts with the entry date rather than sitting at 365 days.
LONG_TERM_MONTHS = 12
STCG_RATE = 0.20
LTCG_RATE = 0.125
#: Annual exemption on long-term gains, applied once per financial year.
LTCG_ANNUAL_EXEMPTION = 125_000.0

Term = Literal["short_term", "long_term"]


class TaxLot(BaseModel):
    """A closed trade, reduced to what the tax computation needs."""

    symbol: str
    entry_date: date
    exit_date: date
    gain: float
    term: Term


class TaxSummary(BaseModel):
    financial_year: str

    short_term_gain: float
    long_term_gain: float

    #: Short-term losses may offset long-term gains; the reverse is not
    #: allowed. Both are reported so the asymmetry is visible.
    stcl_set_off_against_ltcg: float
    unusable_long_term_loss: float

    taxable_short_term: float
    taxable_long_term: float
    ltcg_exemption_used: float

    stcg_tax: float
    ltcg_tax: float
    total_tax: float

    net_gain_before_tax: float
    net_gain_after_tax: float
    effective_rate_pct: Optional[float]
    note: str


class HoldingTaxView(BaseModel):
    """Where an *open* position sits relative to the twelve-month cliff."""

    symbol: str
    entry_date: date
    days_held: int
    days_to_long_term: int
    term_if_sold_today: Term
    unrealised_gain: Optional[float] = None
    tax_if_sold_today: Optional[float] = None
    tax_if_held_to_long_term: Optional[float] = None
    saving_by_waiting: Optional[float] = None
    note: str


def long_term_from(entry_date: date) -> date:
    """First date on which a holding bought on `entry_date` is long-term.

    Calendar months, not 365 days: the rule is "held for more than twelve
    months", so a 29 February entry and a leap year both behave the way the
    calendar says rather than the way arithmetic on days would.
    """
    year = entry_date.year + (entry_date.month + LONG_TERM_MONTHS - 1) // 12
    month = (entry_date.month + LONG_TERM_MONTHS - 1) % 12 + 1
    day = entry_date.day
    while True:
        try:
            anniversary = date(year, month, day)
            break
        except ValueError:
            day -= 1  # 29 Feb -> 28 Feb in a non-leap year
    # "More than" twelve months, so the day after the anniversary.
    return date.fromordinal(anniversary.toordinal() + 1)


def classify(entry_date: date, exit_date: date) -> Term:
    return "long_term" if exit_date >= long_term_from(entry_date) else "short_term"


def days_to_long_term(entry_date: date, as_of: Optional[date] = None) -> int:
    """Days remaining until the holding qualifies as long-term. 0 if already."""
    as_of = as_of or date.today()
    remaining = long_term_from(entry_date).toordinal() - as_of.toordinal()
    return max(0, remaining)


def financial_year(day: date) -> str:
    """Indian financial year label — April to March."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{str(start + 1)[-2:]}"


def _tax_on(short_term: float, long_term: float) -> tuple[float, float, float, float, float, float]:
    """Apply set-off rules and the LTCG exemption. Returns the components."""
    stcl_offset = 0.0
    unusable_ltcl = 0.0

    if short_term < 0:
        # A short-term loss may be set against long-term gains.
        if long_term > 0:
            stcl_offset = min(-short_term, long_term)
            long_term -= stcl_offset
            short_term += stcl_offset
    if long_term < 0:
        # A long-term loss may NOT be set against short-term gains. Netting
        # them — the intuitive move — would understate the tax due.
        unusable_ltcl = -long_term
        long_term = 0.0

    taxable_short = max(0.0, short_term)
    exemption_used = min(LTCG_ANNUAL_EXEMPTION, max(0.0, long_term))
    taxable_long = max(0.0, long_term - exemption_used)

    return (
        taxable_short,
        taxable_long,
        exemption_used,
        stcl_offset,
        unusable_ltcl,
        0.0,
    )


def summarise(
    lots: Sequence[TaxLot], year: Optional[str] = None
) -> TaxSummary:
    """Tax on a set of closed trades, grouped into one financial year."""
    if year is None:
        year = financial_year(lots[-1].exit_date) if lots else financial_year(date.today())

    in_year = [lot for lot in lots if financial_year(lot.exit_date) == year]
    short_term = sum(lot.gain for lot in in_year if lot.term == "short_term")
    long_term = sum(lot.gain for lot in in_year if lot.term == "long_term")

    (
        taxable_short,
        taxable_long,
        exemption_used,
        stcl_offset,
        unusable_ltcl,
        _,
    ) = _tax_on(short_term, long_term)

    stcg_tax = round(taxable_short * STCG_RATE, 2)
    ltcg_tax = round(taxable_long * LTCG_RATE, 2)
    total_tax = round(stcg_tax + ltcg_tax, 2)
    gross = short_term + long_term

    if not in_year:
        note = f"No closed trades in FY {year}."
    elif total_tax == 0 and gross > 0:
        note = (
            f"No tax due in FY {year} — gains fall inside the ₹"
            f"{LTCG_ANNUAL_EXEMPTION:,.0f} long-term exemption."
        )
    elif gross <= 0:
        note = (
            f"FY {year} closed at a loss; nothing to pay. "
            "Losses can be carried forward for eight years."
        )
    else:
        note = (
            f"FY {year}: ₹{total_tax:,.0f} on ₹{gross:,.0f} of gains "
            f"({total_tax / gross * 100:.1f}% effective)."
        )
    if unusable_ltcl:
        note += (
            f" ₹{unusable_ltcl:,.0f} of long-term losses cannot offset short-term "
            "gains and carries forward instead."
        )

    return TaxSummary(
        financial_year=year,
        short_term_gain=round(short_term, 2),
        long_term_gain=round(long_term, 2),
        stcl_set_off_against_ltcg=round(stcl_offset, 2),
        unusable_long_term_loss=round(unusable_ltcl, 2),
        taxable_short_term=round(taxable_short, 2),
        taxable_long_term=round(taxable_long, 2),
        ltcg_exemption_used=round(exemption_used, 2),
        stcg_tax=stcg_tax,
        ltcg_tax=ltcg_tax,
        total_tax=total_tax,
        net_gain_before_tax=round(gross, 2),
        net_gain_after_tax=round(gross - total_tax, 2),
        effective_rate_pct=round(total_tax / gross * 100, 2) if gross > 0 else None,
        note=note,
    )


def holding_view(
    symbol: str,
    entry_date: date,
    unrealised_gain: Optional[float] = None,
    as_of: Optional[date] = None,
) -> HoldingTaxView:
    """What the twelve-month cliff is worth on an open position."""
    as_of = as_of or date.today()
    remaining = days_to_long_term(entry_date, as_of)
    term: Term = "long_term" if remaining == 0 else "short_term"
    days_held = (as_of - entry_date).days

    tax_now = tax_later = saving = None
    if unrealised_gain is not None and unrealised_gain > 0:
        # Marginal view: what this one position adds, ignoring the annual
        # exemption, which is a portfolio-level allowance and would make a
        # per-holding number misleading.
        tax_now = round(unrealised_gain * (STCG_RATE if term == "short_term" else LTCG_RATE), 2)
        tax_later = round(unrealised_gain * LTCG_RATE, 2)
        saving = round(tax_now - tax_later, 2)

    if remaining == 0:
        note = f"Held past twelve months — gains are taxed at {LTCG_RATE * 100:.1f}%."
    elif saving:
        note = (
            f"{remaining} day(s) from long-term. Waiting drops the rate from "
            f"{STCG_RATE * 100:.0f}% to {LTCG_RATE * 100:.1f}% — worth about "
            f"₹{saving:,.0f} at the current gain."
        )
    else:
        note = f"{remaining} day(s) from long-term treatment."

    return HoldingTaxView(
        symbol=symbol,
        entry_date=entry_date,
        days_held=days_held,
        days_to_long_term=remaining,
        term_if_sold_today=term,
        unrealised_gain=unrealised_gain,
        tax_if_sold_today=tax_now,
        tax_if_held_to_long_term=tax_later,
        saving_by_waiting=saving,
        note=note,
    )


def lots_from_trades(trades: Iterable) -> list[TaxLot]:
    """Adapt scorecard `ClosedTrade`s into tax lots."""
    return [
        TaxLot(
            symbol=t.symbol,
            entry_date=t.entry_date,
            exit_date=t.exit_date,
            gain=t.net_pnl,
            term=classify(t.entry_date, t.exit_date),
        )
        for t in trades
    ]
