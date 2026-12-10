from __future__ import annotations

import json
from pathlib import Path

from src.brreg_financial_api import (
    FinancialApiError,
    FinancialRecord,
)
from src.database import get_financials, initialize_database
from src.financials import (
    refresh_company_financials,
    refresh_shortlist_financials,
)


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "regnskapsregister_financials.json"


def financial_record(org_number: str, *, year: int = 2025) -> FinancialRecord:
    return FinancialRecord(
        org_number=org_number,
        period_start=f"{year}-01-01",
        period_end=f"{year}-12-31",
        accounting_year=year,
        account_type="SELSKAP",
        currency="NOK",
        revenue=1_000_000,
        operating_profit=100_000,
        annual_result=80_000,
        total_assets=750_000,
        equity=300_000,
        short_term_debt=200_000,
        long_term_debt=250_000,
        total_debt=450_000,
        interest_expense=20_000,
        employees=None,
        source_record_id="123",
        source="Brønnøysundregistrene Regnskapsregister API",
        retrieved_at="2026-08-30T10:00:00+00:00",
        raw_json=json.dumps({"fixture": str(FIXTURE_PATH.name)}),
    )


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def fetch_financials(self, org_number, **kwargs):
        del kwargs
        self.calls.append(org_number)
        if org_number == "222222222":
            return []
        if org_number == "333333333":
            raise FinancialApiError("temporary failure")
        return [financial_record(org_number)]


def test_company_refresh_caches_records_on_demand(tmp_path) -> None:
    database = tmp_path / "financials.sqlite3"
    initialize_database(database)
    client = FakeClient()

    records = refresh_company_financials(
        "111111111",
        client=client,  # type: ignore[arg-type]
        db_path=database,
    )

    assert len(records) == 1
    assert client.calls == ["111111111"]
    cached = get_financials("111111111", database)
    assert cached["revenue"].tolist() == [1_000_000.0]


def test_shortlist_refresh_is_bounded_and_reports_partial_failures(tmp_path) -> None:
    database = tmp_path / "shortlist-financials.sqlite3"
    initialize_database(database)
    client = FakeClient()

    result = refresh_shortlist_financials(
        ("111111111", "222222222", "333333333", "111111111"),
        client=client,  # type: ignore[arg-type]
        db_path=database,
    )

    assert client.calls == ["111111111", "222222222", "333333333"]
    assert result.requested_companies == 3
    assert result.refreshed_companies == 1
    assert result.records_cached == 1
    assert result.unavailable_companies == ("222222222",)
    assert result.errors == ("333333333: temporary failure",)
