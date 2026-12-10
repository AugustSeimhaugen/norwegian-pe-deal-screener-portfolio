"""Financial assessment presentation; policy and arithmetic live in pure modules."""

from dataclasses import asdict

import pandas as pd
import streamlit as st

from src.financial_scoring import assess_financials
from src.financial_score_policy import CANONICAL_FINANCIAL_V1
from src.peer_comparison import annual_periods


SCOPE_LABELS = {"SELSKAP": "Standalone (SELSKAP)", "KONSERN": "Consolidated (KONSERN)"}


def render_financial_score(company: dict, cached: pd.DataFrame) -> None:
    st.subheader("Financial screening score")
    st.caption(f"Canonical {CANONICAL_FINANCIAL_V1.version}: reported operating profitability, equity cushion and recent growth. "
               "Separate from the registry score; peer percentiles do not contribute. "
               "This is a screening heuristic, not a valuation, credit rating or investment recommendation.")
    records = cached.to_dict("records")
    scopes = [scope for scope in CANONICAL_FINANCIAL_V1.scope_preference if annual_periods(records, scope)]
    scope = st.selectbox("Financial score account scope", scopes, format_func=SCOPE_LABELS.get,
                         key=f"financial_score_scope_{company.get('org_number', '')}") if scopes else None
    result = assess_financials(company, records, account_type=scope)
    if result.evidence:
        current = result.evidence[0]
        st.caption(f"{result.account_type} · {current['period_start']} to {current['period_end']} · "
                   f"Assessed {result.as_of} · {'Historical' if result.historical else 'Annual assessment'}")
    for warning in result.warnings:
        st.warning(warning)
    if result.score is not None:
        st.metric("Financial score" + (" (historical)" if result.historical else ""), f"{result.score:.1f} / 100")
        st.caption(f"Raw weighted total: {result.raw_score:.1f} / 100. "
                   f"Weighted coverage: {result.coverage_weight:g}%. Coverage is not a confidence probability.")
    else:
        st.info(result.reason)
        if result.partial_points is not None:
            st.caption(f"Observed contributions: {result.partial_points:.1f} of {result.partial_maximum:g} available points. "
                       f"Weighted coverage: {result.coverage_weight:g}%. No overall score; unassessed points are not zero.")
        elif result.components:
            st.caption(f"Weighted coverage: {result.coverage_weight:g}%. No overall score or subtotal.")
    for cap in result.caps:
        st.warning(f"Provisional v1 guardrail: {cap['explanation']} Maximum overall score {cap['maximum']:g}. "
                   "Applies when a complete score is available; revisit during calibration.")
    if result.components:
        st.dataframe(pd.DataFrame([{
            "Component": c["label"], "Value": "Unknown" if c["value"] is None else f"{c['value']:.2%}",
            "Component score / 100": c["component_score"], "Maximum points": c["weight"],
            "Points": c["points"], "Formula": c["formula"], "Missing-data reason": c["reason"],
        } for c in result.components]), hide_index=True, width="stretch")
    with st.expander("Financial score policy and evidence"):
        st.caption("Anchors use fractions (0.10 = 10%) and linear interpolation; endpoints saturate. "
                   "Inputs and calculations below retain full precision. Changes to parameters require a new policy identity. "
                   "Financial-sector NACE divisions 64–66 are excluded; sector classification alone cannot establish business-model suitability.")
        st.json(asdict(result))
