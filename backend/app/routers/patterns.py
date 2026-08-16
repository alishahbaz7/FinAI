"""Chart pattern and regime endpoints."""

from fastapi import APIRouter, HTTPException, Query

from app import market_data, patterns as pattern_engine
from app.patterns import PatternReport

router = APIRouter(prefix="/api/patterns", tags=["patterns"])


@router.get("/{symbol}", response_model=PatternReport)
def detect(
    symbol: str,
    lookback_days: int = Query(730, ge=120, le=7300),
    atr_multiple: float = Query(pattern_engine.DEFAULT_ATR_MULTIPLE, ge=0.5, le=6.0),
    refresh: bool = False,
) -> PatternReport:
    try:
        bars = market_data.get_bars(symbol, lookback_days, force_refresh=refresh)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"could not fetch {symbol}: {exc}") from exc
    if not bars:
        raise HTTPException(status_code=404, detail=f"no price history for {symbol.upper()}")
    try:
        return pattern_engine.report(symbol, bars, atr_multiple)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
