"""Type a company name, get a ticker."""

from typing import Optional

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app import symbol_search

router = APIRouter(prefix="/api/symbols", tags=["symbols"])


class SymbolMatch(BaseModel):
    symbol: str
    name: str
    isin: Optional[str]
    source: str
    score: float
    #: Exchange -> ticker, for an NSE/BSE selector. NSE is the default: BSE
    #: history at our price provider is unreliable per symbol (TMPV.BO
    #: returns a full series, RELIANCE.BO two rows in sixty days), so a BSE
    #: pick that comes back thin should fall back rather than chart a gap.
    tickers: dict[str, str]


@router.get("/search", response_model=list[SymbolMatch])
def search_symbols(
    q: str = Query(min_length=1, description="Company name or ticker"),
    limit: int = Query(8, ge=1, le=25),
) -> list[SymbolMatch]:
    """Ranked ticker matches for free text.

    Searches NSE's cached equity master, so renamed and newly demerged
    companies are findable immediately. Falls back to the price provider's
    own search only when the master has nothing — that covers ETFs, whose
    INF-series ISINs the equity master excludes.
    """
    return [
        SymbolMatch(
            symbol=c.symbol,
            name=c.name,
            isin=c.isin,
            source=c.source,
            score=c.score,
            tickers=c.tickers or symbol_search.tickers_for(c.symbol),
        )
        for c in symbol_search.search(q, limit=limit)
    ]
