"""Trade journal and scorecard."""

from fastapi import APIRouter

from app import scorecard as scorecard_model, tax as tax_model
from app.scorecard import ClosedTrade, Scorecard
from app.sim import paper
from app.tax import TaxSummary

router = APIRouter(prefix="/api/journal", tags=["journal"])


@router.get("/trades", response_model=list[ClosedTrade])
def trades() -> list[ClosedTrade]:
    """Completed round trips, FIFO-matched, each carrying its entry thesis."""
    return scorecard_model.closed_trades()


@router.get("/scorecard", response_model=Scorecard)
def scorecard() -> Scorecard:
    open_positions = len(
        [p for p in paper.account_state(refresh_prices=False).positions if p.quantity > 0]
    )
    return scorecard_model.build(open_positions=open_positions)


@router.get("/tax", response_model=TaxSummary)
def tax(financial_year: str = None) -> TaxSummary:
    """Capital gains tax on closed paper trades, by financial year.

    A planning aid, not a return: no carry-forward from prior years, no
    surcharge or cess.
    """
    lots = tax_model.lots_from_trades(scorecard_model.closed_trades())
    return tax_model.summarise(lots, year=financial_year)
