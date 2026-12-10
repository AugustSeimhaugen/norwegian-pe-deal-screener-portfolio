"""Presentation helpers shared by Streamlit views and export code.

This module deliberately has no Streamlit dependency, so formatting and CSV
helpers can be reused or tested without executing the application.
"""

from __future__ import annotations

from datetime import date
from urllib.parse import urlparse

import pandas as pd

from src.scoring import RegistryScore, calculate_registry_score


def format_registry_flag(value: object) -> str:
    if pd.isna(value):
        return "Unknown"
    return "Yes" if bool(value) else "No"


def format_date(value: object) -> str:
    if value is None or pd.isna(value) or not str(value).strip():
        return "—"
    return str(value)


def format_website(value: object) -> str | None:
    if value is None or pd.isna(value) or not str(value).strip():
        return None
    website = str(value).strip()
    parsed = urlparse(website)
    return website if parsed.scheme else f"https://{website}"


def company_status(row: pd.Series | dict[str, object]) -> str:
    def flag_value(field: str) -> bool | None:
        value = row.get(field)
        if value is None or pd.isna(value):
            return None
        return int(value) == 1

    flags = {
        field: flag_value(field)
        for field in (
            "is_bankrupt",
            "is_under_liquidation",
            "is_under_forced_liquidation",
        )
    }
    if flags["is_bankrupt"] is True:
        return "Bankrupt"
    if flags["is_under_forced_liquidation"] is True:
        return "Forced liquidation/dissolution"
    if flags["is_under_liquidation"] is True:
        return "Under liquidation"
    if all(value is False for value in flags.values()):
        return "No distress flags"
    return "Distress status unknown"


def registry_scores_for_frame(
    frame: pd.DataFrame,
    *,
    as_of_date: date | None = None,
) -> list[RegistryScore]:
    """Calculate scores only for rows already loaded from SQLite."""

    reference_date = as_of_date or date.today()
    return [
        calculate_registry_score(row, as_of_date=reference_date)
        for row in frame.to_dict(orient="records")
    ]


def format_results_frame(
    frame: pd.DataFrame,
    shortlisted_org_numbers: set[str] | None = None,
    *,
    as_of_date: date | None = None,
) -> pd.DataFrame:
    if frame.empty:
        return frame
    scores = registry_scores_for_frame(frame, as_of_date=as_of_date)
    shortlisted = shortlisted_org_numbers or set()
    result = pd.DataFrame(
        {
            "Organisation number": frame["org_number"],
            "Company name": frame["name"],
            "Registry score": [score.total_score for score in scores],
            "Shortlisted": frame["org_number"].map(
                lambda value: "Yes" if str(value) in shortlisted else ""
            ),
            "Form": frame["org_form_code"],
            "Municipality": frame["municipality"],
            "County": frame["county"],
            "NACE": frame["nace_code"],
            "Industry": frame["nace_description"],
            "Registered": frame["registered_date"],
            "VAT": frame["is_vat_registered"].map(format_registry_flag),
            "Employee signal": frame["is_employer"].map(format_registry_flag),
            "Status": frame.apply(company_status, axis=1),
        }
    )
    return result.fillna("—")


def format_export_frame(
    frame: pd.DataFrame,
    *,
    as_of_date: date | None = None,
) -> pd.DataFrame:
    result = frame.copy()
    scores = registry_scores_for_frame(frame, as_of_date=as_of_date)
    for column in (
        "is_vat_registered",
        "is_employer",
        "is_bankrupt",
        "is_under_liquidation",
        "is_under_forced_liquidation",
    ):
        result[column] = result[column].map(format_registry_flag)
    result["status"] = frame.apply(company_status, axis=1)
    result["registry_screening_score"] = [score.total_score for score in scores]
    result["registry_score_breakdown"] = [score.breakdown_text for score in scores]
    return result.rename(
        columns={
            "org_number": "organisation_number",
            "is_employer": "has_registered_employee_count",
        }
    )
