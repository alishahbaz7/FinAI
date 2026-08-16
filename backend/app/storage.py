import json
import uuid
from pathlib import Path
from typing import Optional

from app.models import MutualFundsSnapshot, StocksSnapshot, Transaction, TransactionIn

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
TRANSACTIONS_FILE = DATA_DIR / "transactions.json"
PRICES_FILE = DATA_DIR / "prices.json"
STOCKS_SNAPSHOT_FILE = DATA_DIR / "holdings_stocks.json"
MF_SNAPSHOT_FILE = DATA_DIR / "holdings_mutual_funds.json"


def _ensure_data_files() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not TRANSACTIONS_FILE.exists():
        TRANSACTIONS_FILE.write_text("[]")
    if not PRICES_FILE.exists():
        PRICES_FILE.write_text("{}")


def load_transactions() -> list[Transaction]:
    _ensure_data_files()
    raw = json.loads(TRANSACTIONS_FILE.read_text())
    return [Transaction(**item) for item in raw]


def save_transactions(transactions: list[Transaction]) -> None:
    _ensure_data_files()
    payload = [json.loads(t.model_dump_json()) for t in transactions]
    TRANSACTIONS_FILE.write_text(json.dumps(payload, indent=2, default=str))


def add_transaction(txn_in: TransactionIn) -> Transaction:
    transactions = load_transactions()
    txn = Transaction(id=str(uuid.uuid4()), **txn_in.model_dump())
    transactions.append(txn)
    save_transactions(transactions)
    return txn


def delete_transaction(txn_id: str) -> bool:
    transactions = load_transactions()
    remaining = [t for t in transactions if t.id != txn_id]
    if len(remaining) == len(transactions):
        return False
    save_transactions(remaining)
    return True


def load_prices() -> dict[str, float]:
    _ensure_data_files()
    return json.loads(PRICES_FILE.read_text())


def save_prices(prices: dict[str, float]) -> None:
    _ensure_data_files()
    PRICES_FILE.write_text(json.dumps(prices, indent=2))


def set_price(symbol: str, price: float) -> None:
    prices = load_prices()
    prices[symbol.upper()] = price
    save_prices(prices)


def load_stocks_snapshot() -> Optional[StocksSnapshot]:
    if not STOCKS_SNAPSHOT_FILE.exists():
        return None
    return StocksSnapshot(**json.loads(STOCKS_SNAPSHOT_FILE.read_text()))


def save_stocks_snapshot(snapshot: StocksSnapshot) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STOCKS_SNAPSHOT_FILE.write_text(snapshot.model_dump_json(indent=2))


def load_mutual_funds_snapshot() -> Optional[MutualFundsSnapshot]:
    if not MF_SNAPSHOT_FILE.exists():
        return None
    return MutualFundsSnapshot(**json.loads(MF_SNAPSHOT_FILE.read_text()))


def save_mutual_funds_snapshot(snapshot: MutualFundsSnapshot) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    MF_SNAPSHOT_FILE.write_text(snapshot.model_dump_json(indent=2))
