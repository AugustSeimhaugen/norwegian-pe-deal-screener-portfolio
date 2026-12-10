"""Compact Streamlit presentation of the independently calculated peer benchmark."""

import math
import sqlite3

import pandas as pd
import streamlit as st

from src.financial_formatters import SCALES, format_amount, format_metric
from src.financial_metrics import currency_code
from src.peer_comparison import METRIC_LABELS, MIN_PERCENTILE_PEERS, PeerCohort, annual_periods, nace_code
from src.peer_data import PeerCapacityError, load_peer_comparison


SCOPE_LABELS = {"SELSKAP": "Standalone (SELSKAP)", "KONSERN": "Consolidated (KONSERN)"}
INDUSTRY_LABELS = {"exact": "Exact NACE industry", "division": "Two-digit NACE division"}
POPULATION_LABELS = {"cached": "All companies with cached financials", "shortlist": "Shortlisted companies only"}
PEER_PAGE_SIZE = 25


def display_value(field, value, currency, scale):
    if field == "revenue":
        return format_amount(value, currency, scale)
    return format_metric(value, multiple=field == "debt_equity")


def summary_frame(comparison, scale):
    rows = []
    currency = comparison.target.get("currency")
    for field, statistic in comparison.statistics.items():
        notes = []
        if statistic.valid_peers < MIN_PERCENTILE_PEERS:
            notes.append("Insufficient sample: fewer than 3 valid peers; percentile withheld.")
        if statistic.target.value is None:
            notes.append("Target: " + statistic.target.reason)
        notes.extend(f"{count} excluded: {reason}" for reason, count in sorted(statistic.exclusions.items()))
        rows.append({
            "Metric": METRIC_LABELS[field],
            "Target": display_value(field, statistic.target.value, currency, scale),
            "Peer median": display_value(field, statistic.median, currency, scale),
            "Lower quartile (Q1)": display_value(field, statistic.lower_quartile, currency, scale),
            "Upper quartile (Q3)": display_value(field, statistic.upper_quartile, currency, scale),
            "Percentile": "Unknown" if statistic.percentile is None else f"{statistic.percentile:.1f}%",
            "Valid peers": statistic.valid_peers,
            "Notes": " ".join(notes),
        })
    return pd.DataFrame(rows)


def peer_table_frame(comparison, company_name, scale, page=1):
    start = (page - 1) * PEER_PAGE_SIZE
    records = [("Target", {**comparison.target, "name": company_name})]
    records += [("Peer", row) for row in comparison.peers[start:start + PEER_PAGE_SIZE]]
    rows = []
    for role, row in records:
        output = {
            "Role": role, "Company": row.get("name"), "Organisation number": row["org_number"],
            "Period start": row["period_start"], "Period end": row["period_end"],
            "Accounts": row["account_type"], "Currency": currency_code(row.get("currency")) or "Unknown",
        }
        for field, metric in row["metrics"].items():
            output[METRIC_LABELS[field]] = display_value(field, metric.value, row.get("currency"), scale)
        output["Metric notes"] = " | ".join(
            f"{METRIC_LABELS[field]}: {metric.reason}" for field, metric in row["metrics"].items() if metric.reason
        )
        output["Retrieved at"] = row.get("retrieved_at")
        output["Source"] = row.get("source")
        rows.append(output)
    return pd.DataFrame(rows)


def distribution_frame(comparison, field, scale):
    rows = []
    for role, record in [("Target", comparison.target), *[("Peer", row) for row in comparison.peers]]:
        value = record["metrics"][field].value
        if value is not None:
            # Presentation scaling only; all cohort metrics/statistics are precomputed.
            factor = 1 / SCALES[scale] if field == "revenue" else (1 if field == "debt_equity" else 100)
            rows.append({"Role": role, "Value": value * factor, "Organisation number": record["org_number"],
                         "Period end": record["period_end"], "Currency": record.get("currency")})
    return pd.DataFrame(rows)


