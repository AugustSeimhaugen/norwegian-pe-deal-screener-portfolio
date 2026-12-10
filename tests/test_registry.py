from __future__ import annotations

import pandas as pd
import pytest

from src.database import (
    COMPANY_COLUMNS,
    FINANCIAL_COLUMNS,
    add_to_shortlist,
    get_company,
    get_financials,
    get_shortlist_entry,
    replace_companies,
    upsert_financials,
)
from src.registry import LocalCompanyNotFoundError, refresh_company_registry


TIMESTAMP = "2026-08-08T10:00:00+00:00"


class FakeRegistryClient:
    def __init__(self, updates: dict[str, object]) -> None:
        self.updates = updates
        self.org_numbers: list[str] = []

    def fetch_company(self, org_number: str) -> dict[str, object]:
        self.org_numbers.append(org_number)
        return dict(self.updates)


def company_row() -> dict[str, object]:
    row = {column: None for column in COMPANY_COLUMNS}
    row.update(
        {
            "org_number": "123456789",
            "name": "ALPHA EKSEMPEL AS",
            "org_form_code": "AS",
            "nace_code": "62.010",
            "nace_description": "Keep this imported description",
            "postal_address": "Keep this imported postal address",
            "is_bankrupt": 0,
            "is_under_liquidation": 0,
            "is_under_forced_liquidation": 0,
            "last_updated_at": TIMESTAMP,
        }
    )
    return row


def financial_row() -> dict[str, object]:
    row = {column: None for column in FINANCIAL_COLUMNS}
    row.update(
        {
            "org_number": "123456789",
            "period_start": "2025-01-01",
            "period_end": "2025-12-31",
            "accounting_year": 2025,
            "account_type": "SELSKAP",
            "revenue": 1_000_000,
            "source": "Mocked official response",
            "retrieved_at": TIMESTAMP,
        }
    )
    return row


def test_registry_refresh_merges_company_and_preserves_related_data(tmp_path) -> None:
    database = tmp_path / "registry-refresh.sqlite3"
    replace_companies([pd.DataFrame([company_row()])], TIMESTAMP, database)
    add_to_shortlist(
        "123456789",
        notes="Preserve shortlist note",
        deal_status="Contact",
        db_path=database,
    )
    upsert_financials([financial_row()], database)
    client = FakeRegistryClient(
        {
            "name": "ALPHA EKSEMPEL HOLDING AS",
            "municipality": "SANDNES",
            "municipality_number": "1108",
            "is_vat_registered": 0,
            "last_updated_at": "2026-09-01T10:00:00+00:00",
        }
    )

    updates = refresh_company_registry(
        "123456789",
        client=client,  # type: ignore[arg-type]
        db_path=database,
    )

    company = get_company("123456789", database)
    assert company is not None
    assert client.org_numbers == ["123456789"]
    assert company["name"] == "ALPHA EKSEMPEL HOLDING AS"
    assert company["municipality"] == "SANDNES"
    assert company["county_number"] == "11"
    assert company["county"] == "Rogaland"
    assert company["is_vat_registered"] == 0
    assert company["nace_description"] == "Keep this imported description"
    assert company["postal_address"] == "Keep this imported postal address"
    assert updates["county_number"] == "11"

    shortlist = get_shortlist_entry("123456789", database)
    assert shortlist is not None
    assert shortlist["notes"] == "Preserve shortlist note"
    assert shortlist["deal_status"] == "Contact"
    cached_financials = get_financials("123456789", database)
    assert len(cached_financials) == 1
    assert cached_financials.iloc[0]["revenue"] == 1_000_000


def test_registry_refresh_refuses_to_insert_outside_local_inventory(tmp_path) -> None:
    database = tmp_path / "missing-company.sqlite3"
    client = FakeRegistryClient(
        {
            "name": "NOT IMPORTED AS",
            "last_updated_at": "2026-09-01T10:00:00+00:00",
        }
    )

    with pytest.raises(LocalCompanyNotFoundError, match="not present"):
        refresh_company_registry(
            "123456789",
            client=client,  # type: ignore[arg-type]
            db_path=database,
        )

    assert get_company("123456789", database) is None
