from __future__ import annotations

import sqlite3

import pandas as pd
import pytest

import src.database as database_module
from src.database import (
    COMPANY_COLUMNS,
    FINANCIAL_COLUMNS,
    CompanyFilters,
    add_to_shortlist,
    count_companies,
    count_shortlist,
    get_company,
    get_filter_options,
    get_financials,
    get_last_imported_at,
    get_latest_financials_for_org_numbers,
    get_shortlist_entry,
    initialize_database,
    list_shortlist,
    remove_from_shortlist,
    replace_companies,
    search_companies,
    upsert_financials,
    update_shortlist_entry,
)


TIMESTAMP = "2026-08-08T10:00:00+00:00"


def company_row(org_number: str, name: str, **values) -> dict[str, object]:
    row = {column: None for column in COMPANY_COLUMNS}
    row.update(
        {
            "org_number": org_number,
            "name": name,
            "is_bankrupt": 0,
            "is_under_liquidation": 0,
            "is_under_forced_liquidation": 0,
            "last_updated_at": TIMESTAMP,
        }
    )
    row.update(values)
    return row


@pytest.fixture
def company_database(tmp_path):
    database = tmp_path / "test.sqlite3"
    rows = [
        company_row(
            "123456789",
            "ALPHA EKSEMPEL AS",
            org_form_code="AS",
            org_form_description="Aksjeselskap",
            municipality="OSLO",
            municipality_number="0301",
            nace_code="62.010",
            nace_description="Programmeringstjenester",
            registered_date="2018-05-12",
            is_vat_registered=1,
            is_employer=1,
        ),
        company_row(
            "223456789",
            "BETA DISTRESSED AS",
            org_form_code="AS",
            municipality="BERGEN",
            municipality_number="4601",
            nace_code="62.010",
            registered_date="2000-01-01",
            is_vat_registered=1,
            is_employer=1,
            is_bankrupt=1,
        ),
        company_row(
            "323456789",
            "GAMMA ENK",
            org_form_code="ENK",
            municipality="OSLO",
            municipality_number="0301",
            nace_code="47.110",
            registered_date="2024-02-10",
            is_vat_registered=0,
            is_employer=0,
        ),
        company_row(
            "423456789",
            "DELTA AS",
            org_form_code="AS",
            municipality="TRONDHEIM",
            municipality_number="5001",
            nace_code="70.220",
            registered_date="2010-07-01",
            is_vat_registered=None,
            is_employer=None,
        ),
    ]
    replace_companies([pd.DataFrame(rows)], TIMESTAMP, database)
    return database


def test_replace_search_and_schema(company_database) -> None:
    assert get_last_imported_at(company_database) == TIMESTAMP
    result = search_companies("123", db_path=company_database)
    assert result.iloc[0]["name"] == "ALPHA EKSEMPEL AS"

    with sqlite3.connect(company_database) as connection:
        tables = {
            record[0]
            for record in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        indexes = {
            record[0]
            for record in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index'"
            )
        }
    assert {"companies", "shortlist", "metadata", "financials"}.issubset(tables)
    assert {
        "idx_companies_name_nocase",
        "idx_companies_municipality_number",
        "idx_companies_registered_date",
        "idx_companies_distress",
        "idx_companies_active_county_form_name",
        "idx_financials_org_period",
        "idx_financials_retrieved_at",
    }.issubset(indexes)

    with sqlite3.connect(company_database) as connection:
        financial_columns = {
            row[1] for row in connection.execute("PRAGMA table_info(financials)")
        }
    assert set(FINANCIAL_COLUMNS).issubset(financial_columns)


def test_all_requested_filters(company_database) -> None:
    filters = CompanyFilters(
        legal_forms=("AS",),
        county_numbers=("03", "50"),
        nace_codes=("62.010", "70.220"),
        registration_year_from=2010,
        registration_year_to=2020,
        vat_status="yes",
        employer_status="yes",
        exclude_distressed=True,
    )
    result = search_companies(filters, db_path=company_database)

    assert result["org_number"].tolist() == ["123456789"]
    assert count_companies(filters, company_database) == 1
    assert result.iloc[0]["county"] == "Oslo"


