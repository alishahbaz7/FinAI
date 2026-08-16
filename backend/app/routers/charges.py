"""What a trade actually costs, itemised.

Request/response models live here rather than in app/models.py because they
describe this endpoint's input shape only — the domain results
(ChargeBreakdown, RoundTripCosts) come straight from app.sim.charges.
"""

from datetime import date
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.sim import charges as charge_model
from app.sim.charges import ChargeConfigError, RoundTripCosts

router = APIRouter(prefix="/api/charges", tags=["charges"])


class TradeCostRequest(BaseModel):
    quantity: float = Field(gt=0)
    buy_price: float = Field(gt=0)
    #: Omit to cost the trade at its own breakeven — answering "what does this
    #: have to do just to not lose money?" rather than "what did it make?"
    sell_price: Optional[float] = Field(default=None, gt=0)
    product: Literal["CNC", "MIS"] = "CNC"
    exchange: Literal["NSE", "BSE"] = "NSE"
    buy_date: Optional[date] = None
    sell_date: Optional[date] = None


@router.post("/estimate", response_model=RoundTripCosts)
def estimate(request: TradeCostRequest) -> RoundTripCosts:
    """Itemised cost of a round trip, with its breakeven price."""
    common = {
        "product": request.product,
        "quantity": request.quantity,
        "buy_price": request.buy_price,
        "buy_date": request.buy_date,
        "sell_date": request.sell_date,
        "exchange": request.exchange,
    }
    try:
        sell_price = request.sell_price
        if sell_price is None:
            sell_price = charge_model.breakeven_price(**common)
        return charge_model.round_trip(sell_price=sell_price, **common)
    except ChargeConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/schedule")
def active_schedule(
    on: Optional[date] = Query(default=None, description="Rate card in force on this date"),
) -> dict[str, Any]:
    """The rate card being applied — so the numbers are auditable, not magic."""
    book = charge_model.default_book()
    try:
        schedule, approximated = book.schedule_for(on or date.today())
    except ChargeConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "effective_from": schedule["effective_from"],
        "segment": schedule["segment"],
        "source": schedule.get("source"),
        "notes": schedule.get("notes", {}),
        "products": schedule["products"],
        # True when the requested date predates every schedule we hold, so the
        # oldest card was applied and the figures are indicative.
        "approximated": approximated,
    }
