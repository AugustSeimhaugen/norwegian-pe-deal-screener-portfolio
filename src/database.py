"""SQLite schema and database access helpers."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal, Mapping

import pandas as pd

from src.config import DATABASE_PATH
from src.financial_policy import FINANCIAL_ORDER_SQL, parse_date, retrieval_timestamp_key


COMPANY_COLUMNS = (
    "org_number",
    "name",
    "org_form_code",
    "org_form_description",
    "municipality",
    "municipality_number",
    "county",
    "county_number",
    "nace_code",
    "nace_description",
    "registered_date",
    "is_vat_registered",
    "is_employer",
    "is_bankrupt",
    "is_under_liquidation",
    "is_under_forced_liquidation",
    "website",
    "postal_address",
    "business_address",
    "last_updated_at",
)

FINANCIAL_COLUMNS = (
    "org_number",
    "period_start",
    "period_end",
    "accounting_year",
    "account_type",
    "currency",
    "revenue",
    "operating_profit",
    "annual_result",
    "total_assets",
    "equity",
    "short_term_debt",
    "long_term_debt",
    "total_debt",
    "interest_expense",
    "employees",
    "source_record_id",
    "source",
    "retrieved_at",
    "raw_json",
)

# SQLite historically defaults to 999 bound variables. Staying below that
# boundary keeps large shortlist/profile batches portable across builds while
# leaving room for future non-IN parameters in the same statement.
SQLITE_QUERY_PARAMETER_CHUNK_SIZE = 900

FINANCIALS_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS financials (
    org_number TEXT NOT NULL,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    accounting_year INTEGER NOT NULL,
    account_type TEXT NOT NULL
        CHECK (account_type IN ('SELSKAP', 'KONSERN')),
    currency TEXT,
    revenue REAL,
    operating_profit REAL,
    annual_result REAL,
    total_assets REAL,
    equity REAL,
    short_term_debt REAL,
    long_term_debt REAL,
    total_debt REAL,
    interest_expense REAL,
    employees INTEGER,
    source_record_id TEXT,
    source TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    raw_json TEXT,
    PRIMARY KEY (org_number, period_start, period_end, account_type)
);
"""


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS companies (
    org_number TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    org_form_code TEXT,
    org_form_description TEXT,
    municipality TEXT,
    municipality_number TEXT,
    county TEXT,
    county_number TEXT,
    nace_code TEXT,
    nace_description TEXT,
    registered_date TEXT,
    is_vat_registered INTEGER,
    is_employer INTEGER,
    is_bankrupt INTEGER,
    is_under_liquidation INTEGER,
    is_under_forced_liquidation INTEGER,
    website TEXT,
    postal_address TEXT,
    business_address TEXT,
    last_updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_companies_name ON companies(name);
CREATE INDEX IF NOT EXISTS idx_companies_name_nocase
    ON companies(name COLLATE NOCASE, org_number);
CREATE INDEX IF NOT EXISTS idx_companies_municipality ON companies(municipality);
CREATE INDEX IF NOT EXISTS idx_companies_municipality_number
    ON companies(municipality_number, org_number);
CREATE INDEX IF NOT EXISTS idx_companies_county_number
    ON companies(county_number, org_number);
CREATE INDEX IF NOT EXISTS idx_companies_org_form ON companies(org_form_code);
CREATE INDEX IF NOT EXISTS idx_companies_nace ON companies(nace_code);
CREATE INDEX IF NOT EXISTS idx_companies_registered_date
    ON companies(registered_date, org_number);
CREATE INDEX IF NOT EXISTS idx_companies_vat
    ON companies(is_vat_registered, org_number);
CREATE INDEX IF NOT EXISTS idx_companies_employer
    ON companies(is_employer, org_number);
CREATE INDEX IF NOT EXISTS idx_companies_distress
    ON companies(
        is_bankrupt,
        is_under_liquidation,
        is_under_forced_liquidation,
        org_number
    );
CREATE INDEX IF NOT EXISTS idx_companies_active_county_form_name
    ON companies(
        county_number,
        org_form_code,
        name COLLATE NOCASE,
        org_number
    )
    WHERE is_bankrupt IS NOT 1
      AND is_under_liquidation IS NOT 1
      AND is_under_forced_liquidation IS NOT 1;

CREATE TABLE IF NOT EXISTS shortlist (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    org_number TEXT NOT NULL UNIQUE,
    notes TEXT NOT NULL DEFAULT '',
    deal_status TEXT NOT NULL DEFAULT 'Review'
        CHECK (deal_status IN ('Review', 'Contact', 'Passed')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

{financials_table_sql}
"""

SCHEMA_SQL = SCHEMA_SQL.format(financials_table_sql=FINANCIALS_TABLE_SQL)


RegistryFilter = Literal["any", "yes", "no", "unknown"]
DealStatus = Literal["Review", "Contact", "Passed"]
DEAL_STATUSES: tuple[DealStatus, ...] = ("Review", "Contact", "Passed")


@dataclass(frozen=True)
class CompanyFilters:
    """Database-level filters for the company universe.

    Tuples make instances immutable and safe to use as Streamlit cache inputs.
    """

    search_term: str = ""
    legal_forms: tuple[str, ...] = ()
    municipality_numbers: tuple[str, ...] = ()
    county_numbers: tuple[str, ...] = ()
    nace_codes: tuple[str, ...] = ()
    registration_year_from: int | None = None
    registration_year_to: int | None = None
    vat_status: RegistryFilter = "any"
    employer_status: RegistryFilter = "any"
    exclude_distressed: bool = False


COUNTY_NAMES = {
    "03": "Oslo",
    "11": "Rogaland",
    "15": "Møre og Romsdal",
    "18": "Nordland",
    "31": "Østfold",
    "32": "Akershus",
    "33": "Buskerud",
    "34": "Innlandet",
    "39": "Vestfold",
    "40": "Telemark",
    "42": "Agder",
    "46": "Vestland",
    "50": "Trøndelag",
    "55": "Troms",
    "56": "Finnmark",
}


SORT_SQL = {
    "name_asc": "name COLLATE NOCASE ASC, org_number ASC",
    "name_desc": "name COLLATE NOCASE DESC, org_number ASC",
    "registered_newest": "registered_date DESC, org_number ASC",
    "registered_oldest": "registered_date ASC, org_number ASC",
    "municipality_asc": "municipality COLLATE NOCASE ASC, name COLLATE NOCASE ASC",
    "nace_asc": "nace_code ASC, name COLLATE NOCASE ASC",
}


RESULT_COLUMNS = (
    "org_number",
    "name",
    "org_form_code",
    "municipality",
    "municipality_number",
    "county",
    "county_number",
    "nace_code",
    "nace_description",
    "registered_date",
    "is_vat_registered",
    "is_employer",
    "is_bankrupt",
    "is_under_liquidation",
    "is_under_forced_liquidation",
    "website",
)


def utc_now_iso() -> str:
    """Return a compact, timezone-aware UTC timestamp."""

    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(
    db_path: str | Path = DATABASE_PATH,
    *,
    read_only: bool = False,
) -> sqlite3.Connection:
    """Open a configured SQLite connection and create its parent directory."""

    path = Path(db_path)
    if read_only:
        uri = f"file:{path.resolve().as_posix()}?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=30)
        connection.execute("PRAGMA query_only = ON")
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(path, timeout=30)
        connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 30000")
    connection.execute("PRAGMA temp_store = MEMORY")
    return connection


def _table_columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {
        str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")
    }


def _primary_key_columns(connection: sqlite3.Connection, table: str) -> tuple[str, ...]:
    rows = connection.execute(f"PRAGMA table_info({table})").fetchall()
    return tuple(
        str(row[1])
        for row in sorted((row for row in rows if int(row[5]) > 0), key=lambda row: row[5])
    )


def _create_financial_indexes(connection: sqlite3.Connection) -> None:
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_financials_org_period
        ON financials(org_number, period_end DESC, account_type)
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_financials_retrieved_at
        ON financials(retrieved_at DESC)
        """
    )


def _migrate_financials_schema(connection: sqlite3.Connection) -> None:
    """Upgrade the original placeholder table without touching other data."""

    columns = _table_columns(connection, "financials")
    expected_primary_key = (
        "org_number",
        "period_start",
        "period_end",
        "account_type",
    )
    if set(FINANCIAL_COLUMNS).issubset(columns) and _primary_key_columns(
        connection, "financials"
    ) == expected_primary_key:
        _create_financial_indexes(connection)
        return

    legacy_columns = {
        "org_number",
        "year",
        "revenue",
        "operating_profit",
        "net_income",
        "equity",
        "total_assets",
        "debt",
        "employees",
        "source",
        "imported_at",
    }
    if not legacy_columns.issubset(columns):
        missing = ", ".join(sorted(legacy_columns - columns))
        raise RuntimeError(
            "Cannot safely migrate the financials table; legacy columns are "
            f"missing: {missing}."
        )

    duplicate = connection.execute(
        """
        SELECT org_number, year
        FROM financials
        GROUP BY org_number, year
        HAVING COUNT(*) > 1
        LIMIT 1
        """
    ).fetchone()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot safely infer account type for multiple legacy financial "
            f"rows for {duplicate[0]} in {duplicate[1]}."
        )

    connection.execute("ALTER TABLE financials RENAME TO financials_legacy_v2")
    connection.execute(FINANCIALS_TABLE_SQL)
    connection.execute(
        """
        INSERT INTO financials (
            org_number,
            period_start,
            period_end,
            accounting_year,
            account_type,
            currency,
            revenue,
            operating_profit,
            annual_result,
            total_assets,
            equity,
            short_term_debt,
            long_term_debt,
            total_debt,
            interest_expense,
            employees,
            source_record_id,
            source,
            retrieved_at,
            raw_json
        )
        SELECT
            org_number,
            printf('%04d-01-01', year),
            printf('%04d-12-31', year),
            year,
            'SELSKAP',
            NULL,
            revenue,
            operating_profit,
            net_income,
            total_assets,
            equity,
            NULL,
            NULL,
            debt,
            NULL,
            employees,
            NULL,
            COALESCE(source, 'Legacy local financial record'),
            imported_at,
            NULL
        FROM financials_legacy_v2
        """
    )
    connection.execute("DROP TABLE financials_legacy_v2")
    _create_financial_indexes(connection)


def _migrate_schema(connection: sqlite3.Connection) -> None:
    """Apply additive, data-preserving migrations to older local databases."""

    shortlist_columns = _table_columns(connection, "shortlist")
    if "deal_status" not in shortlist_columns:
        connection.execute(
            """
            ALTER TABLE shortlist ADD COLUMN deal_status TEXT NOT NULL
            DEFAULT 'Review'
            CHECK (deal_status IN ('Review', 'Contact', 'Passed'))
            """
        )
    if "updated_at" not in shortlist_columns:
        # Older databases already have created_at. SQLite requires a constant
        # default when adding a column, so existing rows are backfilled next.
        connection.execute("ALTER TABLE shortlist ADD COLUMN updated_at TEXT")

    connection.execute(
        """
        UPDATE shortlist
        SET
            notes = COALESCE(notes, ''),
            deal_status = CASE
                WHEN deal_status IN ('Review', 'Contact', 'Passed')
                    THEN deal_status
                ELSE 'Review'
            END,
            updated_at = COALESCE(updated_at, created_at)
        WHERE notes IS NULL
           OR deal_status IS NULL
           OR deal_status NOT IN ('Review', 'Contact', 'Passed')
           OR updated_at IS NULL
        """
    )
    connection.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_shortlist_status_updated
        ON shortlist(deal_status, updated_at DESC)
        """
    )
    _migrate_financials_schema(connection)
    connection.execute(
        """
        INSERT INTO metadata(key, value) VALUES ('schema_version', '3')
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        WHERE metadata.value <> excluded.value
        """
    )


def initialize_database(db_path: str | Path = DATABASE_PATH) -> None:
    """Create tables and safely migrate an existing local database in place."""

    with connect(db_path) as connection:
        connection.executescript(SCHEMA_SQL)
        _migrate_schema(connection)
        connection.commit()


def replace_companies(
    chunks: Iterable[pd.DataFrame],
    imported_at: str,
    db_path: str | Path = DATABASE_PATH,
) -> int:
    """Replace companies from cleaned chunks without risking the current dataset.

    Chunks are first loaded into a staging table. The live table is replaced only
    after every chunk succeeds.
    """

    initialize_database(db_path)
    row_count = 0

    with connect(db_path) as connection:
        connection.execute("DROP TABLE IF EXISTS companies_import")
        selected_columns = ", ".join(COMPANY_COLUMNS)
        connection.execute(
            f"CREATE TABLE companies_import AS "
            f"SELECT {selected_columns} FROM companies WHERE 0"
        )
        connection.commit()

        try:
            for chunk in chunks:
                if chunk.empty:
                    continue
                prepared_chunk = add_derived_location_fields(chunk)
                prepared_chunk.loc[:, list(COMPANY_COLUMNS)].to_sql(
                    "companies_import",
                    connection,
                    if_exists="append",
                    index=False,
                    method="multi",
                    chunksize=500,
                )
                row_count += len(chunk)

            if row_count == 0:
                raise ValueError("The CSV contained no valid company rows.")

            duplicate_count = connection.execute(
                """
                SELECT COUNT(*) - COUNT(DISTINCT org_number)
                FROM companies_import
                """
            ).fetchone()[0]
            if duplicate_count:
                raise ValueError(
                    f"The import contains {duplicate_count} duplicate organisation numbers."
                )

            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DELETE FROM companies")
            connection.execute(
                f"INSERT INTO companies ({selected_columns}) "
                f"SELECT {selected_columns} FROM companies_import"
            )
            connection.execute(
                """
                INSERT INTO metadata(key, value) VALUES ('last_imported_at', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (imported_at,),
            )
            connection.execute("ANALYZE")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.execute("DROP TABLE IF EXISTS companies_import")
            connection.commit()

    return row_count


def get_last_imported_at(db_path: str | Path = DATABASE_PATH) -> str | None:
    """Return the timestamp of the latest successful full CSV import."""

    initialize_database(db_path)
    with connect(db_path, read_only=True) as connection:
        row = connection.execute(
            "SELECT value FROM metadata WHERE key = 'last_imported_at'"
        ).fetchone()
    return row[0] if row else None


def _placeholders(values: tuple[str, ...]) -> str:
    return ", ".join("?" for _ in values)


def _status_clause(column: str, value: RegistryFilter) -> tuple[str | None, list[object]]:
    if value == "any":
        return None, []
    if value == "unknown":
        return f"{column} IS NULL", []
    if value == "yes":
        return f"{column} = 1", []
    if value == "no":
        return f"{column} = 0", []
    raise ValueError(f"Unsupported registry filter: {value}")


def _build_company_where(filters: CompanyFilters) -> tuple[str, list[object]]:
    """Build a parameterized predicate shared by count, page, and export queries."""

    clauses: list[str] = []
    parameters: list[object] = []
    search_term = filters.search_term.strip()

    if search_term:
        compact_number = "".join(character for character in search_term if character.isdigit())
        if compact_number and len(compact_number) == len(search_term.replace(" ", "")):
            clauses.append("org_number GLOB ?")
            parameters.append(f"{compact_number}*")
        else:
            # Literal wildcard characters are removed so SQLite can use the
            # NOCASE prefix index instead of scanning 1.17 million names.
            safe_prefix = search_term.replace("%", "").replace("_", "").strip()
            if safe_prefix:
                clauses.append("name LIKE ? COLLATE NOCASE")
                parameters.append(f"{safe_prefix}%")

    if filters.legal_forms:
        clauses.append(f"org_form_code IN ({_placeholders(filters.legal_forms)})")
        parameters.extend(filters.legal_forms)

    if filters.municipality_numbers:
        clauses.append(
            f"municipality_number IN ({_placeholders(filters.municipality_numbers)})"
        )
        parameters.extend(filters.municipality_numbers)

    if filters.county_numbers:
        clauses.append(f"county_number IN ({_placeholders(filters.county_numbers)})")
        parameters.extend(filters.county_numbers)

    if filters.nace_codes:
        clauses.append(f"nace_code IN ({_placeholders(filters.nace_codes)})")
        parameters.extend(filters.nace_codes)

    if filters.registration_year_from is not None:
        clauses.append("registered_date >= ?")
        parameters.append(f"{filters.registration_year_from:04d}-01-01")
    if filters.registration_year_to is not None:
        clauses.append("registered_date < ?")
        parameters.append(f"{filters.registration_year_to + 1:04d}-01-01")

    for column, value in (
        ("is_vat_registered", filters.vat_status),
        ("is_employer", filters.employer_status),
    ):
        clause, values = _status_clause(column, value)
        if clause:
            clauses.append(clause)
            parameters.extend(values)

    if filters.exclude_distressed:
        clauses.append(
            "is_bankrupt IS NOT 1 AND is_under_liquidation IS NOT 1 "
            "AND is_under_forced_liquidation IS NOT 1"
        )

    return (f" WHERE {' AND '.join(clauses)}" if clauses else ""), parameters


def _coerce_filters(filters: CompanyFilters | str | None) -> CompanyFilters:
    if filters is None:
        return CompanyFilters()
    if isinstance(filters, CompanyFilters):
        return filters
    return CompanyFilters(search_term=str(filters))


def add_derived_location_fields(frame: pd.DataFrame) -> pd.DataFrame:
    """Fill county display values from Norway's current municipality-code prefixes."""

    if frame.empty or "municipality_number" not in frame:
        return frame

    result = frame.copy()
    derived_number = result["municipality_number"].astype("string").str[:2]
    if "county_number" not in result:
        result["county_number"] = derived_number
    else:
        result["county_number"] = result["county_number"].fillna(derived_number)

    derived_name = result["county_number"].map(COUNTY_NAMES).astype("string")
    if "county" not in result:
        result["county"] = derived_name
    else:
        result["county"] = result["county"].fillna(derived_name)
    return result


def backfill_derived_counties(db_path: str | Path = DATABASE_PATH) -> int:
    """Fill missing county fields from current municipality-code prefixes in place."""

    initialize_database(db_path)
    case_sql = " ".join(
        f"WHEN '{number}' THEN '{name}'" for number, name in COUNTY_NAMES.items()
    )
    with connect(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            f"""
            UPDATE companies
            SET
                county_number = COALESCE(
                    county_number, substr(municipality_number, 1, 2)
                ),
                county = COALESCE(
                    county,
                    CASE substr(municipality_number, 1, 2)
                        {case_sql}
                    END
                )
            WHERE municipality_number IS NOT NULL
              AND (county_number IS NULL OR county IS NULL)
            """
        )
        updated_rows = connection.execute("SELECT changes()").fetchone()[0]
        connection.execute(
            """
            INSERT INTO metadata(key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            ("derived_counties_backfilled_at", utc_now_iso()),
        )
        connection.execute("ANALYZE")
        connection.commit()
    return int(updated_rows)


def count_companies(
    filters: CompanyFilters | str | None = None,
    db_path: str | Path = DATABASE_PATH,
) -> int:
    """Count companies matching filters without loading rows into pandas."""

    initialize_database(db_path)
    where_sql, parameters = _build_company_where(_coerce_filters(filters))
    with connect(db_path, read_only=True) as connection:
        return int(
            connection.execute(
                f"SELECT COUNT(*) FROM companies{where_sql}", parameters
            ).fetchone()[0]
        )


def search_companies(
    filters: CompanyFilters | str | None = None,
    limit: int = 100,
    db_path: str | Path = DATABASE_PATH,
    *,
    offset: int = 0,
    sort: str = "name_asc",
) -> pd.DataFrame:
    """Return one stable, bounded company result page.

    Passing a string remains supported as shorthand for a search-only filter.
    """

    initialize_database(db_path)
    normalized_filters = _coerce_filters(filters)
    where_sql, parameters = _build_company_where(normalized_filters)
    order_sql = SORT_SQL.get(sort)
    if order_sql is None:
        raise ValueError(f"Unsupported sort: {sort}")

    safe_limit = max(1, min(int(limit), 100_001))
    safe_offset = max(0, int(offset))
    selected_columns = ", ".join(RESULT_COLUMNS)
    query = (
        f"SELECT {selected_columns} FROM companies{where_sql} "
        f"ORDER BY {order_sql} LIMIT ? OFFSET ?"
    )
    parameters.extend([safe_limit, safe_offset])

    with connect(db_path, read_only=True) as connection:
        frame = pd.read_sql_query(query, connection, params=parameters)
    return add_derived_location_fields(frame)


def get_company(
    org_number: str,
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, object] | None:
    """Return every stored registry field for one organisation number."""

    initialize_database(db_path)
    with connect(db_path, read_only=True) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT * FROM companies WHERE org_number = ?", (org_number,)
        ).fetchone()
    if row is None:
        return None

    company = dict(row)
    if not company.get("county_number") and company.get("municipality_number"):
        company["county_number"] = str(company["municipality_number"])[:2]
    if not company.get("county"):
        company["county"] = COUNTY_NAMES.get(str(company.get("county_number") or ""))
    return company


def update_company_from_registry(
    org_number: str,
    values: Mapping[str, object],
    db_path: str | Path = DATABASE_PATH,
) -> bool:
    """Update only supplied registry fields on one existing company row.

    The update is intentionally narrow: it cannot change the organisation number,
    rebuild the company table, or touch shortlist and financial-cache tables.
    Fields omitted by a partial API response retain their previously imported
    values, while explicit ``None`` values clear the corresponding registry field.
    """

    normalized_org_number = "".join(
        character for character in str(org_number) if character.isdigit()
    )
    if len(normalized_org_number) != 9:
        raise ValueError("Organisation number must contain exactly nine digits.")

    allowed_columns = set(COMPANY_COLUMNS) - {"org_number"}
    unexpected_columns = set(values) - allowed_columns
    if unexpected_columns:
        unexpected = ", ".join(sorted(unexpected_columns))
        raise ValueError(f"Unsupported registry company field(s): {unexpected}")
    if not values:
        return False
    if "name" in values and not str(values["name"] or "").strip():
        raise ValueError("Company name cannot be empty.")

    ordered_columns = [column for column in COMPANY_COLUMNS if column in values]
    assignments = ", ".join(f"{column} = ?" for column in ordered_columns)
    parameters = [values[column] for column in ordered_columns]
    parameters.append(normalized_org_number)

    initialize_database(db_path)
    with connect(db_path) as connection:
        cursor = connection.execute(
            f"UPDATE companies SET {assignments} WHERE org_number = ?",
            parameters,
        )
        connection.commit()
    return cursor.rowcount == 1


def get_filter_options(db_path: str | Path = DATABASE_PATH) -> dict[str, object]:
    """Load only the small distinct dictionaries needed by sidebar widgets."""

    initialize_database(db_path)
    with connect(db_path, read_only=True) as connection:
        legal_forms = connection.execute(
            """
            SELECT org_form_code, MAX(org_form_description)
            FROM companies
            WHERE org_form_code IS NOT NULL
            GROUP BY org_form_code
            ORDER BY org_form_code
            """
        ).fetchall()
        municipalities = connection.execute(
            """
            SELECT municipality_number, MAX(municipality)
            FROM companies
            WHERE municipality_number IS NOT NULL
            GROUP BY municipality_number
            ORDER BY MAX(municipality), municipality_number
            """
        ).fetchall()
        nace_codes = connection.execute(
            """
            SELECT nace_code, MAX(nace_description)
            FROM companies
            WHERE nace_code IS NOT NULL
            GROUP BY nace_code
            ORDER BY nace_code
            """
        ).fetchall()
        year_bounds = connection.execute(
            """
            SELECT
                MIN(CAST(substr(registered_date, 1, 4) AS INTEGER)),
                MAX(CAST(substr(registered_date, 1, 4) AS INTEGER))
            FROM companies
            WHERE registered_date IS NOT NULL
            """
        ).fetchone()

    return {
        "legal_forms": legal_forms,
        "municipalities": municipalities,
        "counties": sorted(COUNTY_NAMES.items(), key=lambda item: item[1]),
        "nace_codes": nace_codes,
        "year_bounds": year_bounds,
    }


def _validate_deal_status(deal_status: str) -> DealStatus:
    if deal_status not in DEAL_STATUSES:
        raise ValueError(f"Unsupported deal status: {deal_status}")
    return deal_status  # type: ignore[return-value]


def add_to_shortlist(
    org_number: str,
    *,
    notes: str = "",
    deal_status: DealStatus = "Review",
    db_path: str | Path = DATABASE_PATH,
) -> bool:
    """Add one company without overwriting an existing shortlist entry."""

    initialize_database(db_path)
    normalized_status = _validate_deal_status(deal_status)
    now = utc_now_iso()
    with connect(db_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO shortlist(
                org_number, notes, deal_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(org_number) DO NOTHING
            """,
            (org_number, notes, normalized_status, now, now),
        )
        connection.commit()
    return cursor.rowcount == 1


def get_shortlist_entry(
    org_number: str,
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, object] | None:
    """Return one shortlist entry independent of the current company import."""

    initialize_database(db_path)
    with connect(db_path, read_only=True) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT * FROM shortlist WHERE org_number = ?", (org_number,)
        ).fetchone()
    return dict(row) if row is not None else None


