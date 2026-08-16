from fastapi import APIRouter, HTTPException, Query

from app import market_data, storage, symbols
from app.analysis import analyse
from app.models import ResolvedHolding, StockAnalysis, SymbolOverride

router = APIRouter(prefix="/api/analysis", tags=["analysis"])

BENCHMARKS = {
    "^NSEI": "Nifty 50",
    "^BSESN": "Sensex",
}


@router.get("/holdings", response_model=list[ResolvedHolding])
def resolvable_holdings() -> list[ResolvedHolding]:
    """Stock holdings from the latest snapshot, each mapped to a ticker.

    Mutual funds are excluded: they have a NAV, not a traded price series,
    so candlestick charting and price-based indicators don't apply.
    """
    snapshot = storage.load_stocks_snapshot()
    if snapshot is None:
        return []

    master = symbols.load_equity_master()
    resolved: list[ResolvedHolding] = []
    for holding in snapshot.holdings:
        match = symbols.resolve(name=holding.name, isin=holding.isin, master=master)
        resolved.append(
            ResolvedHolding(
                name=holding.name,
                isin=holding.isin,
                symbol=match.symbol if match else None,
                resolved_via=match.source if match else None,
                asset_class="stock",
            )
        )
    return resolved


@router.get("/benchmarks")
def list_benchmarks() -> dict[str, str]:
    return BENCHMARKS


@router.put("/overrides")
def pin_symbol(override: SymbolOverride) -> dict[str, str]:
    """Pin a holding name or ISIN to a ticker when automatic lookup gets it wrong."""
    symbols.set_override(override.key, override.symbol)
    return symbols.load_overrides()


@router.get("/{symbol}", response_model=StockAnalysis)
def analyse_symbol(
    symbol: str,
    lookback_days: int = Query(400, ge=60, le=2000),
    refresh: bool = False,
) -> StockAnalysis:
    try:
        bars = market_data.get_bars(symbol, lookback_days, force_refresh=refresh)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"could not fetch price history for {symbol}: {exc}",
        )

    if not bars:
        raise HTTPException(
            status_code=404,
            detail=(
                f"no price history found for {symbol}. Indian tickers need an exchange "
                "suffix — RELIANCE.NS for NSE, RELIANCE.BO for BSE."
            ),
        )

    return analyse(symbol.upper(), bars, name=BENCHMARKS.get(symbol.upper()))
