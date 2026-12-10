"""Pure financial calculations over cached registry records; no UI, SQL or HTTP.

Ratios are fractions (0.2 = 20%); debt/equity is a multiple. Monetary values stay
in the reported currency units. No annualisation, FX conversion or imputation.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date, datetime, timezone
from numbers import Real
from typing import Iterable, Mapping

from src.financial_policy import account_order_key, parse_date, period_days, period_kind


@dataclass(frozen=True)
class Metric:
    value: float | None
    reason: str = ""


def number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, Real):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def currency_code(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().upper()
    return text if len(text) == 3 and text.isascii() and text.isalpha() else None


def ratio(numerator: object, denominator: object, denominator_name: str) -> Metric:
    top, bottom = number(numerator), number(denominator)
    if bottom is None:
        return Metric(None, f"{denominator_name} is missing or invalid.")
    if bottom <= 0:
        return Metric(None, f"{denominator_name} must be positive (reported {bottom:g}).")
    if top is None:
        return Metric(None, "Numerator is missing or invalid.")
    result = number(top / bottom)
    return Metric(result, "" if result is not None else "Result is not finite.")


def record_metrics(row: Mapping[str, object]) -> dict[str, Metric]:
    """Negative profit/equity numerators remain meaningful with positive bases."""
    return {
        "ebit_margin": ratio(row.get("operating_profit"), row.get("revenue"), "Revenue"),
        "net_margin": ratio(row.get("annual_result"), row.get("revenue"), "Revenue"),
        "equity_ratio": ratio(row.get("equity"), row.get("total_assets"), "Assets"),
        "debt_equity": ratio(row.get("total_debt"), row.get("equity"), "Equity"),
    }


def comparable_periods(previous: Mapping, current: Mapping) -> str:
    if period_kind(previous) != "Full year" or period_kind(current) != "Full year":
        return "Growth requires full-year periods; stub/extended periods are not annualised."
    if previous.get("org_number") != current.get("org_number"):
        return "Companies differ."
    if previous.get("account_type") != current.get("account_type"):
        return "Account types differ."
    currency = currency_code(previous.get("currency"))
    if currency is None or currency != currency_code(current.get("currency")):
        return "Currencies differ or are unknown; no FX conversion is performed."
    before, after = parse_date(previous.get("period_end")), parse_date(current.get("period_end"))
    # Treat leap-day and February month-end as the same fiscal year-end.
    fiscal_end = lambda day: (day.month, min(day.day, 28) if day.month == 2 else day.day)
    if fiscal_end(before) != fiscal_end(after):
        return "Fiscal year-ends differ."
    return ""


def revenue_growth(previous: Mapping, current: Mapping) -> Metric:
    reason = comparable_periods(previous, current)
    if reason:
        return Metric(None, reason)
    before, after = parse_date(previous["period_end"]), parse_date(current["period_end"])
    if after.year - before.year != 1:
        return Metric(None, "The previous comparable year is not cached.")
    latest = number(current.get("revenue"))
    if latest is None or latest < 0:
        return Metric(None, "Current revenue is missing, invalid or negative.")
    base = ratio(latest, previous.get("revenue"), "Prior revenue")
    return Metric(base.value - 1) if base.value is not None else base


def select_history(records: Iterable[Mapping], account_type: str) -> list[dict]:
    """Select one preferred period per end date for one explicit account scope."""
    if account_type not in ("SELSKAP", "KONSERN"):
        raise ValueError("Choose SELSKAP or KONSERN.")
    selected: dict[str, dict] = {}
    rows = [dict(row) for row in records if row.get("account_type") == account_type]
    companies = {row.get("org_number") for row in rows}
    if len(companies) > 1:
        raise ValueError("Financial history must belong to one company.")
    for row in sorted(rows, key=account_order_key):
        if period_days(row) is not None:
            selected.setdefault(str(row["period_end"]), row)
    return [selected[end] for end in sorted(selected)]


def revenue_cagr(history: list[Mapping]) -> Metric:
    """Oldest-to-latest selected period CAGR using actual fiscal year count.

    Missing intervening years are allowed, but any observed change of period
    length, fiscal year-end, scope or currency makes comparability unknown.
    """
    if len(history) < 2:
        return Metric(None, "At least two comparable years are required.")
    first, last = history[0], history[-1]
    for row in history[1:]:
        reason = comparable_periods(first, row)
        if reason:
            return Metric(None, reason)
    years = parse_date(last["period_end"]).year - parse_date(first["period_end"]).year
    if years <= 0:
        return Metric(None, "A positive number of years is required.")
    latest = number(last.get("revenue"))
    if latest is None or latest < 0:
        return Metric(None, "Final revenue is missing, invalid or negative.")
    base = ratio(latest, first.get("revenue"), "Starting revenue")
    if base.value is None:
        return base
    result = number(base.value ** (1 / years) - 1)
    return Metric(result, f"{first['period_end']} to {last['period_end']}; {years} years.")


def interest_completeness(raw_json: object) -> str:
    try:
        payload = json.loads(raw_json) if isinstance(raw_json, str) else {}
        costs = payload["resultatregnskapResultat"]["finansresultat"]["finanskostnad"]
        count = sum(number(costs.get(key)) is not None for key in (
            "rentekostnadSammeKonsern", "annenRentekostnad"
        ))
    except (KeyError, TypeError, ValueError, AttributeError):
        count = 0
    return {0: "Unknown", 1: "Partial subtotal", 2: "Both components reported"}[count]


def record_coverage(row: Mapping, *, as_of: date | None = None) -> dict:
    today = as_of or datetime.now(timezone.utc).date()
    end = parse_date(row.get("period_end"))
    try:
        timestamp = datetime.fromisoformat(str(row.get("retrieved_at")))
        retrieved = timestamp.astimezone(timezone.utc).date() if timestamp.tzinfo else None
    except ValueError:
        retrieved = None
    core = ("revenue", "operating_profit", "annual_result", "total_assets", "equity", "total_debt")
    missing = [field for field in core if number(row.get(field)) is None]
    return {
        "period_kind": period_kind(row),
        "period_days": period_days(row),
        "coverage": "Complete core figures" if not missing else "Partial core figures",
        "missing_fields": ", ".join(missing),
        "retrieval_age_days": (today - retrieved).days if retrieved and retrieved <= today else None,
        "period_age_days": (today - end).days if end and end <= today else None,
        "interest_completeness": interest_completeness(row.get("raw_json")),
    }


@dataclass
class FinancialAnalysis:
    history: list[dict]
    cagr: Metric
    excluded_periods: int


def analyse_financials(records: Iterable[Mapping], account_type: str) -> FinancialAnalysis:
    source = list(records)
    history = select_history(source, account_type)
    enriched = []
    for index, row in enumerate(history):
        metrics = record_metrics(row)
        metrics["revenue_yoy"] = (
            revenue_growth(history[index - 1], row) if index
            else Metric(None, "No previous period is cached.")
        )
        enriched.append({**row, "period_kind": period_kind(row), "metrics": metrics})
    return FinancialAnalysis(
        enriched, revenue_cagr(history),
        sum(row.get("account_type") == account_type for row in source) - len(history),
    )
