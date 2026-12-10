"""Streamlit rendering of cached financial analysis; calculations live elsewhere."""

import pandas as pd
import streamlit as st

from src.financial_formatters import (
    SCALES, MONEY_FIELDS, RATIO_LABELS, financial_statement_frame,
    format_amount, format_metric, trend_chart_frame,
)
from src.financial_metrics import analyse_financials, currency_code, record_coverage


ACCOUNT_LABELS = {"SELSKAP": "Standalone (SELSKAP)", "KONSERN": "Consolidated (KONSERN)"}
COVERAGE_DISCLOSURE = (
    "Coverage is limited to locally cached API records. The open Brreg service generally "
    "provides the latest filed accounts; earlier years and consolidated accounts may be "
    "unavailable. Refreshing does not guarantee a historical series."
)


def render_financial_analysis(cached: pd.DataFrame, org_number: str) -> None:
    records = cached.to_dict("records")
    available = [kind for kind in ACCOUNT_LABELS if kind in set(cached["account_type"])]
    # get_financials orders records using the same policy as the shortlist lookup.
    default = str(cached.iloc[0]["account_type"])
    account_type = st.selectbox(
        "Accounts for financial analysis", available, index=available.index(default),
        format_func=ACCOUNT_LABELS.get, key=f"financial_scope_{org_number}",
    )
    scale = st.selectbox("Financial amount scale", list(SCALES), index=2, key=f"financial_scale_{org_number}")
    analysis = analyse_financials(records, account_type)
    if not analysis.history:
        st.warning("No valid accounting periods are available for this account type.")
        return
    latest = analysis.history[-1]
    coverage = record_coverage(latest)
    st.caption(
        f"{len(analysis.history)} selected period(s): {analysis.history[0]['period_end']} to "
        f"{latest['period_end']} · {ACCOUNT_LABELS[account_type]}. "
        f"{analysis.excluded_periods} alternative or invalid period(s) excluded from analysis."
    )
    st.caption(
        f"Latest selected period: {latest['period_start']} to {latest['period_end']} "
        f"({coverage['period_kind']}, {coverage['period_days']} days). "
        f"Source: {latest.get('source') or 'Unknown'} · Retrieved: {latest.get('retrieved_at') or 'Unknown'}. "
        f"Cache age: {coverage['retrieval_age_days'] if coverage['retrieval_age_days'] is not None else 'Unknown'} days · "
        f"Period age: {coverage['period_age_days'] if coverage['period_age_days'] is not None else 'Unknown'} days."
    )
    st.caption(
        "Amounts use the reported currency with the selected display scale; no FX conversion. "
        "Revenue = reported operating income; EBIT = operating profit; net income = annual result. "
        "Retrieval time is not a filing date or confirmation that accounts are up to date."
    )
    if coverage["missing_fields"]:
        st.info("Missing core figures for the selected latest period: " + coverage["missing_fields"])
    if coverage["period_kind"] != "Full year":
        st.warning("The latest record is a stub or extended period. Values are not annualised; annual growth is unknown.")

    amounts = st.columns(3)
    for column, field in zip(amounts, list(MONEY_FIELDS)[:3]):
        column.metric(MONEY_FIELDS[field], format_amount(latest.get(field), latest.get("currency"), scale))
    ratios = st.columns(4)
    for column, field in zip(ratios, list(RATIO_LABELS)[:4]):
        metric = latest["metrics"][field]
        column.metric(RATIO_LABELS[field], format_metric(metric.value, multiple=field == "debt_equity"), help=metric.reason or None)
    growth = st.columns(2)
    yoy = latest["metrics"]["revenue_yoy"]
    growth[0].metric("Revenue YoY", format_metric(yoy.value), help=yoy.reason or None)
    growth[1].metric("Revenue CAGR", format_metric(analysis.cagr.value), help=analysis.cagr.reason or None)
    if analysis.cagr.reason:
        st.caption("CAGR: " + analysis.cagr.reason)

    currencies = sorted({code for row in analysis.history if (code := currency_code(row.get("currency")))})
    if currencies:
        latest_currency = currency_code(latest.get("currency"))
        chart_currency = st.selectbox(
            "Chart currency", currencies,
            index=currencies.index(latest_currency) if latest_currency in currencies else 0,
            key=f"financial_currency_{org_number}",
        )
        chart_data = trend_chart_frame(analysis.history, chart_currency, scale)
        st.subheader("Financial trends")
        st.caption("Full-year amounts only. Gaps, missing figures and currency changes break the lines; isolated observations appear as points.")
        for title, names in (("Revenue history", ["Revenue"]), ("EBIT and net-income history", ["EBIT", "Net income"])):
            data = chart_data.loc[chart_data["Metric"].isin(names)]
            if data.empty:
                st.info(f"{title}: no full-year figures in {chart_currency} are cached.")
                continue
            st.vega_lite_chart(data, {
                "title": title,
                "mark": {"type": "line", "point": True},
                "encoding": {
                    "x": {"field": "Period end", "type": "temporal", "title": "Accounting period end"},
                    "y": {"field": "Amount", "type": "quantitative", "title": f"{chart_currency} ({scale.lower()})"},
                    "color": {"field": "Metric", "type": "nominal"},
                    "detail": {"field": "Segment", "type": "nominal"},
                    "tooltip": [{"field": field} for field in ("Period end", "Metric", "Amount", "Currency", "Scale")],
                },
            }, width="stretch")
    else:
        st.info("Charts are unavailable because the currency is unknown.")

    with st.expander("Historical ratios and calculation notes"):
        rows = []
        for row in analysis.history:
            item = {"Period end": row["period_end"], "Period": row["period_kind"], "Currency": row.get("currency")}
            for field, metric in row["metrics"].items():
                item[RATIO_LABELS[field]] = format_metric(metric.value, multiple=field == "debt_equity")
                item[f"{RATIO_LABELS[field]} note"] = metric.reason
            rows.append(item)
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption(
            "Margins use positive revenue; equity ratio uses positive assets; debt/equity uses "
            "positive equity. Negative profits and negative equity ratios are retained. "
            "Missing or non-positive denominators produce Unknown. YoY needs consecutive "
            "full years in the same currency and scope; CAGR uses the stated endpoint years."
        )
    with st.expander("All cached financial statements", expanded=False):
        st.dataframe(financial_statement_frame(cached, scale), hide_index=True, width="stretch")
        st.caption("Alternative periods and account scopes remain stored. Blank monetary cells mean unknown.")
