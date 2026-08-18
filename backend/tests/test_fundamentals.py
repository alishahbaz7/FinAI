"""Ratio engine tests, checked against published figures where possible.

The centrepiece is ITC Limited's FY24 standalone results, entered from its
Report and Accounts 2024 and asserted against the ratios ITC discloses in
that same document. Same principle as the Wilder RSI test in
test_indicators.py: an implementation checked against an outside reference
is checked, and one checked against itself is not.

That reference also proves out the parts most easily got wrong — average
rather than closing denominators, profit before exceptional items, and the
gross-revenue turnover base — because getting any of them wrong makes the
figures miss ITC's by a visible margin rather than a rounding error.

The Lemonade Stand case is the course's own teaching model, kept because it
carries the lesson a real company's numbers bury: the competitor earns a
*better* gross margin and a *worse* net margin, so which margin you look at
decides who you think is winning.
"""

import pytest

from app.fundamentals import (
    CONTEXT,
    DETERIORATING,
    HIGHER,
    IMPROVING,
    INDETERMINATE,
    LOWER,
    MIXED,
    STABLE,
    Period,
    Unavailable,
    analyse,
    cagr_pct,
    classify_trend,
)

# =========================================================================
# ITC Limited FY23 / FY24 standalone — Report and Accounts 2024, ₹ crores
#
# Income statement lines from the Standalone Statement of Profit and Loss;
# balance sheet lines from the Standalone Balance Sheet (page 164 of that
# document). Borrowings, lease liabilities, trade payables, and cash each
# combine their current and non-current halves.
# =========================================================================

ITC_FY23 = Period(
    label="FY23",
    revenue=70251.28,          # revenue from operations
    gross_revenue=69480.89,    # gross revenue from sale of products & services
    other_income=2437.61,
    cogs=33088.19,             # materials + purchases + inventory change + excise
    employee_cost=3569.46,
    other_expenses=9649.16,
    depreciation=1662.73,
    finance_cost=41.81,
    exceptional_items=72.87,
    tax_expense=5997.10,
    net_profit=18753.31,
    current_assets=35203.44,
    current_liabilities=12415.62,
    inventory=10593.90,
    trade_receivables=2321.33,
    trade_payables=4351.26,    # 137.50 micro + 4213.76 other
    cash=3831.26,              # 206.88 equivalents + 3624.38 other bank balances
    total_assets=82261.74,
    total_equity=67593.80,
    borrowings=4.54,           # 3.28 non-current + 1.26 current
    lease_liabilities=320.13,  # 273.59 non-current + 46.54 current
)

ITC_FY24 = Period(
    label="FY24",
    revenue=70105.29,
    gross_revenue=69446.20,
    other_income=3538.28,
    cogs=31646.58,
    employee_cost=3732.23,
    other_expenses=10247.87,
    depreciation=1647.82,
    finance_cost=45.73,
    exceptional_items=-7.57,
    tax_expense=5893.80,
    net_profit=20421.97,
    current_assets=36070.67,
    current_liabilities=12415.61,
    inventory=12631.51,
    trade_receivables=3311.45,
    trade_payables=4489.55,    # 206.85 micro + 4282.70 other
    cash=6217.69,              # 197.63 equivalents + 6020.06 other bank balances
    total_assets=87327.60,
    total_equity=72233.30,
    borrowings=3.28,           # 1.76 non-current + 1.52 current
    lease_liabilities=308.69,  # 261.95 non-current + 46.74 current
)

ITC = [ITC_FY23, ITC_FY24]


def latest_of(result, key: str):
    return next(r for r in result.ratios if r.key == key).latest


def ratio(result, key: str):
    return next(r for r in result.ratios if r.key == key)


# =========================================================================
# The statement cascade
# =========================================================================


def test_the_income_statement_cascade_reconciles_to_itcs_reported_figures():
    """Revenue down to PAT, against the figures ITC reports itself.

    EBITDA and PBT appear in ITC's own Ten Years at a Glance (24479 and
    26323 before exceptional items for FY24), and PBT after exceptional
    items and PAT appear on the face of the statement. Every step of the
    derivation lands on a published number, which is what makes the ratios
    built on them trustworthy.
    """
    assert ITC_FY24.gross_profit == pytest.approx(38458.71, abs=0.01)
    assert ITC_FY24.ebitda == pytest.approx(24478.61, abs=0.01)        # reported 24479
    assert ITC_FY24.operating_profit == pytest.approx(22830.79, abs=0.01)
    assert ITC_FY24.pbt == pytest.approx(26315.77, abs=0.01)            # reported 26315.77
    assert ITC_FY24.pat == pytest.approx(20421.97, abs=0.01)            # reported 20421.97

    # Before exceptional items: the base Schedule III strikes returns on.
    assert ITC_FY24.pat_normalised == pytest.approx(20429.54, abs=0.01)

    # FY23 reconciles the same way: 23944 EBITDA and 24677 PBT before
    # exceptional items, both as reported.
    assert ITC_FY23.ebitda == pytest.approx(23944.47, abs=0.01)
    assert ITC_FY23.pbt - ITC_FY23.exceptional_items == pytest.approx(24677.54, abs=0.01)


