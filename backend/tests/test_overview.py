from datetime import date

from app.calculations import build_overview, build_portfolio_summary
from app.models import (
    MutualFundHolding,
    MutualFundsSnapshot,
    StockHolding,
    StocksSnapshot,
    Transaction,
)

TODAY = date(2026, 8, 16)


def _stocks() -> StocksSnapshot:
    return StocksSnapshot(
        as_of=date(2026, 8, 15),
        invested_value=57495.1,
        closing_value=60675.6,
        unrealised_pnl=3180.5,
        holdings=[
            StockHolding(
                name="JAI CORP LIMITED",
                isin="INE070D01027",
                quantity=120,
                avg_buy_price=140.13,
                buy_value=16815.6,
                closing_price=100.63,
                closing_value=12075.6,
                unrealised_pnl=-4740.0,
            ),
            StockHolding(
                name="NIP IND ETF GOLD BEES",
                isin="INF204KB17I5",
                quantity=300,
                avg_buy_price=98.47,
                buy_value=29541.0,
                closing_price=125.13,
                closing_value=37539.0,
                unrealised_pnl=7998.0,
            ),
        ],
    )


def _mutual_funds() -> MutualFundsSnapshot:
    return MutualFundsSnapshot(
        as_of=date(2026, 8, 16),
        total_invested=212488.12,
        current_value=260425.35,
        profit_loss=47937.23,
        profit_loss_pct=22.56,
        xirr_pct=11.5,
        holdings=[
            MutualFundHolding(
                scheme_name="HDFC ELSS Tax Saver Fund",
                amc="HDFC Mutual Fund",
                category="Equity",
                sub_category="ELSS",
                units=48.014,
                invested_value=57995.88,
                current_value=72748.89,
                returns=14753.01,
                xirr_pct=11.02,
            ),
            MutualFundHolding(
                scheme_name="Quant ELSS Tax Saver Fund",
                amc="Quant Mutual Fund",
                category="Equity",
                sub_category="ELSS",
                units=65.297,
                invested_value=21499.29,
                current_value=30524.58,
                returns=9025.29,
                xirr_pct=15.0,
            ),
            MutualFundHolding(
                scheme_name="HDFC Silver ETF FoF",
                amc="HDFC Mutual Fund",
                category="Commodities",
                sub_category="Silver",
                units=31.147,
                invested_value=999.97,
                current_value=1189.65,
                returns=189.68,
                xirr_pct=29.67,
            ),
        ],
    )


def _empty_summary():
    return build_portfolio_summary([], prices={}, today=TODAY)


def test_totals_sum_all_three_books():
    summary = build_portfolio_summary(
        [Transaction(id="1", symbol="TCS", date=date(2026, 3, 10), type="buy", quantity=10, price=3800.0)],
        prices={"TCS": 4100.0},
        today=TODAY,
    )
    overview = build_overview(summary, _stocks(), _mutual_funds(), today=TODAY)

    assert overview.total_invested == round(57495.1 + 212488.12 + 38000.0, 2)
    assert overview.total_current_value == round(60675.6 + 260425.35 + 41000.0, 2)
    assert overview.total_pnl == round(overview.total_current_value - overview.total_invested, 2)


def test_works_with_no_snapshots_at_all():
    overview = build_overview(_empty_summary(), None, None, today=TODAY)

    assert overview.total_invested == 0.0
    assert overview.total_current_value == 0.0
    assert overview.absolute_return_pct is None
    assert overview.allocation == []
    assert overview.categories == []
    assert overview.xirr == []
    assert "needs dated cashflows" in overview.xirr_note
    # The manual log is always reported as a source, even when empty.
    assert [s.kind for s in overview.sources] == ["manual"]


def test_stock_snapshot_never_contributes_an_xirr_scope():
    """A snapshot has no trade dates, so it can't produce a money-weighted return."""
    overview = build_overview(_empty_summary(), _stocks(), None, today=TODAY)

    assert overview.xirr == []
    assert overview.total_current_value == 60675.6


def test_xirr_scopes_are_labelled_not_blended():
    summary = build_portfolio_summary(
        [Transaction(id="1", symbol="TCS", date=date(2026, 3, 10), type="buy", quantity=10, price=3800.0)],
        prices={"TCS": 4100.0},
        today=TODAY,
    )
    overview = build_overview(summary, _stocks(), _mutual_funds(), today=TODAY)

    scopes = {s.scope: s.xirr_pct for s in overview.xirr}
    assert scopes["mutual_funds"] == 11.5
    assert scopes["manual_transactions"] == summary.xirr_pct
    # Two separate figures, never averaged into one.
    assert len(overview.xirr) == 2
    assert "Stock holdings" in overview.xirr_note


def test_unpriced_manual_holdings_excluded_from_return_denominator():
    """Cost basis with no matching current value would understate the return."""
    summary = build_portfolio_summary(
        [Transaction(id="1", symbol="XYZ", date=date(2026, 3, 10), type="buy", quantity=10, price=1000.0)],
        prices={},  # no price set -> unpriced
        today=TODAY,
    )
    overview = build_overview(summary, None, _mutual_funds(), today=TODAY)

    assert overview.unpriced_symbols == ["XYZ"]
    # 10,000 of unpriced cost is in total_invested but out of the denominator.
    assert overview.total_invested == round(212488.12 + 10000.0, 2)
    expected = round((260425.35 - 212488.12) / 212488.12 * 100, 2)
    assert overview.absolute_return_pct == expected


def test_categories_group_funds_and_list_stocks_individually():
    overview = build_overview(_empty_summary(), _stocks(), _mutual_funds(), today=TODAY)
    groups = {g.label: g for g in overview.categories}

    equity = groups["Mutual funds · Equity"]
    assert [r.name for r in equity.rows] == ["ELSS"]
    assert equity.rows[0].value == round(72748.89 + 30524.58, 2)

    assert groups["Mutual funds · Commodities"].rows[0].name == "Silver"

    # Stock statements carry no sector field, so holdings are listed as-is,
    # largest first, rather than bucketed by a guessed sector.
    stock_rows = groups["Stocks · by holding"].rows
    assert [r.name for r in stock_rows] == ["NIP IND ETF GOLD BEES", "JAI CORP LIMITED"]


def test_allocation_slices_sum_to_one_hundred_percent():
    overview = build_overview(_empty_summary(), _stocks(), _mutual_funds(), today=TODAY)

    assert [s.label for s in overview.allocation] == ["Mutual Funds", "Stocks"]
    assert abs(sum(s.pct for s in overview.allocation) - 100.0) < 0.05
    assert sum(s.current_value for s in overview.allocation) == overview.total_current_value