def test_municipality_unknown_status_sorting_and_pagination(company_database) -> None:
    oslo = CompanyFilters(municipality_numbers=("0301",))
    assert count_companies(oslo, company_database) == 2

    unknown_signals = CompanyFilters(vat_status="unknown", employer_status="unknown")
    assert count_companies(unknown_signals, company_database) == 1

    first_page = search_companies(
        CompanyFilters(),
        limit=2,
        offset=0,
        sort="name_desc",
        db_path=company_database,
    )
    second_page = search_companies(
        CompanyFilters(),
        limit=2,
        offset=2,
        sort="name_desc",
        db_path=company_database,
    )
    assert first_page["name"].tolist() == ["GAMMA ENK", "DELTA AS"]
    assert second_page["name"].tolist() == [
        "BETA DISTRESSED AS",
        "ALPHA EKSEMPEL AS",
    ]


def test_company_profile_and_filter_options(company_database) -> None:
    company = get_company("423456789", company_database)
    assert company is not None
    assert company["county_number"] == "50"
    assert company["county"] == "Trøndelag"

    options = get_filter_options(company_database)
    assert ("AS", "Aksjeselskap") in options["legal_forms"]
    assert ("0301", "OSLO") in options["municipalities"]
    assert options["year_bounds"] == (2000, 2024)


def test_invalid_sort_is_rejected(company_database) -> None:
    with pytest.raises(ValueError, match="Unsupported sort"):
        search_companies(CompanyFilters(), sort="DROP TABLE companies", db_path=company_database)


def test_shortlist_crud_notes_and_status(company_database) -> None:
    assert add_to_shortlist("123456789", db_path=company_database) is True
    assert add_to_shortlist("123456789", db_path=company_database) is False
    assert count_shortlist(company_database) == 1

    assert update_shortlist_entry(
        "123456789",
        notes="Founder outreach next week",
        deal_status="Contact",
        db_path=company_database,
    ) is True
    entry = get_shortlist_entry("123456789", company_database)
    assert entry is not None
    assert entry["notes"] == "Founder outreach next week"
    assert entry["deal_status"] == "Contact"
    assert entry["updated_at"] >= entry["created_at"]

    shortlist = list_shortlist(company_database)
    assert shortlist.iloc[0]["name"] == "ALPHA EKSEMPEL AS"
    assert shortlist.iloc[0]["deal_status"] == "Contact"

    with pytest.raises(ValueError, match="Unsupported deal status"):
        update_shortlist_entry(
            "123456789",
            notes="",
            deal_status="Won",  # type: ignore[arg-type]
            db_path=company_database,
        )

    assert remove_from_shortlist("123456789", company_database) is True
    assert remove_from_shortlist("123456789", company_database) is False
    assert count_shortlist(company_database) == 0


def test_shortlist_survives_company_refresh(company_database) -> None:
    add_to_shortlist(
        "123456789",
        notes="Preserve across refresh",
        deal_status="Review",
        db_path=company_database,
    )
    refreshed_row = company_row(
        "123456789",
        "ALPHA UPDATED AS",
        org_form_code="AS",
        municipality="OSLO",
        municipality_number="0301",
        is_vat_registered=1,
        is_employer=1,
        website="alpha.no",
    )

    replace_companies(
        [pd.DataFrame([refreshed_row])],
        "2026-08-28T10:00:00+00:00",
        company_database,
    )

    entry = get_shortlist_entry("123456789", company_database)
    assert entry is not None
    assert entry["notes"] == "Preserve across refresh"
    shortlist = list_shortlist(company_database)
    assert shortlist.iloc[0]["name"] == "ALPHA UPDATED AS"


