"""Shared account-selection policy for SQLite and financial analysis.

Newest valid period end first; at that date prefer standalone accounts, then
annual-length (365/366 day) periods, then the longest other period. A stub is
never treated as an amendment of an annual period. Amendments share the complete
organisation/start/end/type identity and are handled by the cache upsert.
"""

from datetime import date, datetime, timezone
from typing import Mapping


def parse_date(value: object) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def retrieval_timestamp_key(value: object) -> str | None:
    """Comparable UTC ISO timestamp, preserving microseconds and rejecting naive dates."""
    try:
        timestamp = datetime.fromisoformat(str(value))
        if timestamp.tzinfo is not None:
            return timestamp.astimezone(timezone.utc).isoformat(timespec="microseconds")
    except (ValueError, OverflowError):
        pass
    return None


def period_days(row: Mapping[str, object]) -> int | None:
    start, end = parse_date(row.get("period_start")), parse_date(row.get("period_end"))
    if start is None or end is None or end < start:
        return None
    return (end - start).days + 1


def period_kind(row: Mapping[str, object]) -> str:
    days = period_days(row)
    if days is None:
        return "Invalid period"
    if days in (365, 366):
        return "Full year"
    return "Stub period" if days < 365 else "Extended period"


def account_order_key(row: Mapping[str, object]) -> tuple:
    """Ascending Python key matching FINANCIAL_ORDER_SQL for cached rows."""
    start, end = parse_date(row.get("period_start")), parse_date(row.get("period_end"))
    valid = period_days(row) is not None
    return (
        not valid,
        -(end.toordinal() if end else 0),
        0 if row.get("account_type") == "SELSKAP" else 1,
        0 if period_kind(row) == "Full year" else 1,
        start.toordinal() if start else 0,
    )


FINANCIAL_ORDER_SQL = """
    CASE WHEN julianday(period_end) >= julianday(period_start) THEN 0 ELSE 1 END,
    period_end DESC,
    CASE account_type WHEN 'SELSKAP' THEN 0 ELSE 1 END,
    CASE WHEN julianday(period_end) - julianday(period_start) + 1
        IN (365, 366) THEN 0 ELSE 1 END,
    period_start ASC
"""
