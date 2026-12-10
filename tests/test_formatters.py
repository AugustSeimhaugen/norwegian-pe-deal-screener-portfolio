from __future__ import annotations

from datetime import date

import pandas as pd

from src.formatters import (
    company_status,
    format_export_frame,
    format_results_frame,
    format_website,
)


def result_frame() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "org_number": "123456789",
                "name": "ALPHA AS",
                "org_form_code": "AS",
                "municipality": "OSLO",
                "county": "Oslo",
                "nace_code": "62.010",
                "nace_description": "Programmeringstjenester",
                "registered_date": "2000-01-01",
                "is_vat_registered": 1,
                "is_employer": 1,
                "is_bankrupt": 0,
                "is_under_liquidation": 0,
                "is_under_forced_liquidation": 0,
                "website": "alpha.no",
            }
        ]
    )


def test_result_and_export_formatters_include_revised_score() -> None:
    frame = result_frame()

    results = format_results_frame(
        frame,
        {"123456789"},
        as_of_date=date(2026, 8, 28),
    )
    exported = format_export_frame(frame, as_of_date=date(2026, 8, 28))

    assert results.iloc[0]["Registry score"] == 100
    assert results.iloc[0]["Shortlisted"] == "Yes"
    assert exported.iloc[0]["registry_screening_score"] == 100
    assert "Company age: +20" in exported.iloc[0]["registry_score_breakdown"]
    assert "Industry attractiveness: +20" in exported.iloc[0][
        "registry_score_breakdown"
    ]


def test_status_and_website_formatters_are_streamlit_independent() -> None:
    assert format_website("example.no") == "https://example.no"
    assert company_status(
        {
            "is_bankrupt": None,
            "is_under_liquidation": None,
            "is_under_forced_liquidation": None,
        }
    ) == "Distress status unknown"
