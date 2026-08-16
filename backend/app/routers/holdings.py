from fastapi import APIRouter, HTTPException, UploadFile

from app import storage
from app.models import MutualFundsSnapshot, SnapshotImportResult, StocksSnapshot
from app.xlsx_import import (
    _load_rows,
    looks_like_mutual_fund_statement,
    looks_like_stock_statement,
    parse_mutual_fund_holdings,
    parse_stock_holdings,
)

router = APIRouter(prefix="/api/holdings", tags=["holdings"])


@router.get("/snapshots")
def get_snapshots() -> dict:
    return {
        "stocks": storage.load_stocks_snapshot(),
        "mutual_funds": storage.load_mutual_funds_snapshot(),
    }


@router.post("/import-xlsx", response_model=SnapshotImportResult)
async def import_xlsx(file: UploadFile) -> SnapshotImportResult:
    content = await file.read()
    try:
        wb_rows = _load_rows(content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"could not read file as Excel: {exc}")

    if looks_like_stock_statement(wb_rows):
        snapshot: StocksSnapshot = parse_stock_holdings(content)
        storage.save_stocks_snapshot(snapshot)
        return SnapshotImportResult(kind="stocks", holdings_found=len(snapshot.holdings))

    if looks_like_mutual_fund_statement(wb_rows):
        mf_snapshot: MutualFundsSnapshot = parse_mutual_fund_holdings(content)
        storage.save_mutual_funds_snapshot(mf_snapshot)
        return SnapshotImportResult(kind="mutual_funds", holdings_found=len(mf_snapshot.holdings))

    raise HTTPException(
        status_code=400,
        detail="unrecognized statement format — expected a stock holdings or mutual fund holdings export",
    )
