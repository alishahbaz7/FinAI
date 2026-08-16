"""Intraday candles for short chart ranges."""

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app import intraday as intraday_data
from app.intraday import IntervalNotSupported

router = APIRouter(prefix="/api/intraday", tags=["intraday"])


@router.get("/{symbol}")
def candles(
    symbol: str,
    interval: str = Query("5m", description="1m, 5m, 15m, 30m or 1h"),
    lookback_days: int = Query(5, ge=1, le=730),
    refresh: bool = False,
) -> dict[str, Any]:
    """Intraday OHLCV.

    `clamped` says the requested window exceeded what the provider serves —
    Yahoo gives 1m for 7 days and 5m/15m for 60. Asking for more returns less
    without erroring, so the trim is reported rather than hidden.
    """
    try:
        result = intraday_data.get_candles(
            symbol, interval=interval, lookback_days=lookback_days, force_refresh=refresh
        )
    except IntervalNotSupported as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"could not fetch {symbol}: {exc}") from exc

    if not result.candles:
        raise HTTPException(
            status_code=404,
            detail=(
                f"no {interval} data for {symbol.upper()}. Intraday history is short "
                "and thinly traded symbols often have none."
            ),
        )

    return {
        "symbol": result.symbol,
        "interval": result.interval,
        "clamped": result.clamped,
        "note": result.note,
        "candles": [
            {
                "ts": c.ts.isoformat(),
                "open": round(c.open, 2),
                "high": round(c.high, 2),
                "low": round(c.low, 2),
                "close": round(c.close, 2),
                "volume": c.volume,
            }
            for c in result.candles
        ],
    }