def test_a_missing_component_makes_the_total_unknown_rather_than_smaller():
    # Dropping other_expenses must not quietly produce a larger EBITDA.
    partial = Period(label="FY24", revenue=100.0, cogs=60.0, employee_cost=10.0)
    assert partial.gross_profit == pytest.approx(40.0)
    assert partial.ebitda is None
    assert partial.operating_profit is None


def test_total_debt_includes_lease_liabilities():
    # Ind AS 116 put operating leases on the balance sheet from FY20; a debt
    # figure that omits them is not comparable across that boundary.
    assert ITC_FY24.total_debt == pytest.approx(311.97, abs=0.01)


# =========================================================================
# Ratios validated against ITC's own disclosures
# =========================================================================


def test_current_ratio_matches_itcs_disclosed_291():
    result = analyse("ITC Limited", ITC)
    assert latest_of(result, "current_ratio") == pytest.approx(2.91, abs=0.01)


def test_return_on_equity_matches_itcs_disclosed_2922_percent():
    """Right only if profit is taken before exceptional items *and* equity
    is averaged across the year. Closing equity gives 28.28%, and reported
    profit gives 29.21% — both visibly wrong against the disclosure."""
    result = analyse("ITC Limited", ITC)
    assert latest_of(result, "roe") == pytest.approx(29.22, abs=0.02)


def test_inventory_turnover_matches_itcs_disclosed_598():
    """The Indian basis: gross revenue over *average* inventory.

    Closing inventory would give 5.50 and the P&L's revenue-from-operations
    line 6.04 — so this single assertion pins down both departures from the
    textbook formula at once.
    """
    result = analyse("ITC Limited", ITC)
    assert latest_of(result, "inventory_turnover") == pytest.approx(5.98, abs=0.01)


def test_the_cogs_based_inventory_turnover_is_reported_separately():
    # Same inventory, different numerator, genuinely different number — the
    # reason both are computed instead of one being chosen silently.
    result = analyse("ITC Limited", ITC)
    indian = latest_of(result, "inventory_turnover")
    international = latest_of(result, "inventory_turnover_cogs")
    assert international == pytest.approx(2.73, abs=0.01)
    assert indian > international * 2


def test_receivables_turnover_matches_itcs_disclosed_2466():
    result = analyse("ITC Limited", ITC)
    assert latest_of(result, "receivables_turnover") == pytest.approx(24.66, abs=0.01)


def test_net_capital_turnover_matches_itcs_disclosed_294():
    result = analyse("ITC Limited", ITC)
    assert latest_of(result, "net_capital_turnover") == pytest.approx(2.94, abs=0.01)


def test_net_margin_differs_from_itcs_disclosed_figure_by_its_denominator():
    """ITC discloses a 29.42% net profit ratio; this engine computes 29.14%.

    Both are correct and they are not the same ratio. ITC divides by gross
    revenue from the sale of products and services; the cascade here divides
    every margin by revenue from operations so that gross, EBITDA,
    operating, and net margins nest against one denominator. The ~1% gap
    between the two revenue lines is the whole difference, and it is exactly
    the hazard the numerator/denominator labels exist to expose.
    """
    result = analyse("ITC Limited", ITC)
    net_margin = ratio(result, "net_margin")
    assert net_margin.latest == pytest.approx(29.14, abs=0.02)

    # ITC's own basis, reconstructed from the same period.
    on_gross_revenue = ITC_FY24.pat_normalised / ITC_FY24.gross_revenue * 100
    assert on_gross_revenue == pytest.approx(29.42, abs=0.02)

    assert "before exceptional items" in net_margin.numerator


