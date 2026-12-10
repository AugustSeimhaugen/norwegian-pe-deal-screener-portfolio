"""Financial presentation and export helpers without a Streamlit dependency."""

from datetime import date

import pandas as pd

from src.financial_metrics import (
    currency_code, number, record_coverage, record_metrics, comparable_periods,
)
from src.financial_policy import parse_date, period_kind


SCALES = {"Units": 1, "Thousands": 1_000, "Millions": 1_000_000}
MONEY_FIELDS = {
    "revenue": "Revenue",
    "operating_profit": "EBIT",
    "annual_result": "Net income",
    "total_assets": "Assets",
    "equity": "Equity",
    "short_term_debt": "Short-term debt",
    "long_term_debt": "Long-term debt",
    "total_debt": "Total debt",
    "interest_expense": "Reported interest expense",
}
RATIO_LABELS = {
    "ebit_margin": "EBIT margin",
    "net_margin": "Net margin",
    "equity_ratio": "Equity ratio",
    "debt_equity": "Debt / equity",
    "revenue_yoy": "Revenue YoY",
}


def format_amount(value: object, currency: object, scale: str = "Millions") -> str:
    amount = number(value)
    if amount is None:
        return "Unknown"
    code = currency_code(currency) or "Currency unknown"
    suffix = {"Units": "units", "Thousands": "thousand", "Millions": "million"}[scale]
    return f"{code} {amount / SCALES[scale]:,.2f} {suffix}"


def format_metric(value: object, *, multiple: bool = False) -> str:
    amount = number(value)
    if amount is None:
        return "Unknown"
    return f"{amount:,.2f}×" if multiple else f"{amount:.1%}"


def financial_statement_frame(frame: pd.DataFrame, scale: str = "Units") -> pd.DataFrame:
    """Amounts have a separate currency and scale column; no currency conversion."""
    rows = []
    for row in frame.to_dict("records"):
        output = {
            "Period start": row.get("period_start"),
            "Period end": row.get("period_end"),
            "Period": period_kind(row),
            "Account type": row.get("account_type"),
            "Currency": currency_code(row.get("currency")) or "Unknown",
            "Amount scale": scale.lower(),
        }
        for field, label in MONEY_FIELDS.items():
            value = number(row.get(field))
            output[label] = value / SCALES[scale] if value is not None else None
        for field, metric in record_metrics(row).items():
            output[RATIO_LABELS[field]] = format_metric(metric.value, multiple=field == "debt_equity")
        coverage = record_coverage(row)
        output.update({
            "Interest completeness": coverage["interest_completeness"],
            "Missing core fields": coverage["missing_fields"],
            "Retrieved at (UTC)": row.get("retrieved_at"),
            "Source": row.get("source"),
        })
        rows.append(output)
    return pd.DataFrame(rows)


def trend_chart_frame(history: list[dict], currency: str, scale: str) -> pd.DataFrame:
    """Separate line segments at missing years/amounts, stubs and currency changes."""
    output = []
    for field, label in list(MONEY_FIELDS.items())[:3]:
        segment = 0
        previous = None
        for row in history:
            amount = number(row.get(field))
            if (period_kind(row) != "Full year"
                    or currency_code(row.get("currency")) != currency or amount is None):
                segment += 1
                previous = None
                continue
            if previous is not None and (
                comparable_periods(previous, row)
                or parse_date(row["period_end"]).year - parse_date(previous["period_end"]).year != 1
            ):
                segment += 1
            output.append({
                "Period end": row["period_end"], "Metric": label,
                "Amount": amount / SCALES[scale], "Segment": f"{label}-{segment}",
                "Currency": currency, "Scale": scale.lower(),
            })
            previous = row
    return pd.DataFrame(output, columns=["Period end", "Metric", "Amount", "Segment", "Currency", "Scale"])


def append_shortlist_financials(
    registry_export: pd.DataFrame, latest: pd.DataFrame, *, as_of: date | None = None,
) -> pd.DataFrame:
    """Left join one complete selected record per company, with raw unit figures.

    Never mix years/scopes to fill holes. Uncached companies remain in the export.
    """
    fields = ["period_start", "period_end", "accounting_year", "account_type", "currency",
              *MONEY_FIELDS, "source", "source_record_id", "retrieved_at"]
    rows = []
    for record in latest.to_dict("records"):
        output = {"organisation_number": str(record["org_number"])}
        output.update({f"financial_{field}": record.get(field) for field in fields})
        output["financial_currency"] = currency_code(record.get("currency"))
        output["financial_amount_scale"] = "units"
        output.update({f"financial_{field}": value for field, value in record_coverage(record, as_of=as_of).items()})
        for field, metric in record_metrics(record).items():
            output[f"financial_{field}"] = metric.value
            output[f"financial_{field}_note"] = metric.reason
        rows.append(output)
    columns = ["organisation_number", *[f"financial_{field}" for field in fields],
               "financial_amount_scale", "financial_period_kind", "financial_period_days",
               "financial_coverage", "financial_missing_fields", "financial_retrieval_age_days",
               "financial_period_age_days", "financial_interest_completeness"]
    for field in ("ebit_margin", "net_margin", "equity_ratio", "debt_equity"):
        columns.extend((f"financial_{field}", f"financial_{field}_note"))
    result = registry_export.merge(
        pd.DataFrame(rows, columns=columns), on="organisation_number", how="left", validate="one_to_one",
    )
    result["financial_coverage"] = result["financial_coverage"].fillna("Not cached")
    return result