def test_legacy_shortlist_schema_migrates_without_data_loss(tmp_path) -> None:
    database = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TABLE shortlist (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                org_number TEXT NOT NULL UNIQUE,
                notes TEXT,
                created_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            "INSERT INTO shortlist(org_number, notes, created_at) VALUES (?, ?, ?)",
            ("987654321", "Legacy note", TIMESTAMP),
        )
        connection.commit()

    initialize_database(database)

    with sqlite3.connect(database) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(shortlist)")
        }
        schema_version = connection.execute(
            "SELECT value FROM metadata WHERE key = 'schema_version'"
        ).fetchone()[0]
    entry = get_shortlist_entry("987654321", database)
    assert entry is not None
    assert {"deal_status", "updated_at"}.issubset(columns)
    assert entry["notes"] == "Legacy note"
    assert entry["deal_status"] == "Review"
    assert entry["updated_at"] == TIMESTAMP
    assert schema_version == "3"


def financial_row(
    org_number: str,
    *,
    year: int = 2025,
    account_type: str = "SELSKAP",
    revenue: float | None = 1_000_000,
) -> dict[str, object]:
    row = {column: None for column in FINANCIAL_COLUMNS}
    row.update(
        {
            "org_number": org_number,
            "period_start": f"{year}-01-01",
            "period_end": f"{year}-12-31",
            "accounting_year": year,
            "account_type": account_type,
            "currency": "NOK",
            "revenue": revenue,
            "source": "Brønnøysundregistrene Regnskapsregister API",
            "retrieved_at": TIMESTAMP,
        }
    )
    return row


def test_financial_upsert_is_idempotent_and_preserves_unknowns(company_database) -> None:
    original = financial_row("123456789", revenue=1_000_000)
    original["interest_expense"] = None
    assert upsert_financials([original], company_database) == 1

    refreshed = financial_row("123456789", revenue=1_250_000)
    refreshed["operating_profit"] = None
    assert upsert_financials([refreshed], company_database) == 1

    cached = get_financials("123456789", company_database)
    assert len(cached) == 1
    assert cached.iloc[0]["revenue"] == 1_250_000
    assert pd.isna(cached.iloc[0]["operating_profit"])
    assert pd.isna(cached.iloc[0]["interest_expense"])

    upsert_financials(
        [financial_row("423456789", year=2024, account_type="KONSERN")],
        company_database,
    )
    latest = get_latest_financials_for_org_numbers(
        ("423456789", "123456789"), company_database
    )
    assert latest["org_number"].tolist() == ["123456789", "423456789"]


def test_latest_financial_lookup_chunks_large_inputs_and_ranks_deterministically(
    tmp_path,
    monkeypatch,
) -> None:
    database = tmp_path / "large-financial-lookup.sqlite3"
    org_numbers = tuple(str(100_000_000 + index) for index in range(1_205))
    upsert_financials(
        [financial_row(org_number, year=2024) for org_number in org_numbers],
        database,
    )

    ranked_org_number = org_numbers[7]
    full_year_company = financial_row(
        ranked_org_number,
        year=2025,
        account_type="SELSKAP",
        revenue=2_000_000,
    )
    short_period_company = financial_row(
        ranked_org_number,
        year=2025,
        account_type="SELSKAP",
        revenue=2_500_000,
    )
    short_period_company["period_start"] = "2025-07-01"
    latest_consolidated = financial_row(
        ranked_org_number,
        year=2025,
        account_type="KONSERN",
        revenue=9_000_000,
    )
    upsert_financials(
        [latest_consolidated, full_year_company, short_period_company],
        database,
    )

    monkeypatch.setattr(database_module, "SQLITE_QUERY_PARAMETER_CHUNK_SIZE", 100)
    requested = tuple(reversed(org_numbers)) + (org_numbers[0], "999999999")

    latest = get_latest_financials_for_org_numbers(requested, database)

    assert len(latest) == len(org_numbers)
    assert latest["org_number"].tolist() == sorted(org_numbers)
    ranked = latest.loc[latest["org_number"] == ranked_org_number].iloc[0]
    assert ranked["period_end"] == "2025-12-31"
    assert ranked["period_start"] == "2025-01-01"
    assert ranked["account_type"] == "SELSKAP"
    assert ranked["revenue"] == 2_000_000
    assert get_financials(ranked_org_number, database).iloc[0].to_dict() == ranked.to_dict()


