"""Streamlit controls for explicit, local evidence-package generation."""

from __future__ import annotations

import streamlit as st

from src.memo_views import render_sourcing_memo

from src.evidence_package import (
    EvidencePackageError, SCOPE_LABELS, available_scopes, capture_snapshot,
    generate_package, preview_selection,
)


def render_evidence_package(company: dict) -> None:
    org_number = str(company.get("org_number") or "")
    st.subheader("Sourcing evidence package")
    st.caption(
        "Generate a self-contained HTML brief and canonical JSON evidence file in one ZIP. "
        "Generation reads the local cache only and makes no network request or database write."
    )
    try:
        preview_snapshot = capture_snapshot(org_number)
    except EvidencePackageError as error:
        st.error(str(error))
        return
    scopes = available_scopes(preview_snapshot)
    requested_scope = None
    if scopes:
        requested_scope = st.selectbox(
            "Evidence package account scope", scopes,
            format_func=lambda scope: f"{SCOPE_LABELS.get(scope, scope)} ({scope})",
            key=f"evidence_scope_{org_number}",
        )
    preview = preview_selection(preview_snapshot, requested_scope)
    period = preview["selected_period"]
    if period:
        st.caption(
            f"Preview: {SCOPE_LABELS.get(str(preview['resolved_scope']), preview['resolved_scope'])} "
            f"({preview['resolved_scope']}) · {period['period_start']} to {period['period_end']}."
        )
    elif preview["resolved_scope"]:
        st.info(f"No eligible full-year {preview['resolved_scope']} accounts are cached. A registry-first package can still be generated.")
    else:
        st.info("No financial records are cached. A registry-only package can still be generated.")
    state_key = f"evidence_package_{org_number}_{requested_scope or 'registry'}"
    if st.button("Generate evidence package", key=f"generate_evidence_{org_number}"):
        try:
            with st.spinner("Capturing local evidence and building package…"):
                package = generate_package(capture_snapshot(org_number), requested_scope=requested_scope)
        except (EvidencePackageError, ValueError) as error:
            st.error(str(error))
        else:
            st.session_state[state_key] = package
            actual_period = package.evidence["selection"].get("selected_period_identity")
            actual_preview = None if actual_period is None else {key: actual_period.get(key) for key in ("period_start", "period_end", "account_type")}
            if actual_preview != period:
                st.warning("The cached selection changed after the preview. The generated package uses the updated selection shown below.")
            st.success("Evidence package generated from a frozen local snapshot.")
    package = st.session_state.get(state_key)
    if package is not None:
        selection = package.evidence["selection"]
        selected = selection.get("selected_period_identity")
        period_label = f"{selected.get('period_start')} to {selected.get('period_end')}" if selected else "registry only"
        st.caption(
            f"Generated package: scope {selection.get('resolved_scope') or 'none'} · "
            f"period {period_label} · snapshot {package.evidence['manifest']['generated_at']}."
        )
        st.download_button(
            "Download evidence package ZIP", data=package.zip_bytes,
            file_name=package.filename, mime="application/zip",
            key=f"download_evidence_{org_number}_{requested_scope or 'registry'}", width="stretch",
        )
        memo_identity = f"{org_number}_{requested_scope or 'registry'}_{package.evidence['manifest']['package_id']}_{package.evidence['manifest']['checksum']['value']}"
        render_sourcing_memo(package, memo_identity)
