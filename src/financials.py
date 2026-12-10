"""On-demand refresh orchestration for cached Brreg financial records."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from src.brreg_financial_api import (
    AccountType,
    BrregFinancialApiClient,
    FinancialApiError,
    FinancialRecord,
)
from src.config import DATABASE_PATH
from src.database import upsert_financials


@dataclass(frozen=True)
class ShortlistFinancialRefresh:
    requested_companies: int
    refreshed_companies: int
    unavailable_companies: tuple[str, ...]
    records_cached: int
    errors: tuple[str, ...]


def refresh_company_financials(
    org_number: str,
    *,
    year: int | None = None,
    account_type: AccountType | None = None,
    client: BrregFinancialApiClient | None = None,
    db_path: str | Path = DATABASE_PATH,
) -> list[FinancialRecord]:
    """Fetch and cache only the explicitly requested company's accounts."""

    api_client = client or BrregFinancialApiClient()
    records = api_client.fetch_financials(
        org_number,
        year=year,
        account_type=account_type,
    )
    upsert_financials(
        (record.to_database_row() for record in records),
        db_path=db_path,
    )
    return records


def refresh_shortlist_financials(
    org_numbers: list[str] | tuple[str, ...],
    *,
    client: BrregFinancialApiClient | None = None,
    db_path: str | Path = DATABASE_PATH,
) -> ShortlistFinancialRefresh:
    """Refresh a bounded, user-selected shortlist one company at a time."""

    api_client = client or BrregFinancialApiClient()
    normalized_org_numbers = tuple(dict.fromkeys(str(value) for value in org_numbers))
    refreshed_companies = 0
    records_cached = 0
    unavailable: list[str] = []
    errors: list[str] = []

    for org_number in normalized_org_numbers:
        try:
            records = refresh_company_financials(
                org_number,
                client=api_client,
                db_path=db_path,
            )
        except FinancialApiError as error:
            errors.append(f"{org_number}: {error}")
            continue
        if not records:
            unavailable.append(org_number)
            continue
        refreshed_companies += 1
        records_cached += len(records)

    return ShortlistFinancialRefresh(
        requested_companies=len(normalized_org_numbers),
        refreshed_companies=refreshed_companies,
        unavailable_companies=tuple(unavailable),
        records_cached=records_cached,
        errors=tuple(errors),
    )