def get_shortlisted_org_numbers(
    org_numbers: Iterable[str],
    db_path: str | Path = DATABASE_PATH,
) -> set[str]:
    """Return the shortlisted subset of a bounded organisation-number list."""

    values = tuple(dict.fromkeys(str(value) for value in org_numbers))
    if not values:
        return set()
    initialize_database(db_path)
    placeholders = ", ".join("?" for _ in values)
    with connect(db_path, read_only=True) as connection:
        rows = connection.execute(
            f"SELECT org_number FROM shortlist WHERE org_number IN ({placeholders})",
            values,
        ).fetchall()
    return {str(row[0]) for row in rows}


def update_shortlist_entry(
    org_number: str,
    *,
    notes: str,
    deal_status: DealStatus,
    db_path: str | Path = DATABASE_PATH,
) -> bool:
    """Persist editable notes and deal status for a shortlist entry."""

    initialize_database(db_path)
    normalized_status = _validate_deal_status(deal_status)
    with connect(db_path) as connection:
        cursor = connection.execute(
            """
            UPDATE shortlist
            SET notes = ?, deal_status = ?, updated_at = ?
            WHERE org_number = ?
            """,
            (notes, normalized_status, utc_now_iso(), org_number),
        )
        connection.commit()
    return cursor.rowcount == 1


