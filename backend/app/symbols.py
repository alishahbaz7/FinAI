"""Resolve a holding to the ticker a price feed will recognise.

Broker statements identify a holding by name and ISIN, neither of which a
price API accepts directly. Resolution is layered, most reliable first:

1. **Manual override** — whatever you've pinned wins, always.
2. **ISIN → NSE symbol**, from NSE's published equity master. Deterministic:
   an ISIN identifies exactly one security, so there's no fuzzy matching.
3. **Name search**, via the price provider. Covers ETFs and anything absent
   from the equity master, at the cost of being a guess.

Layer 2 covers listed equities only — NSE's equity master excludes ETFs,
whose ISINs use the INF series — so ETFs fall through to layer 3.
"""

import csv
import io
import json
import urllib.request
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
EQUITY_MASTER_FILE = DATA_DIR / "nse_equity_master.csv"
OVERRIDES_FILE = DATA_DIR / "symbol_overrides.json"

EQUITY_MASTER_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
# NSE rejects requests without a browser-like User-Agent.
_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
MASTER_MAX_AGE_DAYS = 7
NSE_SUFFIX = ".NS"


@dataclass
class Resolution:
    symbol: str
    name: Optional[str]
    source: str  # "override" | "isin" | "search"


def _download(url: str, timeout: int = 30) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": _BROWSER_UA, "Accept": "*/*"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def refresh_equity_master(downloader: Callable[[str], bytes] = _download) -> int:
    """Fetch NSE's equity master and cache it. Returns the row count."""
    content = downloader(EQUITY_MASTER_URL)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    EQUITY_MASTER_FILE.write_bytes(content)
    return len(_parse_equity_master(content))


def _parse_equity_master(content: bytes) -> dict[str, tuple[str, str]]:
    """ISIN -> (symbol, company name).

    Header labels carry stray spaces in the published file, so they're
    normalised rather than matched literally.
    """
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    mapping: dict[str, tuple[str, str]] = {}
    for row in reader:
        normalized = { (k or "").strip().upper(): (v or "").strip() for k, v in row.items() }
        isin = normalized.get("ISIN NUMBER", "")
        symbol = normalized.get("SYMBOL", "")
        name = normalized.get("NAME OF COMPANY", "")
        if isin and symbol:
            mapping[isin.upper()] = (symbol, name)
    return mapping


def _master_is_stale() -> bool:
    if not EQUITY_MASTER_FILE.exists():
        return True
    age = date.today() - date.fromtimestamp(EQUITY_MASTER_FILE.stat().st_mtime)
    return age > timedelta(days=MASTER_MAX_AGE_DAYS)


def load_equity_master(
    downloader: Callable[[str], bytes] = _download, allow_refresh: bool = True
) -> dict[str, tuple[str, str]]:
    """Cached ISIN map, refreshed when missing or stale.

    A refresh failure is not fatal: a stale cached copy still resolves the
    vast majority of holdings, and the caller can fall back to name search.
    """
    if allow_refresh and _master_is_stale():
        try:
            refresh_equity_master(downloader)
        except Exception:
            if not EQUITY_MASTER_FILE.exists():
                return {}
    if not EQUITY_MASTER_FILE.exists():
        return {}
    return _parse_equity_master(EQUITY_MASTER_FILE.read_bytes())


def load_overrides() -> dict[str, str]:
    if not OVERRIDES_FILE.exists():
        return {}
    try:
        raw = json.loads(OVERRIDES_FILE.read_text())
    except json.JSONDecodeError:
        return {}
    return {str(k).strip().upper(): str(v).strip() for k, v in raw.items() if v}


def set_override(key: str, symbol: str) -> None:
    """Pin a name or ISIN to a ticker. Takes precedence over every lookup."""
    overrides = load_overrides()
    overrides[key.strip().upper()] = symbol.strip()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OVERRIDES_FILE.write_text(json.dumps(overrides, indent=2, sort_keys=True))


def _search_by_name(name: str, limit: int = 5) -> Optional[Resolution]:
    """Best NSE match for a display name, via the price provider's search."""
    try:
        import yfinance as yf

        quotes = yf.Search(name, max_results=limit).quotes or []
    except Exception:
        return None

    # Prefer NSE over BSE so prices line up with the NSE-based statements.
    for quote in quotes:
        symbol = str(quote.get("symbol") or "")
        if symbol.endswith(NSE_SUFFIX):
            return Resolution(symbol=symbol, name=quote.get("shortname"), source="search")
    if quotes:
        symbol = str(quotes[0].get("symbol") or "")
        if symbol:
            return Resolution(symbol=symbol, name=quotes[0].get("shortname"), source="search")
    return None


def resolve(
    name: Optional[str] = None,
    isin: Optional[str] = None,
    *,
    master: Optional[dict[str, tuple[str, str]]] = None,
    searcher: Optional[Callable[[str], Optional[Resolution]]] = None,
    use_search: bool = True,
) -> Optional[Resolution]:
    """Resolve a holding to a ticker, or None if nothing matched."""
    overrides = load_overrides()
    for key in (isin, name):
        if key and key.strip().upper() in overrides:
            return Resolution(symbol=overrides[key.strip().upper()], name=name, source="override")

    if isin:
        table = load_equity_master() if master is None else master
        found = table.get(isin.strip().upper())
        if found:
            symbol, company = found
            return Resolution(symbol=f"{symbol}{NSE_SUFFIX}", name=company, source="isin")

    if name and use_search:
        search = searcher or _search_by_name
        return search(name)

    return None
