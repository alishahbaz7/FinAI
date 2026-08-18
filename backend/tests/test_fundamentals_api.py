"""API tests for the fundamentals endpoint.

The engine's arithmetic is covered in test_fundamentals.py. This covers the
seam: that the posted shape maps onto `fundamentals.Period` without a field
being quietly dropped, that unavailable ratios survive serialisation as
null-plus-reason rather than as zero, and that the published definition list
is the same registry the computation uses.
"""

import pytest


def _client():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app)


# Two periods of ITC standalone results, trimmed to the lines the assertions
# need. Full figures and their provenance are in test_fundamentals.py.
ITC_PAYLOAD = {
    "company": "ITC Limited",
    "periods": [
        {
            "label": "FY23",
            "revenue": 70251.28,
            "gross_revenue": 69480.89,
            "other_income": 2437.61,
            "cogs": 33088.19,
            "employee_cost": 3569.46,
            "other_expenses": 9649.16,
            "depreciation": 1662.73,
            "finance_cost": 41.81,
            "exceptional_items": 72.87,
            "net_profit": 18753.31,
            "current_assets": 35203.44,
            "current_liabilities": 12415.62,
            "inventory": 10593.90,
            "trade_receivables": 2321.33,
            "total_assets": 82261.74,
            "total_equity": 67593.80,
            "borrowings": 4.54,
        },
        {
            "label": "FY24",
            "revenue": 70105.29,
            "gross_revenue": 69446.20,
            "other_income": 3538.28,
            "cogs": 31646.58,
            "employee_cost": 3732.23,
            "other_expenses": 10247.87,
            "depreciation": 1647.82,
            "finance_cost": 45.73,
            "exceptional_items": -7.57,
            "net_profit": 20421.97,
            "current_assets": 36070.67,
            "current_liabilities": 12415.61,
            "inventory": 12631.51,
            "trade_receivables": 3311.45,
            "total_assets": 87327.60,
            "total_equity": 72233.30,
            "borrowings": 3.28,
        },
    ],
}


def post(payload=None):
    return _client().post("/api/fundamentals", json=payload or ITC_PAYLOAD)


def ratio(body, key):
    return next(r for r in body["ratios"] if r["key"] == key)


def test_the_endpoint_reproduces_itcs_disclosed_ratios():
    response = post()
    assert response.status_code == 200
    body = response.json()

    assert body["company"] == "ITC Limited"
    assert body["periods"] == ["FY23", "FY24"]
    assert ratio(body, "current_ratio")["latest"] == pytest.approx(2.91, abs=0.01)
    assert ratio(body, "roe")["latest"] == pytest.approx(29.22, abs=0.02)
    assert ratio(body, "inventory_turnover")["latest"] == pytest.approx(5.98, abs=0.01)


def test_every_ratio_is_served_with_the_definition_that_produced_it():
    body = post().json()
    for row in body["ratios"]:
        assert row["numerator"] and row["denominator"]
        assert row["better"] in ("higher", "lower", "context")
        assert row["unit"] in ("x", "%", "days")


def test_an_unavailable_ratio_serialises_as_null_with_a_reason_not_zero():
    # The distinction the whole engine turns on: FY23 has no opening balance
    # to average against, which is not the same as a ratio of zero.
    body = post().json()
    first = ratio(body, "roe")["values"][0]
    assert first["period"] == "FY23"
    assert first["value"] is None
    assert "prior period" in first["reason"]


def test_families_are_returned_in_reading_order():
    body = post().json()
    assert body["families"][:3] == ["Liquidity", "Profitability", "Leverage & Solvency"]


def test_dupont_and_flags_are_included():
    body = post().json()
    assert body["dupont"][-1]["roe_pct"] == pytest.approx(29.22, abs=0.05)
    titles = [f["title"] for f in body["flags"]]
    assert "Ratios do not travel across industries" in titles


def test_line_trends_carry_growth_over_the_span():
    body = post().json()
    revenue = next(t for t in body["line_trends"] if t["name"] == "Revenue")
    assert revenue["values"] == [70251.28, 70105.29]
    # Revenue was flat year on year; profit was not.
    assert revenue["change_pct"] == pytest.approx(-0.21, abs=0.01)


def test_duplicate_period_labels_are_rejected():
    payload = {
        "company": "Confused Co",
        "periods": [{"label": "FY24", "revenue": 100.0}, {"label": "FY24", "revenue": 110.0}],
    }
    response = post(payload)
    assert response.status_code == 422
    assert "unique" in response.json()["detail"]


def test_an_empty_period_list_is_rejected_by_validation():
    response = post({"company": "Nobody", "periods": []})
    assert response.status_code == 422


def test_a_single_period_still_returns_what_it_can():
    response = post({"company": "Solo Co", "periods": [
        {"label": "FY24", "revenue": 1000.0, "current_assets": 300.0,
         "current_liabilities": 150.0, "inventory": 100.0},
    ]})
    assert response.status_code == 200
    body = response.json()
    assert ratio(body, "current_ratio")["latest"] == pytest.approx(2.0)
    # Average-denominator ratios cannot exist with one period.
    assert ratio(body, "roe")["latest"] is None
    assert "not by omission" in body["note"]


def test_the_definitions_endpoint_publishes_the_same_registry_that_computes():
    from app import fundamentals

    response = _client().get("/api/fundamentals/definitions")
    assert response.status_code == 200
    published = response.json()

    flat = {row["key"]: row for rows in published.values() for row in rows}
    assert len(flat) == len(fundamentals.DEFINITIONS)
    for definition in fundamentals.DEFINITIONS:
        assert flat[definition.key]["numerator"] == definition.numerator
        assert flat[definition.key]["denominator"] == definition.denominator


def test_the_definitions_endpoint_documents_the_two_inventory_turnover_bases():
    published = _client().get("/api/fundamentals/definitions").json()
    efficiency = {row["key"]: row for row in published["Efficiency"]}
    assert "Average Inventory" in efficiency["inventory_turnover"]["denominator"]
    assert efficiency["inventory_turnover"]["numerator"] == "Revenue"
    assert efficiency["inventory_turnover_cogs"]["numerator"] == "Cost of Goods Sold"
