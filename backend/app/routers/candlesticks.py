"""Candlestick pattern detection."""

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app import candlesticks as engine, market_data

router = APIRouter(prefix="/api/candlesticks", tags=["candlesticks"])


@router.get("/patterns")
def catalogue() -> list[dict[str, Any]]:
    """Every formation this recognises, with its rule in words."""
    return [
        {
            "key": p.key,
            "label": p.label,
            "direction": p.direction,
            "candles": p.candles,
            "description": p.description,
        }
        for p in engine.PATTERNS
    ]


@router.get("/{symbol}")
def detect(
    symbol: str,
    lookback_days: int = Query(400, ge=60, le=3650),
    window: int = Query(60, ge=1, le=400, description="Sessions back to scan"),
) -> dict[str, Any]:
    try:
        bars = market_data.get_bars(symbol, lookback_days)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"could not fetch {symbol}: {exc}") from exc
    if not bars:
        raise HTTPException(status_code=404, detail=f"no price history for {symbol.upper()}")

    hits = engine.latest(bars, lookback=window)
    return {
        "symbol": symbol.upper(),
        "as_of": bars[-1].date.isoformat(),
        "window": window,
        "hits": [h.model_dump(mode="json") for h in hits],
        # Stated every time, because a list of named formations reads as a
        # set of recommendations unless something says otherwise.
        "note": (
            f"{len(hits)} formation(s) in the last {window} sessions. Shapes only — "
            "none of these cleared significance testing on this market, so treat "
            "them as description, not signal."
        ),
    }
