"""Fetch and normalize a small, attributable slice of SEC company facts."""

from __future__ import annotations

import json
import os
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen


DEFAULT_CIK = "0000320193"  # Apple Inc.
DEFAULT_TICKER = "AAPL"
SEC_API_ROOT = "https://data.sec.gov/api/xbrl/companyfacts"
REVENUE_CONCEPTS = (
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "Revenues",
)


def parse_annual_revenue(document: dict, *, cik: str = DEFAULT_CIK, ticker: str = DEFAULT_TICKER) -> list[dict]:
    """Select the latest filed annual 10-K value for each fiscal period."""
    entity = document.get("entityName")
    if not isinstance(entity, str) or not entity.strip():
        raise ValueError("SEC Company Facts response has no entity name")

    us_gaap = ((document.get("facts") or {}).get("us-gaap") or {})
    concept_name = next((name for name in REVENUE_CONCEPTS if name in us_gaap), None)
    if concept_name is None:
        raise ValueError("SEC Company Facts response has no supported revenue concept")

    fact = us_gaap[concept_name]
    candidates = []
    for unit, facts in (fact.get("units") or {}).items():
        if unit not in {"USD", "usd"}:
            continue
        for item in facts:
            if item.get("form") != "10-K" or item.get("fp") != "FY":
                continue
            start, end, filed, accession = (item.get(key) for key in ("start", "end", "filed", "accn"))
            if not all(isinstance(value, str) and value for value in (start, end, filed, accession)):
                continue
            try:
                start_date, end_date = date.fromisoformat(start), date.fromisoformat(end)
                filed_date = date.fromisoformat(filed)
                value = int(item["val"])
            except (KeyError, TypeError, ValueError):
                continue
            duration = (end_date - start_date).days
            if not 330 <= duration <= 400 or value <= 0:
                continue
            candidates.append({
                "cik": cik,
                "company_name": entity.strip(),
                "ticker": ticker,
                # Comparative facts can carry the filing's current `fy` even
                # when they describe an earlier period. Use period end year.
                "fiscal_year": end_date.year,
                "period_start": start_date.isoformat(),
                "period_end": end_date.isoformat(),
                "filing_date": filed_date.isoformat(),
                "form": "10-K",
                "accession_number": accession,
                "revenue_concept": concept_name,
                "revenue_usd": value,
                "source_url": f"{SEC_API_ROOT}/CIK{cik}.json",
            })

    # Prefer the filing whose fiscal year matches the fact period, then the
    # most recently filed version when SEC reports comparative values again.
    by_period: dict[str, dict] = {}
    for row in candidates:
        key = row["period_end"]
        old = by_period.get(key)
        rank = (row["filing_date"][:4] == str(row["fiscal_year"]), row["filing_date"])
        old_rank = (
            old["filing_date"][:4] == str(old["fiscal_year"]), old["filing_date"]
        ) if old else None
        if old is None or rank > old_rank:
            by_period[key] = row

    rows = sorted(by_period.values(), key=lambda row: row["period_end"], reverse=True)[:6]
    if not rows:
        raise ValueError("SEC response contained no annual 10-K revenue values")
    return sorted(rows, key=lambda row: row["period_end"])


def fetch_annual_revenue() -> list[dict]:
    """Fetch one public SEC API document; no login or API key is used."""
    cik = os.environ.get("SEC_COMPANY_CIK", DEFAULT_CIK).strip().zfill(10)
    ticker = os.environ.get("SEC_COMPANY_TICKER", DEFAULT_TICKER).strip().upper()
    user_agent = os.environ.get(
        "SEC_USER_AGENT",
        "KairosMetadataLineageDemo/1.0 (https://data-lineage-engine-5i2x.vercel.app)",
    ).strip()
    if not user_agent:
        raise ValueError("SEC_USER_AGENT must identify the demo application")
    url = f"{SEC_API_ROOT}/CIK{cik}.json"
    request = Request(url, headers={"User-Agent": user_agent, "Accept": "application/json"})
    with urlopen(request, timeout=30) as response:
        raw_document = response.read()
    document = json.loads(raw_document.decode("utf-8"))
    snapshot_path = Path(os.environ.get(
        "SEC_RAW_SNAPSHOT_PATH",
        "/opt/airflow/sec-source/apple_companyfacts.json",
    ))
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = snapshot_path.with_suffix(snapshot_path.suffix + ".tmp")
    temporary_path.write_bytes(raw_document)
    temporary_path.replace(snapshot_path)
    return parse_annual_revenue(document, cik=cik, ticker=ticker)


def upsert_annual_revenue(cursor, rows: list[dict]) -> None:
    """Write normalized public filing facts idempotently to the warehouse."""
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS raw_enterprise.sec_company_annual_revenue (
            cik TEXT NOT NULL,
            company_name TEXT NOT NULL,
            ticker TEXT NOT NULL,
            fiscal_year INTEGER NOT NULL,
            period_start DATE NOT NULL,
            period_end DATE NOT NULL,
            filing_date DATE NOT NULL,
            form TEXT NOT NULL,
            accession_number TEXT NOT NULL,
            revenue_concept TEXT NOT NULL,
            revenue_usd NUMERIC(20, 2) NOT NULL,
            source_url TEXT NOT NULL,
            fetched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
            PRIMARY KEY (cik, fiscal_year, period_end)
        )
        """
    )
    cursor.executemany(
        """
        INSERT INTO raw_enterprise.sec_company_annual_revenue
            (cik, company_name, ticker, fiscal_year, period_start, period_end,
             filing_date, form, accession_number, revenue_concept, revenue_usd, source_url, fetched_at)
        VALUES (%(cik)s, %(company_name)s, %(ticker)s, %(fiscal_year)s,
                %(period_start)s, %(period_end)s, %(filing_date)s, %(form)s,
                %(accession_number)s, %(revenue_concept)s, %(revenue_usd)s,
                %(source_url)s, now())
        ON CONFLICT (cik, fiscal_year, period_end) DO UPDATE SET
            company_name = EXCLUDED.company_name,
            ticker = EXCLUDED.ticker,
            period_start = EXCLUDED.period_start,
            filing_date = EXCLUDED.filing_date,
            form = EXCLUDED.form,
            accession_number = EXCLUDED.accession_number,
            revenue_concept = EXCLUDED.revenue_concept,
            revenue_usd = EXCLUDED.revenue_usd,
            source_url = EXCLUDED.source_url,
            fetched_at = now()
        """,
        rows,
    )
