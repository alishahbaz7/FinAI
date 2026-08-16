from fastapi import APIRouter

from app import storage
from app.calculations import build_portfolio_summary
from app.models import PortfolioSummary, PriceUpdate

router = APIRouter(prefix="/api", tags=["portfolio"])


@router.get("/portfolio/summary", response_model=PortfolioSummary)
def portfolio_summary() -> PortfolioSummary:
    transactions = storage.load_transactions()
    prices = storage.load_prices()
    return build_portfolio_summary(transactions, prices)


@router.get("/prices")
def list_prices() -> dict[str, float]:
    return storage.load_prices()


@router.put("/prices/{symbol}")
def update_price(symbol: str, update: PriceUpdate) -> dict[str, float]:
    storage.set_price(symbol, update.price)
    return storage.load_prices()
