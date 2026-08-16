from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.routers import (
    analysis,
    baserates,
    candlesticks,
    charges,
    fundamentals,
    holdings,
    intraday,
    journal,
    paper,
    patterns,
    portfolio,
    replay,
    symbol_search,
    transactions,
)

app = FastAPI(title="FinAI", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(transactions.router)
app.include_router(portfolio.router)
app.include_router(holdings.router)
app.include_router(analysis.router)
app.include_router(charges.router)
app.include_router(baserates.router)
app.include_router(symbol_search.router)
app.include_router(paper.router)
app.include_router(journal.router)
app.include_router(replay.router)
app.include_router(patterns.router)
app.include_router(intraday.router)
app.include_router(fundamentals.router)
app.include_router(candlesticks.router)

FRONTEND_DIR = Path(__file__).resolve().parent.parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
