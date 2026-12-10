"""Read-only, bounded SQLite access for cached financial peer comparison."""

from contextlib import closing
import sqlite3
from pathlib import Path

from src.config import DATABASE_PATH
from src.database import connect
from src.peer_comparison import PeerCohort, PeerComparison, compare_peers


MAX_PEER_CANDIDATES = 5_000
MAX_PEER_FINANCIAL_ROWS = 50_000
PEER_CHUNK_SIZE = 900
PEER_FINANCIAL_COLUMNS = (
    "org_number", "period_start", "period_end", "accounting_year", "account_type",
    "currency", "revenue", "operating_profit", "annual_result", "total_assets",
    "equity", "total_debt", "retrieved_at", "source",
)

# DISTINCT financial organisations drive the joins: never materialise the registry.
# LEFT JOIN prevents SQLite from choosing a full registry scan as the outer loop.
CANDIDATE_SQL = """
    WITH cached AS (SELECT DISTINCT org_number FROM financials), candidates AS (
        SELECT f.org_number, c.org_number AS registry_org, c.name, c.nace_code,
               s.org_number IS NOT NULL AS shortlisted,
               peer_candidate_reason(f.org_number, c.org_number, c.nace_code,
                                     s.org_number IS NOT NULL) AS reason
        FROM cached AS f
        LEFT JOIN companies AS c ON c.org_number = f.org_number
        LEFT JOIN shortlist AS s ON s.org_number = f.org_number
    )
"""


class PeerCapacityError(ValueError):
    """The entire cohort cannot be safely analysed; never silently sample it."""


def load_peer_comparison(cohort: PeerCohort, db_path: str | Path = DATABASE_PATH) -> PeerComparison:
    """Use one read snapshot. No schema initialization, migrations or HTTP calls."""
    with closing(connect(db_path, read_only=True)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        chunk_size = min(PEER_CHUNK_SIZE, connection.getlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER) - 1)
        if chunk_size < 1:
            raise PeerCapacityError("SQLite parameter limit is too small for a peer query.")
        connection.create_function("peer_candidate_reason", 4, cohort.candidate_reason, deterministic=True)
        counts = {row["reason"]: row["count"] for row in connection.execute(
            CANDIDATE_SQL + "SELECT reason, COUNT(*) AS count FROM candidates GROUP BY reason"
        )}
        if counts.get("Eligible industry", 0) > MAX_PEER_CANDIDATES:
            raise PeerCapacityError(
                f"Cohort exceeds {MAX_PEER_CANDIDATES:,} cached industry candidates. "
                "Choose exact industry or shortlist only; no sampled benchmark is shown."
            )
        candidates = [dict(row) for row in connection.execute(
            CANDIDATE_SQL + "SELECT * FROM candidates WHERE reason = ? ORDER BY org_number LIMIT ?",
            ("Eligible industry", MAX_PEER_CANDIDATES + 1),
        )]
        orgs = [cohort.target_org, *[row["org_number"] for row in candidates]]
        financials = []
        for start in range(0, len(orgs), chunk_size):
            chunk = orgs[start:start + chunk_size]
            placeholders = ", ".join("?" for _ in chunk)
            rows = connection.execute(
                f"SELECT {', '.join(PEER_FINANCIAL_COLUMNS)} FROM financials "
                f"WHERE org_number IN ({placeholders}) ORDER BY org_number, period_end, period_start, account_type LIMIT ?",
                (*chunk, MAX_PEER_FINANCIAL_ROWS + 1 - len(financials)),
            )
            financials.extend(dict(row) for row in rows)
            if len(financials) > MAX_PEER_FINANCIAL_ROWS:
                raise PeerCapacityError(
                    f"Cohort history exceeds {MAX_PEER_FINANCIAL_ROWS:,} cached rows. "
                    "Narrow the cohort; no truncated benchmark is shown."
                )
    return compare_peers(
        cohort, [row for row in financials if row["org_number"] == cohort.target_org],
        candidates, financials,
        initial_exclusions={reason: count for reason, count in counts.items() if reason != "Eligible industry"},
    )