def remove_from_shortlist(
    org_number: str,
    db_path: str | Path = DATABASE_PATH,
) -> bool:
    """Remove one shortlist entry without changing imported company data."""

    initialize_database(db_path)
    with connect(db_path) as connection:
        cursor = connection.execute(
            "DELETE FROM shortlist WHERE org_number = ?", (org_number,)
        )
        connection.commit()
    return cursor.rowcount == 1


def count_shortlist(db_path: str | Path = DATABASE_PATH) -> int:
    """Return the number of persistent shortlist entries."""

    initialize_database(db_path)
    with connect(db_path, read_only=True) as connection:
        return int(connection.execute("SELECT COUNT(*) FROM shortlist").fetchone()[0])


def list_shortlist(db_path: str | Path = DATABASE_PATH) -> pd.DataFrame:
    """Return shortlist workflow fields joined to the latest company registry row.

    The LEFT JOIN is intentional: an entry remains visible even if an
    organisation disappears from a later Brreg inventory refresh.
    """

    initialize_database(db_path)
    query = """
        SELECT
            shortlist.org_number,
            COALESCE(companies.name, '[Not present in current Brreg import]') AS name,
            shortlist.notes,
            shortlist.deal_status,
            shortlist.created_at,
            shortlist.updated_at,
            companies.org_number IS NOT NULL AS company_available,
            companies.org_form_code,
            companies.org_form_description,
            companies.municipality,
            companies.municipality_number,
            companies.county,
            companies.county_number,
            companies.nace_code,
            companies.nace_description,
            companies.registered_date,
            companies.is_vat_registered,
            companies.is_employer,
            companies.is_bankrupt,
            companies.is_under_liquidation,
            companies.is_under_forced_liquidation,
            companies.website,
            companies.postal_address,
            companies.business_address,
            companies.last_updated_at
        FROM shortlist
        LEFT JOIN companies USING (org_number)
        ORDER BY
            CASE shortlist.deal_status
                WHEN 'Review' THEN 0
                WHEN 'Contact' THEN 1
                WHEN 'Passed' THEN 2
            END,
            shortlist.updated_at DESC,
            shortlist.org_number
    """
    with connect(db_path, read_only=True) as connection:
        return pd.read_sql_query(query, connection)


