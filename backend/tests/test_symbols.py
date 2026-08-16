import pytest

from app import symbols
from app.symbols import Resolution

# Two real rows from NSE's published master, including the ISIN that appears
# in the sample stock statement.
MASTER_CSV = (
    b"SYMBOL,NAME OF COMPANY, SERIES, DATE OF LISTING, PAID UP VALUE, MARKET LOT, ISIN NUMBER, FACE VALUE\n"
    b"JAICORPLTD,Jai Corp Limited,EQ,26-NOV-1997,1,1,INE070D01027,1\n"
    b"RELIANCE,Reliance Industries Limited,EQ,29-NOV-1995,10,1,INE002A01018,10\n"
)


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(symbols, "DATA_DIR", tmp_path)
    monkeypatch.setattr(symbols, "EQUITY_MASTER_FILE", tmp_path / "nse_equity_master.csv")
    monkeypatch.setattr(symbols, "OVERRIDES_FILE", tmp_path / "symbol_overrides.json")
    yield


def fake_downloader(url: str) -> bytes:
    return MASTER_CSV


def test_parses_master_despite_padded_header_labels():
    # The published file's headers carry leading spaces (" SERIES"), so the
    # parser must normalise rather than match literally.
    table = symbols._parse_equity_master(MASTER_CSV)
    assert table["INE070D01027"] == ("JAICORPLTD", "Jai Corp Limited")
    assert table["INE002A01018"][0] == "RELIANCE"


def test_refresh_writes_cache_and_reports_count():
    assert symbols.refresh_equity_master(fake_downloader) == 2
    assert symbols.EQUITY_MASTER_FILE.exists()


def test_resolves_isin_to_nse_ticker():
    master = symbols._parse_equity_master(MASTER_CSV)
    result = symbols.resolve(name="JAI CORP LIMITED", isin="INE070D01027", master=master)

    assert result == Resolution(symbol="JAICORPLTD.NS", name="Jai Corp Limited", source="isin")


def test_isin_lookup_is_case_and_whitespace_tolerant():
    master = symbols._parse_equity_master(MASTER_CSV)
    result = symbols.resolve(isin="  ine070d01027 ", master=master)
    assert result is not None and result.symbol == "JAICORPLTD.NS"


def test_falls_back_to_name_search_when_isin_is_absent_from_master():
    # ETFs use INF-series ISINs and aren't in the equity master, so they must
    # fall through to search.
    master = symbols._parse_equity_master(MASTER_CSV)
    searched: list[str] = []

    def searcher(name):
        searched.append(name)
        return Resolution(symbol="GOLDBEES.NS", name="NIP IND ETF GOLD BEES", source="search")

    result = symbols.resolve(
        name="NIP IND ETF GOLD BEES", isin="INF204KB17I5", master=master, searcher=searcher
    )
    assert searched == ["NIP IND ETF GOLD BEES"]
    assert result.symbol == "GOLDBEES.NS"
    assert result.source == "search"


def test_override_beats_isin_lookup():
    master = symbols._parse_equity_master(MASTER_CSV)
    symbols.set_override("INE070D01027", "SOMETHINGELSE.NS")

    result = symbols.resolve(name="JAI CORP LIMITED", isin="INE070D01027", master=master)
    assert result.symbol == "SOMETHINGELSE.NS"
    assert result.source == "override"


def test_override_can_be_keyed_by_name():
    symbols.set_override("WEIRD BROKER NAME", "RELIANCE.NS")
    result = symbols.resolve(name="weird broker name", master={})
    assert result.symbol == "RELIANCE.NS"


def test_returns_none_when_nothing_resolves():
    assert symbols.resolve(name="NOT A REAL THING", master={}, use_search=False) is None


def test_missing_master_file_yields_empty_map_not_an_error():
    assert symbols.load_equity_master(allow_refresh=False) == {}


def test_refresh_failure_falls_back_to_stale_cache():
    symbols.refresh_equity_master(fake_downloader)

    def failing_downloader(url):
        raise ConnectionError("NSE unreachable")

    # A failed refresh should still serve the cached copy rather than wipe it.
    table = symbols.load_equity_master(downloader=failing_downloader)
    assert table["INE070D01027"][0] == "JAICORPLTD"


def test_corrupt_overrides_file_is_ignored():
    symbols.OVERRIDES_FILE.write_text("{not json")
    assert symbols.load_overrides() == {}
