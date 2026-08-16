"""Paper trading endpoints."""

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.sim import paper
from app.sim.paper import AccountState, Fill, OrderRejected, OrderRequest

router = APIRouter(prefix="/api/paper", tags=["paper"])


class QuoteResponse(BaseModel):
    symbol: str
    price: float
    as_of: str
    high: float
    low: float


class OpeningBalanceRequest(BaseModel):
    #: Default this to what you could actually invest. Practising with ten
    #: times your real capital trains position sizing you cannot afford.
    amount: float = Field(gt=0)


@router.get("/account", response_model=AccountState)
def account() -> AccountState:
    return paper.account_state()


@router.get("/fills", response_model=list[Fill])
def fills() -> list[Fill]:
    """The trade log, newest last — every fill with the reason you gave."""
    return paper.load_fills()


@router.get("/quote/{symbol}", response_model=QuoteResponse)
def quote(symbol: str) -> QuoteResponse:
    found = paper.latest_quote(symbol)
    if found is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"no price for {symbol.upper()} — Indian tickers need an exchange "
                "suffix, e.g. RELIANCE.NS (NSE) or RELIANCE.BO (BSE)."
            ),
        )
    return QuoteResponse(
        symbol=found.symbol,
        price=found.price,
        as_of=found.as_of.isoformat(),
        high=found.high,
        low=found.low,
    )


@router.post("/orders", response_model=Fill)
def place_order(request: OrderRequest) -> Fill:
    """Place an order. A rejection is a 400 with the reason in plain words."""
    try:
        return paper.place_order(request)
    except OrderRejected as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/opening-balance", response_model=AccountState)
def set_opening_balance(request: OpeningBalanceRequest) -> AccountState:
    paper.set_opening_balance(request.amount)
    return paper.account_state()


@router.post("/reset", response_model=AccountState)
def reset(keep_balance: bool = True) -> AccountState:
    paper.reset(keep_balance=keep_balance)
    return paper.account_state()
