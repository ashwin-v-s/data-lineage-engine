import sys
from pathlib import Path

import pytest

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "demo-authenticated-ingestion" / "runtime" / "airflow" / "dags"),
)
from sec_companyfacts import parse_annual_revenue


def _document():
    return {
        "entityName": "Example Public Company",
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {"start": "2022-10-01", "end": "2023-09-30", "filed": "2023-11-01", "fy": 2023, "fp": "FY", "form": "10-K", "accn": "0000000000-23-000001", "val": 100},
                            {"start": "2023-10-01", "end": "2024-09-30", "filed": "2024-11-01", "fy": 2024, "fp": "FY", "form": "10-K", "accn": "0000000000-24-000001", "val": 120},
                            {"start": "2022-10-01", "end": "2023-09-30", "filed": "2024-11-01", "fy": 2024, "fp": "FY", "form": "10-K", "accn": "0000000000-24-000001", "val": 100},
                            {"start": "2024-10-01", "end": "2025-09-30", "filed": "2025-11-01", "fy": 2025, "fp": "FY", "form": "10-K", "accn": "0000000000-25-000001", "val": 140},
                            {"start": "2025-10-01", "end": "2025-12-31", "filed": "2026-02-01", "fy": 2026, "fp": "Q1", "form": "10-Q", "accn": "0000000000-26-000001", "val": 45},
                        ]
                    }
                }
            }
        },
    }


def test_parses_annual_sec_revenue_and_deduplicates_comparative_facts():
    rows = parse_annual_revenue(_document(), cik="0000000001", ticker="TEST")
    assert [row["fiscal_year"] for row in rows] == [2023, 2024, 2025]
    assert rows[0]["revenue_usd"] == 100
    assert rows[0]["accession_number"] == "0000000000-23-000001"
    assert all(row["source_url"].endswith("CIK0000000001.json") for row in rows)


def test_rejects_sec_payload_without_supported_revenue_facts():
    with pytest.raises(ValueError, match="no supported revenue concept"):
        parse_annual_revenue({"entityName": "Example", "facts": {"us-gaap": {}}})
