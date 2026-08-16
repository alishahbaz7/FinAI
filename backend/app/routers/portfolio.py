from fastapi import APIRouter

from app import storage
from app.calculations import build_overview, build_portfolio_summary
from app.models import PortfolioOverview, PortfolioSummary, PriceUpdate

router = APIRouter(prefix="/api", tags=["portfolio"])


@router.get("/portfolio/summary", response_model=PortfolioSummary)
def portfolio_summary() -> PortfolioSummary:
    transactions = storage.load_transactions()
    prices = storage.load_prices()
    return build_portfolio_summary(transactions, prices)


@router.get("/overview", response_model=PortfolioOverview)
def portfolio_overview() -> PortfolioOverview:
    """Dashboard view combining the stock snapshot, mutual fund snapshot, and
    the manual transaction log into one set of figures."""
    summary = build_portfolio_summary(storage.load_transactions(), storage.load_prices())
    return build_overview(
        summary,
        storage.load_stocks_snapshot(),
        storage.load_mutual_funds_snapshot(),
    )


@router.get("/prices")
def list_prices() -> dict[str, float]:
    return storage.load_prices()


@router.put("/prices/{symbol}")
def update_price(symbol: str, update: PriceUpdate) -> dict[str, float]:
    storage.set_price(symbol, update.price)
    return storage.load_prices()
