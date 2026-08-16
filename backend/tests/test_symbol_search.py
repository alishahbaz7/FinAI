"""Tests for free-text symbol lookup.

A fixed miniature equity master keeps the expectations stable — the real one
is refreshed from NSE weekly and its contents change.
"""

import pytest

from app.symbol_search import Candidate, normalise_query, search, tickers_for

# ISIN -> (symbol, company name), same shape as symbols.load_equity_master().
MASTER = {
    "INE155A01022": ("TMPV", "Tata Motors Passenger Vehicles Limited"),
    "INE1TAE01010": ("TMCV", "Tata Motors Limited"),
    "INE467B01029": ("TCS", "Tata Consultancy Services Limited"),
    "INE092A01019": ("TATACHEM", "Tata Chemicals Limited"),
    "INE002A01018": ("RELIANCE", "Reliance Industries Limited"),
    "INE009A01021": ("INFY", "Infosys Limited"),
    "INE860A01027": ("HCL-INSYS", "HCL Infosystems Limited"),
    "INE571A01038": ("EFCIL", "EFC (I) Limited"),
    "INE040A01034": ("HDFCBANK", "HDFC Bank Limited"),
    "INE062A01020": ("SBIN", "State Bank of India"),
}


def _find(query, **kwargs):
    return search(query, master=MASTER, use_remote=False, **kwargs)


def _symbols(query, **kwargs):
    return [c.symbol for c in _find(query, **kwargs)]


# -- the reported failure ---------------------------------------------------


def test_a_statement_name_with_an_exchange_suffix_stuck_on_resolves():
    # Verbatim what a user typed and got nothing for: a broker's abbreviated
    # company name with ".ns" appended, which matches no ticker anywhere.
    assert _symbols("Tata Motors Passenger Vhcls Ltd.ns")[0] == "TMPV.NS"


def test_abbreviated_words_in_statement_names_still_match():
    # "Vhcls" never equals "Vehicles", so matching has to survive a word it
    # cannot resolve rather than demanding every word hit.
    results = _find("Tata Motors Passenger Vhcls Ltd")
    assert results[0].symbol == "TMPV.NS"
    assert results[0].name == "Tata Motors Passenger Vehicles Limited"


def test_a_retired_ticker_surfaces_its_successors():
    # TATAMOTORS stopped existing in the Oct 2025 demerger. Someone typing
    # the symbol they used for years must not be told the stock is gone.
    found = _symbols("TATAMOTORS")
    assert "TMCV.NS" in found[:3]
    assert "TMPV.NS" in found[:3]


# -- ranking ----------------------------------------------------------------


def test_an_exact_ticker_wins_outright():
    assert _symbols("RELIANCE")[0] == "RELIANCE.NS"
    assert _symbols("TMPV")[0] == "TMPV.NS"


def test_the_company_itself_outranks_companies_merely_containing_the_word():
    # Infosys Limited must beat HCL Infosystems and EFC (I) Limited.
    assert _symbols("infosys")[0] == "INFY.NS"


def test_a_single_letter_name_word_does_not_match_everything():
    # The "(I)" in "EFC (I) Limited" once prefix-matched any query starting
    # with I, burying real matches under noise.
    assert "EFCIL.NS" not in _symbols("infosys")[:3]


def test_multi_word_queries_prefer_the_tightest_match():
    assert _symbols("hdfc bank")[0] == "HDFCBANK.NS"
    assert _symbols("tata chemicals")[0] == "TATACHEM.NS"


def test_search_is_case_and_spacing_insensitive():
    assert _symbols("  ReLiAnCe  ")[0] == "RELIANCE.NS"


def test_nonsense_returns_nothing_rather_than_a_bad_guess():
    assert _find("zzzzqqqq") == []


def test_empty_query_returns_nothing():
    assert _find("") == []
    assert _find("   ") == []


def test_limit_is_respected():
    assert len(_find("tata", limit=2)) == 2


# -- exchange tickers -------------------------------------------------------


def test_every_match_offers_both_exchange_tickers():
    match = _find("TMPV")[0]
    assert match.tickers == {"NSE": "TMPV.NS", "BSE": "TMPV.BO"}


def test_tickers_for_handles_a_bare_root_or_either_suffix():
    expected = {"NSE": "TMPV.NS", "BSE": "TMPV.BO"}
    assert tickers_for("TMPV") == expected
    assert tickers_for("TMPV.NS") == expected
    assert tickers_for("TMPV.BO") == expected


def test_normalise_query_strips_a_suffix_typed_onto_a_name():
    assert normalise_query("Tata Motors Ltd.ns") == "Tata Motors Ltd"
    assert normalise_query("RELIANCE.BO") == "RELIANCE"
    assert normalise_query("Reliance Industries") == "Reliance Industries"


# -- fallback ---------------------------------------------------------------


def test_falls_back_to_provider_search_when_the_master_has_nothing():
    # ETFs use INF-series ISINs and are absent from NSE's equity master.
    from app.symbols import Resolution

    calls = []

    def fake_search(name):
        calls.append(name)
        return Resolution(symbol="NIFTYBEES.NS", name="Nippon India ETF", source="search")

    results = search(
        "nippon nifty bees", master=MASTER, remote_searcher=fake_search, use_remote=True
    )

    assert calls == ["nippon nifty bees"]
    assert results[0].symbol == "NIFTYBEES.NS"
    assert results[0].source == "search"
    assert results[0].tickers == {"NSE": "NIFTYBEES.NS", "BSE": "NIFTYBEES.BO"}


def test_the_fallback_is_not_consulted_when_the_master_matched():
    def explode(name):  # pragma: no cover - must never run
        raise AssertionError("remote search should not be called")

    assert search(
        "reliance", master=MASTER, remote_searcher=explode, use_remote=True
    )[0].symbol == "RELIANCE.NS"


# -- API --------------------------------------------------------------------


def _client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


def test_search_endpoint_returns_ranked_matches(monkeypatch):
    from app import symbols

    monkeypatch.setattr(symbols, "load_equity_master", lambda *a, **k: MASTER)

    response = _client().get("/api/symbols/search", params={"q": "tata motors"})
    assert response.status_code == 200
    body = response.json()

    assert {"TMPV.NS", "TMCV.NS"} <= {m["symbol"] for m in body}
    assert body[0]["tickers"]["BSE"].endswith(".BO")


def test_search_endpoint_rejects_an_empty_query():
    assert _client().get("/api/symbols/search", params={"q": ""}).status_code == 422