def test_operating_margin_excludes_other_income_unlike_itcs_disclosure():
    """ITC discloses "Operating Profit Margin" of 38.0% for FY24, which
    includes its treasury income. Struck on operations alone the figure is
    32.6% — and for a company earning ₹3,538 crores of other income, the
    difference is the point rather than a quibble."""
    result = analyse("ITC Limited", ITC)
    assert latest_of(result, "operating_margin") == pytest.approx(32.57, abs=0.02)

    with_other_income = (
        (ITC_FY24.operating_profit + ITC_FY24.other_income) / ITC_FY24.gross_revenue * 100
    )
    assert with_other_income == pytest.approx(37.97, abs=0.05)


# =========================================================================
# Unavailability
# =========================================================================


def test_average_denominator_ratios_are_unavailable_for_the_earliest_period():
    result = analyse("ITC Limited", ITC)
    roe = ratio(result, "roe")

    first, second = roe.values
    assert first.period == "FY23"
    assert first.value is None
    assert "prior period" in first.reason
    assert second.value is not None


def test_a_missing_input_reports_which_one_rather_than_a_zero():
    result = analyse("Partial Co", [Period(label="FY24", revenue=100.0)])
    cover = ratio(result, "interest_cover")
    assert cover.latest is None
    assert cover.values[0].reason is not None
    assert "not reported" in cover.values[0].reason


def test_a_zero_denominator_is_reported_as_such():
    result = analyse(
        "Zero Co",
        [Period(label="FY24", revenue=100.0, current_assets=50.0, current_liabilities=0.0)],
    )
    assert "is zero" in ratio(result, "current_ratio").values[0].reason


def test_valuation_ratios_are_unavailable_without_a_price():
    result = analyse("ITC Limited", ITC)
    assert latest_of(result, "pe") is None
    assert latest_of(result, "ev_ebitda") is None


def test_valuation_ratios_appear_once_price_and_share_count_are_supplied():
    priced = Period(
        **{
            **{k: v for k, v in ITC_FY24.__dict__.items()},
            "shares_outstanding": 1248.47,   # crores of shares, matching ₹-crore units
            "price": 430.0,
            "dividend_per_share": 13.75,
        }
    )
    result = analyse("ITC Limited", [ITC_FY23, priced])

    # EPS = 20421.97 / 1248.47 = 16.36, against ITC's reported 16.39 on a
    # weighted-average share count rather than the closing one.
    assert latest_of(result, "eps") == pytest.approx(16.36, abs=0.02)
    assert latest_of(result, "pe") == pytest.approx(430.0 / 16.36, abs=0.05)
    assert latest_of(result, "dividend_yield") == pytest.approx(3.20, abs=0.02)
    assert latest_of(result, "dividend_payout") == pytest.approx(84.05, abs=0.1)


def test_analyse_rejects_an_empty_period_list():
    with pytest.raises(ValueError):
        analyse("Nobody", [])


def test_analyse_can_be_narrowed_to_specific_ratios():
    result = analyse("ITC Limited", ITC, keys=["current_ratio", "roe"])
    assert {r.key for r in result.ratios} == {"current_ratio", "roe"}


def test_the_note_distinguishes_definitionally_absent_from_missing():
    result = analyse("ITC Limited", ITC)
    assert "not by omission" in result.note


# =========================================================================
# The Lemonade Stand — Session-2-1.xlsx
# =========================================================================

OURS = Period(
    label="2024",
    revenue=500.0,           # 20 cups x 25
    cogs=300.0,
    other_expenses=100.0,    # operating expenses
    employee_cost=0.0,
    depreciation=0.0,
    finance_cost=50.0,
    tax_expense=10.0,        # 20% of 50
    current_assets=270.0,    # 100 receivables + 50 inventory + 100 cash + 20 prepaid
    current_liabilities=170.0,  # 100 payables + 50 short-term loans + 20 accrued
    inventory=50.0,
    cash=100.0,
    trade_receivables=100.0,
    cfo=2000.0,
    cfi=-4000.0,
    cff=3000.0,
)

COMPETITOR = Period(
    label="2024",
    revenue=200.0,
    cogs=100.0,
    other_expenses=70.0,
    employee_cost=0.0,
    depreciation=0.0,
    finance_cost=20.0,
    tax_expense=2.0,
)


def test_the_lemonade_stand_walks_down_to_the_workbooks_own_numbers():
    assert OURS.gross_profit == pytest.approx(200.0)
    assert OURS.operating_profit == pytest.approx(100.0)
    assert OURS.pbt == pytest.approx(50.0)
    assert OURS.pat == pytest.approx(40.0)