def upsert_financials(
    records: Iterable[Mapping[str, object]],
    db_path: str | Path = DATABASE_PATH,
) -> int:
    """Cache the latest observed version per company, exact period, and type.

    An older retrieval cannot replace a newer cached snapshot. Conflicting rows
    for the same identity in one response/batch are ambiguous and rejected before
    writing; source IDs and shorter periods do not imply amendment chronology.
    """

    initialize_database(db_path)
    prepared: list[tuple[object, ...]] = []
    identities: dict[tuple, tuple] = {}
    for original in records:
        record = dict(original)
        required_values = {
            key: record.get(key)
            for key in (
                "org_number",
                "period_start",
                "period_end",
                "accounting_year",
                "account_type",
                "source",
                "retrieved_at",
            )
        }
        missing = [key for key, value in required_values.items() if value in (None, "")]
        if missing:
            raise ValueError(
                "Financial record is missing required field(s): "
                + ", ".join(missing)
            )
        if required_values["account_type"] not in ("SELSKAP", "KONSERN"):
            raise ValueError(
                f"Unsupported account type: {required_values['account_type']}"
            )
        start, end = parse_date(record["period_start"]), parse_date(record["period_end"])
        if start is None or end is None or end < start:
            raise ValueError("Financial record has an invalid accounting period.")
        record["period_start"], record["period_end"] = start.isoformat(), end.isoformat()
        timestamp = datetime.fromisoformat(str(record["retrieved_at"]))
        if timestamp.tzinfo is None:
            raise ValueError("Financial retrieval timestamp must have a timezone.")
        record["retrieved_at"] = timestamp.astimezone(timezone.utc).isoformat()
        identity = tuple(record[key] for key in (
            "org_number", "period_start", "period_end", "account_type"
        ))
        row = tuple(record.get(column) for column in FINANCIAL_COLUMNS)
        if identity in identities:
            if identities[identity] != row:
                raise ValueError("Conflicting financial versions for the same period and type.")
            continue
        identities[identity] = row
        prepared.append(row)

    if not prepared:
        return 0

    placeholders = ", ".join("?" for _ in FINANCIAL_COLUMNS)
    update_columns = tuple(
        column
        for column in FINANCIAL_COLUMNS
        if column not in ("org_number", "period_start", "period_end", "account_type")
    )
    updates = ", ".join(
        f"{column} = excluded.{column}" for column in update_columns
    )
    with connect(db_path) as connection:
        # SQLite julianday rounds sub-millisecond timestamps. Compare normalized
        # UTC strings to avoid an older replay winning within that precision gap.
        connection.create_function("financial_timestamp", 1, retrieval_timestamp_key)
        connection.executemany(
            f"""
            INSERT INTO financials ({', '.join(FINANCIAL_COLUMNS)})
            VALUES ({placeholders})
            ON CONFLICT(org_number, period_start, period_end, account_type)
            DO UPDATE SET {updates}
            WHERE financial_timestamp(excluded.retrieved_at) >=
                COALESCE(financial_timestamp(financials.retrieved_at), '')
            """,
            prepared,
        )
        connection.commit()
    return len(prepared)


