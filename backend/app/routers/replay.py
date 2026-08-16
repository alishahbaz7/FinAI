"""Historical replay endpoints."""

from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.sim import replay
from app.sim.replay import ReplayError, ReplayState, ReplayTrade, VisibleBar

router = APIRouter(prefix="/api/replay", tags=["replay"])


class StartRequest(BaseModel):
    symbol: str = Field(min_length=1)
    capital: float = Field(default=replay.DEFAULT_CAPITAL, gt=0)
    start_at: Optional[int] = None
    #: "1d" replays a decade; intraday intervals only reach back days, since
    #: that is all the price provider keeps.
    interval: str = "1d"


class ReplayOrder(BaseModel):
    side: str
    quantity: int = Field(gt=0)
    rationale: str = Field(min_length=3)


def _guard(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ReplayError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/intervals")
def intervals() -> dict[str, Any]:
    """Replay intervals and how far each actually reaches back."""
    return {
        "intervals": list(replay.REPLAY_INTERVALS),
        "approx_sessions": {
            "1d": "~10 years",
            "1m": "~7 sessions",
            "3m": "~7 sessions",
            "5m": "~58 sessions",
            "15m": "~58 sessions",
            "1h": "~400 sessions",
        },
    }


@router.post("/sessions", response_model=ReplayState)
def start(request: StartRequest) -> ReplayState:
    session_id = _guard(
        replay.start,
        request.symbol,
        capital=request.capital,
        start_at=request.start_at,
        interval=request.interval,
    )
    return replay.state(session_id)


@router.get("/session", response_model=Optional[ReplayState])
def current() -> Optional[ReplayState]:
    session_id = replay.active_session_id()
    return replay.state(session_id) if session_id else None


@router.get("/bars", response_model=list[VisibleBar])
def bars(session_id: Optional[str] = None) -> list[VisibleBar]:
    """Bars up to the cursor only — the right edge is hidden server-side."""
    session_id = session_id or replay.active_session_id()
    if not session_id:
        raise HTTPException(status_code=404, detail="No active replay session.")
    return _guard(replay.visible_bars, session_id)


@router.post("/step", response_model=ReplayState)
def step(
    session_id: Optional[str] = None, bars_forward: int = Query(1, ge=1, le=50)
) -> ReplayState:
    session_id = session_id or replay.active_session_id()
    if not session_id:
        raise HTTPException(status_code=404, detail="No active replay session.")
    return _guard(replay.step, session_id, bars_forward)


@router.post("/orders", response_model=ReplayTrade)
def order(request: ReplayOrder, session_id: Optional[str] = None) -> ReplayTrade:
    session_id = session_id or replay.active_session_id()
    if not session_id:
        raise HTTPException(status_code=404, detail="No active replay session.")
    if request.side not in {"buy", "sell"}:
        raise HTTPException(status_code=422, detail="side must be buy or sell")
    return _guard(
        replay.place, session_id, request.side, request.quantity, request.rationale
    )
