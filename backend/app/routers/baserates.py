"""Historical hit rates for the signals `/api/analysis/{symbol}` reports.

Served under its own prefix rather than added to the analysis router, whose
`/{symbol}` route would otherwise swallow any sibling path.
"""

from typing import Optional

from fastapi import APIRouter, HTTPException, Query

from app import baserate, market_data
from app.baserate import BaseRate

router = APIRouter(prefix="/api/baserates", tags=["baserates"])

#: Base rates need years, not months: 400 sessions yields a handful of
#: occurrences for anything but the most common setups, which is below the
#: threshold where a hit rate means anything.
DEFAULT_LOOKBACK_DAYS = 3650


@router.get("/setups")
def list_setups() -> list[dict[str, Optional[str]]]:
    """Every setup that can be measured, and the signal each one mirrors."""
    return baserate.available_setups()


@router.get("/{symbol}", response_model=list[BaseRate])
def symbol_base_rates(
    symbol: str,
    lookback_days: int = Query(DEFAULT_LOOKBACK_DAYS, ge=400, le=7300),
    notional: float = Query(baserate.DEFAULT_NOTIONAL, gt=0),
    firing_only: bool = Query(
        False, description="Only setups whose condition holds on the latest bar"
    ),
    refresh: bool = False,
) -> list[BaseRate]:
    try:
        bars = market_data.get_bars(symbol, lookback_days, force_refresh=refresh)
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"could not fetch price history for {symbol}: {exc}"
        ) from exc

    if not bars:
        raise HTTPException(
            status_code=404,
            detail=(
                f"no price history found for {symbol}. Indian tickers need an exchange "
                "suffix — RELIANCE.NS for NSE, RELIANCE.BO for BSE."
            ),
        )

    results = baserate.base_rates(bars, notional=notional)
    if firing_only:
        results = [r for r in results if r.firing_now]

    # Strongest evidence first, with unmeasurable setups last regardless of
    # how large their apparent gap is.
    return sorted(
        results,
        key=lambda r: (
            not r.sufficient,
            r.horizons[0].p_value if r.horizons else 1.0,
        ),
    )