def get_financials(
    org_number: str,
    db_path: str | Path = DATABASE_PATH,
) -> pd.DataFrame:
    """Return every cached account for one company, newest period first."""

    initialize_database(db_path)
    with connect(db_path, read_only=True) as connection:
        return pd.read_sql_query(
            f"""
            SELECT *
            FROM financials
            WHERE org_number = ?
            ORDER BY {FINANCIAL_ORDER_SQL}
            """,
            connection,
            params=(str(org_number),),
        )


def get_latest_financials_for_org_numbers(
    org_numbers: Iterable[str],
    db_path: str | Path = DATABASE_PATH,
) -> pd.DataFrame:
    """Return the newest cached company account for each requested organisation.

    Organisation numbers are de-duplicated and queried in bounded chunks to stay
    below SQLite parameter limits. Each organisation belongs to exactly one chunk,
    so window-function ranking remains global for that organisation. Results from
    all chunks are sorted by organisation number for deterministic output.
    """

    values = tuple(dict.fromkeys(str(value) for value in org_numbers))
    if not values:
        return pd.DataFrame(columns=FINANCIAL_COLUMNS)
    initialize_database(db_path)
    frames: list[pd.DataFrame] = []
    with connect(db_path, read_only=True) as connection:
        sqlite_parameter_limit = connection.getlimit(
            sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER
        )
        chunk_size = max(
            1,
            min(SQLITE_QUERY_PARAMETER_CHUNK_SIZE, sqlite_parameter_limit),
        )
        for start in range(0, len(values), chunk_size):
            chunk = values[start : start + chunk_size]
            placeholders = ", ".join("?" for _ in chunk)
            query = f"""
                WITH ranked AS (
                    SELECT
                        financials.*,
                        ROW_NUMBER() OVER (
                            PARTITION BY org_number
                            ORDER BY {FINANCIAL_ORDER_SQL}
                        ) AS row_number
                    FROM financials
                    WHERE org_number IN ({placeholders})
                )
                SELECT {', '.join(FINANCIAL_COLUMNS)}
                FROM ranked
                WHERE row_number = 1
            """
            frames.append(pd.read_sql_query(query, connection, params=chunk))

    return (
        pd.concat(frames, ignore_index=True)
        .sort_values("org_number", kind="stable")
        .reset_index(drop=True)
    )