def test_legacy_financial_schema_migrates_without_other_data_loss(
    company_database,
) -> None:
    add_to_shortlist(
        "123456789",
        notes="Keep during financial migration",
        db_path=company_database,
    )
    with sqlite3.connect(company_database) as connection:
        company_count_before = connection.execute(
            "SELECT COUNT(*) FROM companies"
        ).fetchone()[0]
        connection.execute("DROP TABLE financials")
        connection.execute(
            """
            CREATE TABLE financials (
                org_number TEXT NOT NULL,
                year INTEGER NOT NULL,
                revenue REAL,
                operating_profit REAL,
                net_income REAL,
                equity REAL,
                total_assets REAL,
                debt REAL,
                employees INTEGER,
                source TEXT,
                imported_at TEXT NOT NULL,
                PRIMARY KEY (org_number, year, source)
            )
            """
        )
        connection.execute(
            """
            INSERT INTO financials VALUES (
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
            )
            """,
            (
                "123456789",
                2023,
                900_000,
                90_000,
                70_000,
                300_000,
                800_000,
                500_000,
                12,
                "Legacy fixture",
                TIMESTAMP,
            ),
        )
        connection.commit()

    initialize_database(company_database)

    with sqlite3.connect(company_database) as connection:
        company_count_after = connection.execute(
            "SELECT COUNT(*) FROM companies"
        ).fetchone()[0]
        financial_count = connection.execute(
            "SELECT COUNT(*) FROM financials"
        ).fetchone()[0]
        schema_version = connection.execute(
            "SELECT value FROM metadata WHERE key = 'schema_version'"
        ).fetchone()[0]
    entry = get_shortlist_entry("123456789", company_database)
    migrated = get_financials("123456789", company_database).iloc[0]

    assert company_count_after == company_count_before
    assert entry is not None
    assert entry["notes"] == "Keep during financial migration"
    assert financial_count == 1
    assert migrated["period_start"] == "2023-01-01"
    assert migrated["period_end"] == "2023-12-31"
    assert migrated["account_type"] == "SELSKAP"
    assert migrated["annual_result"] == 70_000
    assert migrated["total_debt"] == 500_000
    assert migrated["employees"] == 12
    assert schema_version == "3"


def test_account_policy_agrees_across_profile_shortlist_and_analysis(tmp_path):
    from src.financial_policy import account_order_key
    from src.financial_metrics import analyse_financials

    database = tmp_path / "period-policy.sqlite3"
    full = financial_row("123456789")
    stub = {**full, "period_start": "2025-07-01", "revenue": 400_000}
    extended = {**full, "period_start": "2024-07-01", "revenue": 1_400_000}
    group = {**full, "account_type": "KONSERN", "revenue": 9_000_000}
    prior = financial_row("123456789", year=2024)
    rows = [stub, group, extended, full, prior]
    upsert_financials(rows, database)
    ordered = get_financials("123456789", database)
    identity = lambda row: (row["period_end"], row["account_type"], row["period_start"])
    assert [identity(row) for row in ordered.to_dict("records")] == [
        identity(row) for row in sorted(rows, key=account_order_key)
    ]
    assert identity(ordered.iloc[0]) == identity(full)
    latest = get_latest_financials_for_org_numbers(["123456789"], database).iloc[0]
    assert identity(latest) == identity(full)
    analysis = analyse_financials(ordered.to_dict("records"), "SELSKAP")
    assert identity(analysis.history[-1]) == identity(full)
    assert len(ordered) == 5  # No discarded stubs, scopes or historical periods.

    # Newest date takes precedence, even when it is only a consolidated stub.
    new_stub = {**group, "period_start": "2026-01-01", "period_end": "2026-06-30", "accounting_year": 2026}
    upsert_financials([new_stub], database)
    for result in (get_financials("123456789", database), get_latest_financials_for_org_numbers(["123456789"], database)):
        assert identity(result.iloc[0]) == identity(new_stub)