def render_peer_comparison(company: dict, cached: pd.DataFrame) -> None:
    st.subheader("Cached financial peer comparison")
    st.caption(
        "This is a comparison of locally cached companies, not the Norwegian market. "
        "No financial records are fetched by this section; the target is excluded from every benchmark."
    )
    if cached.empty:
        st.info("Peer comparison requires a cached full-year target record.")
        return
    code = nace_code(company.get("nace_code"))
    if code is None:
        st.info("Peer comparison is unavailable: the target has no valid primary NACE industry.")
        return
    records = cached.to_dict("records")
    histories = {scope: annual_periods(records, scope) for scope in SCOPE_LABELS}
    scopes = [scope for scope, history in histories.items() if history]
    if not scopes:
        st.info("Peer comparison requires a valid full-year target period; stub and invalid periods are excluded.")
        return
    org = str(company["org_number"])
    if not st.checkbox("Show cached peer comparison", key=f"peers_enabled_{org}"):
        return
    controls = st.columns(3)
    industry = controls[0].selectbox("Peer industry", list(INDUSTRY_LABELS),
                                    format_func=INDUSTRY_LABELS.get, key=f"peers_industry_{org}")
    population = controls[1].selectbox("Peer population", list(POPULATION_LABELS),
                                      format_func=POPULATION_LABELS.get, key=f"peers_population_{org}")
    scope = controls[2].selectbox("Peer account scope", scopes, format_func=SCOPE_LABELS.get,
                                 key=f"peers_scope_{org}")
    years = sorted(histories[scope], reverse=True)
    year = st.selectbox("Peer target period", years,
                        format_func=lambda value: f"{histories[scope][value]['period_start']} to {histories[scope][value]['period_end']}",
                        key=f"peers_year_{org}_{scope}")
    scale = st.selectbox("Peer revenue scale", list(SCALES), index=2, key=f"peers_scale_{org}")
    cohort = PeerCohort(org, code, year, scope, industry, population)
    try:
        comparison = load_peer_comparison(cohort)
    except (PeerCapacityError, ValueError) as error:
        st.warning(str(error))
        return
    except sqlite3.Error:
        st.error("The local peer cache could not be read. No financial request or database change was made.")
        return
    industry_code = code if industry == "exact" else code[:2]
    st.caption(
        f"Cohort: {INDUSTRY_LABELS[industry]} {industry_code} · {POPULATION_LABELS[population]} · "
        f"{SCOPE_LABELS[scope]} · period-end calendar year {year}. "
        "Full years only; one preferred period per company/year. Different fiscal month-ends may be included."
    )
    excluded = sum(comparison.excluded_companies.values())
    st.caption(
        f"{len(comparison.peers) + excluded:,} cached company candidates considered; "
        f"{excluded:,} excluded; {len(comparison.peers):,} peers have an eligible period. "
        "Metric-specific valid counts may be smaller. Registry-only companies are not candidates."
    )
    if any(item.valid_peers < MIN_PERCENTILE_PEERS for item in comparison.statistics.values()):
        st.warning("Insufficient sample for one or more metrics: at least 3 valid peers are required for a percentile.")
    st.dataframe(summary_frame(comparison, scale), hide_index=True, width="stretch")
    st.caption(
        "Percentile = 100 × (peers below target + half of exact ties) / valid peers. "
        "Higher means numerically larger, not necessarily better—especially for debt/equity. "
        "Quartiles use linear interpolation. Three peers is only a minimum, not proof of a representative sample."
    )
    with st.expander("Peer exclusions and comparability"):
        for label, counts in (("Company exclusions (first applicable reason)", comparison.excluded_companies),
                              ("Discarded records in the selected scope/year (includes unparseable end dates)", comparison.excluded_periods)):
            st.caption(label)
            st.dataframe(pd.DataFrame([{"Reason": reason, "Count": count} for reason, count in sorted(counts.items())],
                                      columns=["Reason", "Count"]), hide_index=True, width="stretch")
        st.caption(
            "Revenue benchmarks require the target's known reported currency; ratios can cross currencies. "
            "Each company's YoY still requires its own consecutive full years with matching currency and fiscal year-end. "
            "Missing values and non-positive denominators follow the financial metric rules and remain Unknown. "
            "Current primary NACE is used, not historical industry membership. Distressed companies are not automatically removed. "
            "Retrieval timestamps are shown below and are not filing dates or proof of current accounts."
        )
    st.markdown("**Peer records**")
    page_count = max(1, math.ceil(len(comparison.peers) / PEER_PAGE_SIZE))
    page = st.selectbox("Peer table page", list(range(1, page_count + 1)), key=f"peers_page_{org}")
    st.dataframe(peer_table_frame(comparison, company.get("name"), scale, page), hide_index=True, width="stretch")
    st.caption(f"Target plus up to {PEER_PAGE_SIZE} peers per page. Statistics and distribution use all eligible peers, not just this page.")
    field = st.selectbox("Peer distribution metric", list(METRIC_LABELS), format_func=METRIC_LABELS.get,
                         key=f"peers_metric_{org}")
    data = distribution_frame(comparison, field, scale)
    if data.empty:
        st.info("No valid observations are available for this distribution.")
    else:
        unit = f"{currency_code(comparison.target.get('currency')) or 'Currency unknown'} ({scale.lower()})" if field == "revenue" else ("multiple" if field == "debt_equity" else "%")
        st.vega_lite_chart(data, {
            "title": f"Cached peer distribution: {METRIC_LABELS[field]}",
            "mark": {"type": "point", "filled": True, "size": 95, "opacity": .65},
            "encoding": {
                "x": {"field": "Value", "type": "quantitative", "title": f"{METRIC_LABELS[field]} ({unit})", "scale": {"zero": False}},
                "y": {"field": "Role", "type": "nominal", "sort": ["Target", "Peer"]},
                "shape": {"field": "Role", "type": "nominal", "scale": {"domain": ["Target", "Peer"], "range": ["diamond", "circle"]}},
                "color": {"field": "Role", "type": "nominal"},
                "tooltip": [{"field": key} for key in ("Role", "Organisation number", "Value", "Period end", "Currency")],
            },
        }, width="stretch")
        st.caption("Each point is one company; identical values overlap. No composite peer score is calculated.")
