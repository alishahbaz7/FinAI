"""Company fundamentals."""

from fastapi import APIRouter, HTTPException

from app import fundamentals as fundamentals_model
from app.fundamentals import Fundamentals

router = APIRouter(prefix="/api/fundamentals", tags=["fundamentals"])


@router.get("/{symbol}", response_model=Fundamentals)
def company(symbol: str) -> Fundamentals:
    try:
        return fundamentals_model.build(symbol)
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"could not fetch fundamentals for {symbol.upper()}: {exc}"
        ) from exc