def test_amendments_use_latest_observed_exact_identity_and_preserve_related_data(company_database):
    add_to_shortlist("123456789", notes="Do not lose", db_path=company_database)
    original = financial_row("123456789")
    amendment = {**original, "retrieved_at": "2026-08-09T12:00:00+02:00", "source_record_id": "1", "revenue": None}
    stub = {**original, "period_start": "2025-07-01", "source_record_id": "999999"}
    group = {**original, "account_type": "KONSERN"}
    upsert_financials([original, stub, group], company_database)
    upsert_financials([amendment], company_database)
    upsert_financials([original], company_database)  # Stale replay cannot undo the amendment.
    cached = get_financials("123456789", company_database)
    assert len(cached) == 3
    assert pd.isna(cached.iloc[0]["revenue"])
    assert cached.iloc[0]["source_record_id"] == "1"
    assert cached.iloc[0]["retrieved_at"] == "2026-08-09T10:00:00+00:00"
    assert count_companies(db_path=company_database) == 4
    assert get_shortlist_entry("123456789", company_database)["notes"] == "Do not lose"


def test_ambiguous_financial_batch_is_rejected_before_any_record_write(tmp_path):
    database = tmp_path / "ambiguous.sqlite3"
    original = financial_row("123456789")
    upsert_financials([original], database)
    different = {**original, "revenue": 55}
    new_year = financial_row("123456789", year=2024)
    with pytest.raises(ValueError, match="Conflicting"):
        upsert_financials([new_year, original, different], database)
    assert len(get_financials("123456789", database)) == 1
    assert upsert_financials([original, original], database) == 1
    with pytest.raises(ValueError, match="invalid accounting period"):
        upsert_financials([{**original, "period_start": "2026-01-01"}], database)
    with pytest.raises(ValueError, match="timezone"):
        upsert_financials([{**original, "retrieved_at": "2026-09-01"}], database)


def test_latest_lookup_respects_connection_variable_limit(tmp_path, monkeypatch):
    from contextlib import contextmanager

    database = tmp_path / "variable-limit.sqlite3"
    orgs = [str(100_000_000 + i) for i in range(23)]
    upsert_financials([financial_row(org) for org in orgs], database)
    original_connect = database_module.connect

    @contextmanager
    def limited_connect(*args, **kwargs):
        with original_connect(*args, **kwargs) as connection:
            if kwargs.get("read_only"):
                connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 7)
            yield connection

    monkeypatch.setattr(database_module, "connect", limited_connect)
    result = get_latest_financials_for_org_numbers(reversed(orgs), database)
    assert result["org_number"].tolist() == orgs


def test_amendment_ranking_keeps_microsecond_precision_and_normalizes_dates(tmp_path):
    database = tmp_path / "timestamp-precision.sqlite3"
    latest = {**financial_row("123456789"), "retrieved_at": "2026-09-05T10:00:00.000002+00:00"}
    stale = {**latest, "revenue": 99, "retrieved_at": "2026-09-05T12:00:00.000001+02:00",
             "period_start": "20250101"}
    upsert_financials([latest], database)
    upsert_financials([stale], database)
    cached = get_financials("123456789", database)
    assert len(cached) == 1
    assert cached.iloc[0]["revenue"] == latest["revenue"]
    assert cached.iloc[0]["retrieved_at"] == latest["retrieved_at"]

    # A legacy row with an unknown retrieval time can be refreshed by a known one.
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE financials SET retrieved_at = 'unknown'")
    upsert_financials([latest], database)
    assert get_financials("123456789", database).iloc[0]["retrieved_at"] == latest["retrieved_at"]
