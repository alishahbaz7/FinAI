from fastapi import APIRouter, HTTPException, UploadFile

from app import storage
from app.csv_import import parse_transactions_csv
from app.models import ImportResult, Transaction, TransactionIn

router = APIRouter(prefix="/api/transactions", tags=["transactions"])


@router.get("", response_model=list[Transaction])
def list_transactions() -> list[Transaction]:
    return sorted(storage.load_transactions(), key=lambda t: t.date)


@router.post("", response_model=Transaction)
def create_transaction(txn_in: TransactionIn) -> Transaction:
    return storage.add_transaction(txn_in)


@router.delete("/{txn_id}")
def remove_transaction(txn_id: str) -> dict[str, bool]:
    ok = storage.delete_transaction(txn_id)
    if not ok:
        raise HTTPException(status_code=404, detail="transaction not found")
    return {"deleted": True}


@router.post("/import-csv", response_model=ImportResult)
async def import_csv(file: UploadFile) -> ImportResult:
    content = await file.read()
    parsed, skipped = parse_transactions_csv(content)
    for txn_in in parsed:
        storage.add_transaction(txn_in)
    return ImportResult(imported=len(parsed), skipped=skipped)
