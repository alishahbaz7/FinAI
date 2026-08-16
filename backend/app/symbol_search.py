"""Free-text symbol lookup — type a company name, get a ticker.

Distinct from `symbols.resolve()`, which maps a *statement holding* to a
ticker and can lean on an ISIN. Here there is no ISIN, only whatever a person
typed, so this ranks candidates instead of returning one answer.

It searches NSE's equity master locally, which matters for more than speed:
the master is authoritative and current, so a renamed or newly demerged
company is findable the day it lists. Tata Motors became TMPV in October
2025 and the old TATAMOTORS ticker stopped resolving anywhere — a name
search finds it, a remembered ticker does not.

Broker statements abbreviate aggressively ("Vhcls" for "Vehicles"), so
matching scores on the *fraction* of query words found rather than demanding
all of them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Optional

from app import symbols

#: Corporate-form words carry no identifying information and would otherwise
#: let "LTD" match all 2,400 rows equally.
_NOISE = {
    "LTD",
    "LIMITED",
    "LTD.",
    "THE",
    "AND",
    "CO",
    "COMPANY",
    "CORP",
    "CORPORATION",
    "INDIA",
    "INDIAN",
    "PVT",
    "PRIVATE",
}

_EXCHANGE_SUFFIXES = (".NS", ".BO")
BSE_SUFFIX = ".BO"


@dataclass(frozen=True)
class Candidate:
    symbol: str
    name: str
    isin: Optional[str]
    source: str  # "nse_master" | "search"
    score: float
    #: Exchange -> ticker. The BSE entry is offered on the assumption that
    #: the NSE root works with a .BO suffix, which holds at our price
    #: provider most but not all of the time — and even when the ticker
    #: resolves, BSE history can be far sparser than NSE's for the same
    #: company. Callers must treat a thin BSE series as a miss and fall back
    #: to NSE rather than charting two bars as if they were a year.
    tickers: dict[str, str] = None  # type: ignore[assignment]


def tickers_for(nse_symbol: str) -> dict[str, str]:
    """Both exchange tickers for an NSE symbol like 'TMPV.NS'."""
    root = nse_symbol
    for suffix in _EXCHANGE_SUFFIXES:
        if root.upper().endswith(suffix):
            root = root[: -len(suffix)]
            break
    return {"NSE": f"{root}{symbols.NSE_SUFFIX}", "BSE": f"{root}{BSE_SUFFIX}"}


def _tokens(text: str) -> list[str]:
    words = re.split(r"[^A-Za-z0-9]+", text.upper())
    return [w for w in words if w and w not in _NOISE]


def normalise_query(query: str) -> str:
    """Strip an exchange suffix the user may have typed onto a *name*.

    "Tata Motors Passenger Vhcls Ltd.ns" is a name with a ticker suffix
    stuck on the end — a shape that resolves to nothing anywhere, and one
    people type constantly.
    """
    cleaned = query.strip()
    upper = cleaned.upper()
    for suffix in _EXCHANGE_SUFFIXES:
        if upper.endswith(suffix):
            return cleaned[: -len(suffix)].strip()
    return cleaned


def _token_match(token: str, name_token: str) -> bool:
    """Whether a query word identifies a name word.

    The length floors matter: without them a one-letter name token like the
    "I" in "EFC (I) Limited" prefix-matches any query starting with I, and
    genuine matches get buried under noise.
    """
    if name_token == token:
        return True
    if len(token) >= 3 and name_token.startswith(token):
        return True
    if len(name_token) >= 4 and token.startswith(name_token):
        return True
    return False


def _score(query: str, symbol: str, name: str) -> float:
    q_upper = query.upper().strip()
    sym_root = symbol.upper()
    name_upper = name.upper()

    if q_upper == sym_root:
        return 100.0
    if sym_root.startswith(q_upper) and len(q_upper) >= 2:
        return 90.0
    if q_upper == name_upper:
        return 88.0

    q_tokens = _tokens(query)
    if not q_tokens:
        return 0.0
    name_tokens = _tokens(name)
    if not name_tokens:
        return 0.0

    # Run-together forms: a retired ticker ("TATAMOTORS") or a name typed
    # without spaces. Without this, someone searching the symbol they've used
    # for years finds nothing at all after a rename — the exact case that
    # makes a renamed company feel delisted.
    q_compact = "".join(q_tokens)
    name_compact = "".join(name_tokens)
    if q_compact == name_compact:
        return 92.0
    if len(q_compact) >= 4 and name_compact.startswith(q_compact):
        return 80.0

    if name_upper.startswith(q_upper):
        return 75.0

    matched = 0
    for token in q_tokens:
        # Prefix match catches "MOTOR" against "MOTORS"; it does not catch
        # "VHCLS" against "VEHICLES", which is why partial coverage scores.
        if any(_token_match(token, nt) for nt in name_tokens):
            matched += 1

    if not matched:
        return 20.0 if q_upper in name_upper else 0.0

    coverage = matched / len(q_tokens)
    # Reward covering the *name* too, so a two-word query prefers "Tata
    # Motors Limited" over a five-word company that merely contains both.
    tightness = matched / len(name_tokens)
    return 30.0 + coverage * 40.0 + tightness * 10.0


def search(
    query: str,
    *,
    limit: int = 8,
    master: Optional[dict[str, tuple[str, str]]] = None,
    remote_searcher: Optional[Callable[[str], Optional[symbols.Resolution]]] = None,
    use_remote: bool = True,
) -> list[Candidate]:
    """Best ticker matches for free text, most likely first."""
    cleaned = normalise_query(query)
    if not cleaned:
        return []

    table = symbols.load_equity_master() if master is None else master

    scored: list[Candidate] = []
    for isin, (symbol, name) in table.items():
        value = _score(cleaned, symbol, name)
        if value > 0:
            nse_symbol = f"{symbol}{symbols.NSE_SUFFIX}"
            scored.append(
                Candidate(
                    symbol=nse_symbol,
                    name=name,
                    isin=isin,
                    source="nse_master",
                    score=round(value, 1),
                    tickers=tickers_for(nse_symbol),
                )
            )

    scored.sort(key=lambda c: (-c.score, c.name))
    results = scored[:limit]

    # The master covers listed equities only. ETFs (INF-series ISINs) and
    # anything else absent from it fall through to the provider's search.
    if not results and use_remote:
        finder = remote_searcher or symbols._search_by_name
        found = finder(cleaned)
        if found:
            results = [
                Candidate(
                    symbol=found.symbol,
                    name=found.name or cleaned,
                    isin=None,
                    source="search",
                    score=10.0,
                    tickers=tickers_for(found.symbol),
                )
            ]

    return results
