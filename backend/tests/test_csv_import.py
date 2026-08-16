from app.csv_import import parse_transactions_csv


def test_parses_zerodha_style_headers():
    csv_bytes = (
        b"Trade Date,Tradingsymbol,Trade Type,Qty.,Avg Price\n"
        b"01-01-2025,TCS,buy,10,3200.50\n"
        b"15-02-2025,TCS,sell,4,3400\n"
    )
    parsed, skipped = parse_transactions_csv(csv_bytes)
    assert skipped == []
    assert len(parsed) == 2
    assert parsed[0].symbol == "TCS"
    assert parsed[0].type == "buy"
    assert parsed[1].quantity == 4


def test_skips_bad_rows_but_keeps_good_ones():
    csv_bytes = (
        b"date,symbol,type,quantity,price\n"
        b"2025-01-01,INFY,buy,10,1500\n"
        b"not-a-date,INFY,buy,10,1500\n"
        b"2025-02-01,INFY,hold,10,1500\n"
    )
    parsed, skipped = parse_transactions_csv(csv_bytes)
    assert len(parsed) == 1
    assert len(skipped) == 2


def test_missing_required_columns_reports_clearly():
    csv_bytes = b"foo,bar\n1,2\n"
    parsed, skipped = parse_transactions_csv(csv_bytes)
    assert parsed == []
    assert "could not find columns" in skipped[0]