def test_the_better_gross_margin_belongs_to_the_worse_business():
    """The teaching point of the workbook, as a test.

    The competitor converts revenue to gross profit more efficiently and
    still ends up with half the net margin, because interest eats what the
    gross margin earned. Reading either margin alone gets the ranking
    backwards — which is why the engine reports the whole cascade.
    """
    ours = analyse("Our Stand", [OURS])
    theirs = analyse("Competitor", [COMPETITOR])

    assert latest_of(theirs, "gross_margin") == pytest.approx(50.0)
    assert latest_of(ours, "gross_margin") == pytest.approx(40.0)
    assert latest_of(theirs, "gross_margin") > latest_of(ours, "gross_margin")

    assert latest_of(ours, "operating_margin") == pytest.approx(20.0)
    assert latest_of(theirs, "operating_margin") == pytest.approx(15.0)

    assert latest_of(ours, "net_margin") == pytest.approx(8.0)
    assert latest_of(theirs, "net_margin") == pytest.approx(4.0)
    assert latest_of(ours, "net_margin") > latest_of(theirs, "net_margin")


def test_the_lemonade_stands_liquidity_ratios_match_the_workbook():
    result = analyse("Our Stand", [OURS])
    assert latest_of(result, "current_ratio") == pytest.approx(1.59, abs=0.01)
    assert latest_of(result, "quick_ratio") == pytest.approx(1.29, abs=0.01)


def test_the_cash_flow_roll_forward_holds():
    # 1000 opening + 2000 CFO − 4000 CFI + 3000 CFF = 2000 closing.
    change = OURS.cfo + OURS.cfi + OURS.cff
    assert change == pytest.approx(1000.0)
    assert 1000.0 + change == pytest.approx(2000.0)


# =========================================================================
# Trends
# =========================================================================


def test_a_consistently_rising_ratio_is_improving_when_higher_is_better():
    assert classify_trend([10.0, 12.0, 14.0, 16.0], HIGHER) == IMPROVING
    assert classify_trend([10.0, 12.0, 14.0, 16.0], LOWER) == DETERIORATING


def test_a_flat_ratio_is_stable_within_the_noise_band():
    assert classify_trend([10.0, 10.1, 10.05, 10.02], HIGHER) == STABLE


def test_a_ratio_with_no_good_direction_is_only_described_as_moved():
    # Days payable outstanding rising is neither good nor bad on its own.
    assert classify_trend([30.0, 45.0, 60.0], CONTEXT) == MIXED


def test_fewer_than_two_values_is_no_trend_rather_than_a_flat_one():
    # "stable" would assert steadiness the data cannot support, and a ratio
    # that could not be computed at all would read as reassuring.
    assert classify_trend([None, 12.0], HIGHER) == INDETERMINATE
    assert classify_trend([None, None], HIGHER) == INDETERMINATE


def test_line_trends_carry_a_cagr_over_the_span():
    revenue = [
        Period(label=f"FY2{i}", revenue=r)
        for i, r in enumerate([100.0, 110.0, 121.0])
    ]
    trend = next(t for t in analyse("Grower", revenue).line_trends if t.name == "Revenue")
    assert trend.cagr_pct == pytest.approx(10.0, abs=0.01)
    assert trend.change_pct == pytest.approx(21.0, abs=0.01)


def test_cagr_is_withheld_across_a_sign_change():
    # No constant growth rate takes a loss to a profit, so reporting one
    # would be inventing a number.
    assert cagr_pct(-50.0, 100.0, 3) is None
    assert cagr_pct(0.0, 100.0, 3) is None
    assert cagr_pct(100.0, 121.0, 2) == pytest.approx(10.0, abs=0.01)


def test_a_line_item_crossing_zero_explains_its_missing_cagr():
    swinging = [
        Period(label="FY23", revenue=100.0, cogs=120.0, employee_cost=0.0,
               other_expenses=0.0, depreciation=0.0),
        Period(label="FY24", revenue=200.0, cogs=120.0, employee_cost=0.0,
               other_expenses=0.0, depreciation=0.0),
    ]
    trend = next(
        t for t in analyse("Turnaround", swinging).line_trends if t.name == "Gross Profit"
    )
    assert trend.cagr_pct is None
    assert "crosses zero" in trend.note


# =========================================================================
# DuPont
# =========================================================================


