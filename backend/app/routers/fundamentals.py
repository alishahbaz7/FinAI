"""Ratio analysis over posted financial statements.

Statements are posted rather than scraped. Screener.in has no public API and
its terms do not permit automated collection, so the deliberate design is a
paste-or-upload path: you supply the numbers from an annual report or a
Screener export, and the engine computes, trends, and flags them. That also
means the ratios can be checked against the issuer's own disclosures, which
is what the tests do.

`GET /definitions` exists so the ratio list is discoverable without running
an analysis — it is the same registry the computation uses, so the
documented numerator can never drift from the computed one.
"""

from fastapi import APIRouter, HTTPException

from app import fundamentals
from app.models import (
    DuPontRead,
    FlagRead,
    FundamentalReport,
    LineTrendRead,
    RatioRead,
    RatioValueRead,
    StatementsIn,
)

router = APIRouter(prefix="/api/fundamentals", tags=["fundamentals"])


@router.get("/definitions")
def ratio_definitions() -> dict[str, list[dict[str, str]]]:
    """Every ratio the engine computes, grouped by family.

    Served from `fundamentals.DEFINITIONS` itself rather than a hand-kept
    copy, so what is documented here is by construction what is computed.
    """
    grouped: dict[str, list[dict[str, str]]] = {family: [] for family in fundamentals.FAMILY_ORDER}
    for definition in fundamentals.DEFINITIONS:
        grouped.setdefault(definition.family, []).append(
            {
                "key": definition.key,
                "name": definition.name,
                "unit": definition.unit,
                "numerator": definition.numerator,
                "denominator": definition.denominator,
                "better": definition.better,
                "note": definition.note,
            }
        )
    return {family: rows for family, rows in grouped.items() if rows}


@router.post("", response_model=FundamentalReport)
def analyse_statements(payload: StatementsIn) -> FundamentalReport:
    """Compute every available ratio, trend, and flag for the periods given.

    Periods must be ordered oldest first: ratios struck against an average
    balance read the previous period as their opening balance, so the order
    is load bearing. Duplicate labels are rejected rather than silently
    producing two identically-named columns.
    """
    labels = [p.label for p in payload.periods]
    if len(set(labels)) != len(labels):
        raise HTTPException(
            status_code=422,
            detail="period labels must be unique — they identify the columns in the output",
        )

    periods = [
        fundamentals.Period(**period.model_dump())
        for period in payload.periods
    ]

    try:
        result = fundamentals.analyse(payload.company, periods)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    return FundamentalReport(
        company=result.company,
        periods=result.periods,
        families=list(result.by_family().keys()),
        ratios=[
            RatioRead(
                key=r.key,
                name=r.name,
                family=r.family,
                unit=r.unit,
                numerator=r.numerator,
                denominator=r.denominator,
                better=r.better,
                values=[RatioValueRead(period=v.period, value=v.value, reason=v.reason)
                        for v in r.values],
                latest=r.latest,
                change=r.change,
                trend=r.trend,
                note=r.note,
            )
            for r in result.ratios
        ],
        line_trends=[LineTrendRead(**t.__dict__) for t in result.line_trends],
        dupont=[DuPontRead(**d.__dict__) for d in result.dupont],
        flags=[FlagRead(**f.__dict__) for f in result.flags],
        note=result.note,
    )