def test_dupont_multiplies_back_to_the_reported_roe():
    result = analyse("ITC Limited", ITC)
    row = result.dupont[-1]
    assert row.period == "FY24"

    product = row.net_margin_pct / 100 * row.asset_turnover * row.equity_multiplier * 100
    assert product == pytest.approx(row.roe_pct, abs=0.05)
    # And the ROE it reconstructs is the one ITC discloses.
    assert row.roe_pct == pytest.approx(29.22, abs=0.05)


def test_dupont_is_unavailable_for_the_earliest_period_and_says_why():
    result = analyse("ITC Limited", ITC)
    first = result.dupont[0]
    assert first.roe_pct is None
    assert first.note


# =========================================================================
# Flags
# =========================================================================


def titles(result) -> list[str]:
    return [f.title for f in result.flags]


def test_an_inventory_heavy_current_ratio_is_flagged_despite_looking_healthy():
    # The Week-3 trap: a comfortable current ratio whose cover is stock.
    stocked = Period(
        label="FY24",
        revenue=1000.0,
        current_assets=300.0,
        current_liabilities=180.0,   # current ratio 1.67
        inventory=220.0,             # quick ratio 0.44
    )
    result = analyse("Warehouse Co", [stocked])
    assert "Comfortable current ratio, thin quick ratio" in titles(result)


def test_profit_outrunning_cash_is_flagged_as_a_risk():
    result = analyse(
        "Accrual Co",
        [Period(label="FY24", revenue=1000.0, net_profit=200.0, cfo=60.0)],
    )
    flag = next(f for f in result.flags if f.title == "Profit is outrunning cash")
    assert flag.severity == "risk"


def test_receivables_outgrowing_revenue_is_flagged():
    periods = [
        Period(label="FY23", revenue=1000.0, trade_receivables=100.0),
        Period(label="FY24", revenue=1050.0, trade_receivables=200.0),
    ]
    assert "Receivables growing faster than revenue" in titles(analyse("Lax Co", periods))


def test_thin_interest_cover_is_flagged_as_a_risk():
    levered = Period(
        label="FY24", revenue=1000.0, cogs=600.0, employee_cost=100.0,
        other_expenses=100.0, depreciation=50.0, finance_cost=60.0,   # cover 2.5x
    )
    flag = next(f for f in analyse("Levered Co", [levered]).flags if "interest cover" in f.title)
    assert flag.severity == "risk"


def test_a_debt_free_company_is_told_its_leverage_ratios_are_empty():
    # ITC's own disclosure calls these "not relevant"; the figures are still
    # computed, with the caveat attached.
    result = analyse("ITC Limited", ITC)
    assert "Debt is immaterial" in titles(result)
    assert "Effectively unlevered" in titles(result)
    assert latest_of(result, "debt_equity") is not None


def test_negative_working_capital_is_flagged_without_being_condemned():
    result = analyse(
        "Retail Co",
        [Period(label="FY24", revenue=1000.0, current_assets=100.0, current_liabilities=180.0)],
    )
    flag = next(f for f in result.flags if f.title == "Negative working capital")
    assert "depends on the industry" in flag.detail


def test_material_exceptional_items_are_flagged():
    result = analyse(
        "One-off Co",
        [Period(label="FY24", revenue=1000.0, net_profit=100.0, exceptional_items=40.0)],
    )
    assert "Material exceptional items" in titles(result)


def test_the_standing_caveats_are_always_present():
    # Both are ways to get the arithmetic right and the conclusion wrong, so
    # neither is conditional on the numbers.
    for company, periods in (("ITC Limited", ITC), ("Our Stand", [OURS])):
        found = titles(analyse(company, periods))
        assert "Ratios do not travel across industries" in found
        assert "Accounting policy moves ratios without the business moving" in found


def test_ratios_are_grouped_into_the_six_families():
    result = analyse("ITC Limited", ITC)
    grouped = result.by_family()
    assert "Liquidity" in grouped
    assert "Profitability" in grouped
    assert "Efficiency" in grouped
    # Valuation ratios exist as rows even with no price to compute them.
    assert all(r.latest is None for r in grouped["Valuation"])


def test_every_ratio_declares_what_produced_it():
    for r in analyse("ITC Limited", ITC).ratios:
        assert r.numerator and r.denominator
        assert r.better in (HIGHER, LOWER, CONTEXT)
        assert r.unit in ("x", "%", "days")


def test_unavailable_is_raised_with_a_reason_not_swallowed():
    from app.fundamentals import req

    with pytest.raises(Unavailable) as exc:
        req(None, "revenue")
    assert "revenue" in str(exc.value)
