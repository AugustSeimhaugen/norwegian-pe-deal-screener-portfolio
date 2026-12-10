"""Streamlit front end for the Norwegian PE Deal Screener."""

from __future__ import annotations

import math
from dataclasses import asdict

import pandas as pd
import streamlit as st

from src.brreg_financial_api import FinancialApiError
from src.brreg_registry_api import RegistryApiError
from src.config import (
    FinancialApiConfigurationError,
    RegistryApiConfigurationError,
)
from src.database import (
    DEAL_STATUSES,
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
    get_shortlisted_org_numbers,
    initialize_database,
    list_shortlist,
    remove_from_shortlist,
    search_companies,
    update_shortlist_entry,
)
from src.financials import (
    refresh_company_financials,
    refresh_shortlist_financials,
)
from src.financial_formatters import append_shortlist_financials, financial_statement_frame
from src.financial_views import COVERAGE_DISCLOSURE, render_financial_analysis
from src.peer_views import render_peer_comparison
from src.financial_score_views import render_financial_score
from src.evidence_package_views import render_evidence_package
from src.news_views import purge_news_cache, render_company_news
from src.formatters import (
    company_status,
    format_date,
    format_export_frame,
    format_registry_flag,
    format_results_frame,
    format_website,
    registry_scores_for_frame,
)
from src.registry import refresh_company_registry
from src.scoring import RegistryScore, calculate_registry_score


PAGE_SIZE_OPTIONS = (25, 50, 100)
EXPORT_ROW_LIMIT = 100_000
STATUS_LABELS = {
    "any": "Any",
    "yes": "Yes",
    "no": "No",
    "unknown": "Unknown / not imported",
}
SORT_LABELS = {
    "name_asc": "Company name (A–Z)",
    "name_desc": "Company name (Z–A)",
    "registered_newest": "Registration date (newest)",
    "registered_oldest": "Registration date (oldest)",
    "municipality_asc": "Municipality",
    "nace_asc": "NACE code",
}
FILTER_WIDGET_KEYS = (
    "search_term",
    "legal_forms",
    "municipality_numbers",
    "county_numbers",
    "nace_codes",
    "registration_years",
    "vat_status",
    "employer_status",
    "exclude_distressed",
    "sort_order",
    "page_size",
    "page_number",
)

INTEREST_EXPENSE_DISCLOSURE = (
    "Interest expense sums the components Brreg reports. If only one component "
    "is supplied, the displayed value is a reported subtotal, not a complete "
    "total with the missing component assumed to be zero."
)


@st.cache_data(ttl=3_600, show_spinner=False)
def cached_filter_options(data_version: str | None) -> dict[str, object]:
    del data_version
    return get_filter_options()


@st.cache_data(ttl=300, show_spinner=False)
def cached_result_count(filters: CompanyFilters, data_version: str | None) -> int:
    del data_version
    return count_companies(filters)


@st.cache_data(ttl=300, show_spinner=False)
def cached_result_page(
    filters: CompanyFilters,
    sort_order: str,
    page_size: int,
    offset: int,
    data_version: str | None,
) -> pd.DataFrame:
    del data_version
    return search_companies(
        filters,
        limit=page_size,
        offset=offset,
        sort=sort_order,
    )


@st.cache_data(ttl=300, show_spinner=False)
def cached_filtered_csv(
    filters: CompanyFilters,
    sort_order: str,
    total_count: int,
    data_version: str | None,
) -> bytes:
    del data_version
    frame = search_companies(
        filters,
        limit=max(1, total_count),
        offset=0,
        sort=sort_order,
    )
    export_frame = format_export_frame(frame)
    return ("\ufeff" + export_frame.to_csv(index=False)).encode("utf-8")


def clear_registry_query_caches() -> None:
    """Invalidate data derived from company rows after a profile refresh."""

    cached_filter_options.clear()
    cached_result_count.clear()
    cached_result_page.clear()
    cached_filtered_csv.clear()


def render_registry_score(score: RegistryScore) -> None:
    """Render the registry heuristic and every point contribution."""

    st.subheader("Registry-based screening heuristic")
    score_columns = st.columns([1, 3])
    score_columns[0].metric("Registry score", f"{score.total_score}/100")
    score_columns[1].caption(
        "A deterministic sourcing heuristic based only on imported Brreg fields. "
        "It is not investment advice and does not use financial performance data."
    )
    if score.is_distressed:
        st.error(
            "One or more Brreg distress flags are active. "
            f"The score is capped at {score.score_cap}/100 "
            f"(uncapped: {score.uncapped_score}/100)."
        )

    breakdown = pd.DataFrame(
        [
            {
                "Signal": component.label,
                "Points": component.points,
                "Explanation": component.explanation,
            }
            for component in score.components
        ]
    )
    st.dataframe(
        breakdown,
        hide_index=True,
        width="stretch",
        column_config={
            "Signal": st.column_config.TextColumn(width="medium"),
            "Points": st.column_config.NumberColumn(format="%+d", width="small"),
            "Explanation": st.column_config.TextColumn(width="large"),
        },
    )


def render_company_financials(org_number: str) -> pd.DataFrame:
    """Show cached accounts and an explicit single-company refresh action."""

    st.subheader("Financial statements")
    st.caption(
        "Structured annual-account fields from the official Brønnøysundregistrene "
        "Regnskapsregister API. Missing figures remain unknown; no website or PDF "
        "data is parsed."
    )
    st.caption(INTEREST_EXPENSE_DISCLOSURE)
    st.caption(COVERAGE_DISCLOSURE)
    if st.button(
        "Refresh financials from Brreg",
        key=f"refresh_financials_{org_number}",
    ):
        try:
            with st.spinner("Retrieving official financial records…"):
                records = refresh_company_financials(org_number)
        except (FinancialApiConfigurationError, FinancialApiError) as error:
            st.error(str(error))
        else:
            if records:
                st.success(f"Cached {len(records)} financial record(s).")
            else:
                st.info("Brreg returned no structured financial records.")

    cached = get_financials(org_number)
    if cached.empty:
        st.info(
            "No financial records are cached yet. Refresh this company on demand "
            "to query the official API."
        )
        return cached
    render_financial_analysis(cached, org_number)
    return cached


def render_shortlist_financials(entries: pd.DataFrame) -> pd.DataFrame:
    """Offer a bounded refresh and show the latest cached record per shortlist row."""

    st.subheader("Shortlist financials")
    st.caption(
        "Financial data is never fetched for the full company universe. This action "
        "requests only the companies currently in your shortlist."
    )
    st.caption(INTEREST_EXPENSE_DISCLOSURE)
    st.caption(COVERAGE_DISCLOSURE)
    org_numbers = tuple(str(value) for value in entries["org_number"])
    if st.button("Refresh financials for shortlist from Brreg", width="stretch"):
        try:
            with st.spinner(
                f"Refreshing {len(org_numbers)} shortlisted company/companies…"
            ):
                result = refresh_shortlist_financials(org_numbers)
        except FinancialApiConfigurationError as error:
            st.error(str(error))
        else:
            if result.records_cached:
                st.success(
                    f"Cached {result.records_cached} record(s) for "
                    f"{result.refreshed_companies} company/companies."
                )
            if result.unavailable_companies:
                st.info(
                    "No structured records were returned for: "
                    + ", ".join(result.unavailable_companies)
                )
            if result.errors:
                st.warning("Some refreshes failed: " + " | ".join(result.errors))

    cached = get_latest_financials_for_org_numbers(org_numbers)
    st.caption(
        f"Financial records cached for {len(cached)} of {len(org_numbers)} shortlisted companies. "
        "Latest period end is selected, then standalone scope and full-year periods "
        "at that date. Missing figures stay blank in CSV exports; amounts are in "
        "reported currency units and ratios are fractions (0.2 = 20%)."
    )
    if cached.empty:
        st.info("No shortlist financial records are cached yet.")
        return cached

    company_names = entries.set_index("org_number")["name"].to_dict()
    shortlist_display = financial_statement_frame(cached, "Units")
    shortlist_display.insert(0, "Company", cached["org_number"].map(company_names).to_numpy())
    shortlist_display.insert(0, "Organisation number", cached["org_number"].to_numpy())
    st.dataframe(
        shortlist_display,
        hide_index=True,
        width="stretch",
    )
    return cached


def render_profile_shortlist(org_number: str) -> None:
    """Render add/edit/remove shortlist controls for one company profile."""

    st.subheader("Shortlist")
    entry = get_shortlist_entry(org_number)
    if entry is None:
        st.caption("Save this company for review, outreach, or a passed decision.")
        if st.button("Add to shortlist", type="primary"):
            add_to_shortlist(org_number)
            st.success("Added to the shortlist with status Review.")
            st.rerun()
        return

    updated_at = str(entry.get("updated_at") or entry.get("created_at") or "")
    with st.container(border=True):
        status_value = str(entry.get("deal_status") or "Review")
        deal_status = st.selectbox(
            "Deal status",
            options=DEAL_STATUSES,
            index=DEAL_STATUSES.index(status_value),
            key=f"profile_status_{org_number}_{updated_at}",
        )
        notes = st.text_area(
            "Notes",
            value=str(entry.get("notes") or ""),
            placeholder="Add sourcing notes, next steps, or reasons for passing…",
            key=f"profile_notes_{org_number}_{updated_at}",
        )
        action_columns = st.columns(2)
        if action_columns[0].button(
            "Save shortlist details",
            type="primary",
            width="stretch",
        ):
            update_shortlist_entry(
                org_number,
                notes=notes,
                deal_status=deal_status,
            )
            st.success("Shortlist details saved.")
            st.rerun()
        if action_columns[1].button(
            "Remove from shortlist",
            width="stretch",
        ):
            remove_from_shortlist(org_number)
            st.success("Removed from the shortlist.")
            st.rerun()


def render_profile(org_number: str) -> None:
    company = get_company(org_number)
    if company is None:
        st.error(f"No company found with organisation number {org_number}.")
        if st.button("← Back to search"):
            st.query_params.clear()
            st.rerun()
        return

    if st.button("← Back to search", type="secondary"):
        st.query_params.clear()
        st.rerun()

    notice_key = f"registry_refresh_notice_{org_number}"
    refresh_notice = st.session_state.pop(notice_key, None)
    if refresh_notice:
        st.success(str(refresh_notice))

    st.title(str(company["name"]))
    st.caption(f"Organisation number {company['org_number']}")

    status = company_status(company)
    if status == "No distress flags":
        st.success(status)
    else:
        st.error(status)

    render_profile_shortlist(org_number)
    render_registry_score(calculate_registry_score(company))

    overview_columns = st.columns(4)
    overview_columns[0].metric("Legal form", company.get("org_form_code") or "—")
    overview_columns[1].metric("Municipality", company.get("municipality") or "—")
    overview_columns[2].metric("County", company.get("county") or "—")
    overview_columns[3].metric("Registered", format_date(company.get("registered_date")))

    st.subheader("Company overview")
    left, right = st.columns(2)
    with left:
        st.markdown(f"**Legal form:** {company.get('org_form_description') or '—'}")
        st.markdown(
            f"**Business address:** {company.get('business_address') or '—'}"
        )
        st.markdown(f"**Postal address:** {company.get('postal_address') or '—'}")
    with right:
        nace = " — ".join(
            value
            for value in (
                str(company.get("nace_code") or ""),
                str(company.get("nace_description") or ""),
            )
            if value
        )
        st.markdown(f"**Primary industry:** {nace or '—'}")
        website = format_website(company.get("website"))
        if website:
            st.link_button("Open company website", website)
        else:
            st.markdown("**Website:** —")

    st.subheader("Registry signals")
    signal_columns = st.columns(5)
    signal_columns[0].metric(
        "VAT registered", format_registry_flag(company.get("is_vat_registered"))
    )
    signal_columns[1].metric(
        "Registered employee count", format_registry_flag(company.get("is_employer"))
    )
    signal_columns[2].metric(
        "Bankrupt", format_registry_flag(company.get("is_bankrupt"))
    )
    signal_columns[3].metric(
        "Under liquidation",
        format_registry_flag(company.get("is_under_liquidation")),
    )
    signal_columns[4].metric(
        "Forced liquidation",
        format_registry_flag(company.get("is_under_forced_liquidation")),
    )
    st.caption(
        "Brreg's current v2 CSV provides whether an employee count is registered; "
        "it does not expose a separate employer-register membership flag."
    )

    brreg_url = (
        "https://virksomhet.brreg.no/nb/oppslag/enheter/"
        f"{company['org_number']}"
    )
    registry_actions = st.columns(2)
    if registry_actions[0].button(
        "Refresh registry data from Brreg",
        key=f"refresh_registry_{org_number}",
        width="stretch",
    ):
        try:
            with st.spinner("Retrieving the official company record…"):
                refresh_company_registry(org_number)
        except (RegistryApiConfigurationError, RegistryApiError) as error:
            st.error(str(error))
        else:
            clear_registry_query_caches()
            st.session_state[notice_key] = (
                "Company registry details refreshed from Brreg."
            )
            st.rerun()
    registry_actions[1].link_button(
        "Open official Brreg record",
        brreg_url,
        width="stretch",
    )

    cached_financials = render_company_financials(org_number)
    render_financial_score(company, cached_financials)
    render_evidence_package(company)
    render_peer_comparison(company, cached_financials)
    render_company_news(company)

    with st.expander("All stored registry fields"):
        field_labels = {
            "org_number": "Organisation number",
            "name": "Name",
            "org_form_code": "Legal form code",
            "org_form_description": "Legal form description",
            "municipality": "Municipality",
            "municipality_number": "Municipality number",
            "county": "County",
            "county_number": "County number",
            "nace_code": "NACE code",
            "nace_description": "NACE description",
            "registered_date": "Registration date",
            "is_vat_registered": "VAT registered",
            "is_employer": "Registered employee count",
            "is_bankrupt": "Bankrupt",
            "is_under_liquidation": "Under liquidation",
            "is_under_forced_liquidation": "Forced liquidation/dissolution",
            "website": "Website",
            "postal_address": "Postal address",
            "business_address": "Business address",
            "last_updated_at": "Local record updated",
        }
        boolean_fields = {
            "is_vat_registered",
            "is_employer",
            "is_bankrupt",
            "is_under_liquidation",
            "is_under_forced_liquidation",
        }
        details = [
            {
                "Field": field_labels.get(field, field),
                "Value": (
                    format_registry_flag(value)
                    if field in boolean_fields
                    else format_date(value)
                ),
            }
            for field, value in company.items()
            if field in field_labels
        ]
        st.dataframe(pd.DataFrame(details), hide_index=True, width="stretch")

    st.caption(
        "This is a screening tool, not investment advice. "
        "Registry fields can be incomplete or out of date."
    )


def render_shortlist() -> None:
    """Render the persistent shortlist workflow and CSV export."""

    st.title("Shortlist")
    st.caption(
        "Persistent sourcing notes and deal status. Entries are stored separately "
        "from imported Brreg rows and survive registry refreshes."
    )

    message = st.session_state.pop("_shortlist_message", None)
    if message:
        st.success(message)

    entries = list_shortlist()
    if entries.empty:
        st.info("Your shortlist is empty. Open a company profile to add the first entry.")
        if st.button("Browse companies", type="primary"):
            st.query_params.clear()
            st.rerun()
        return

    scores = registry_scores_for_frame(entries)
    score_by_org = {
        str(org_number): score
        for org_number, score in zip(entries["org_number"], scores, strict=True)
    }
    status_counts = entries["deal_status"].value_counts().to_dict()
    metrics = st.columns(4)
    metrics[0].metric("Shortlisted", f"{len(entries):,}")
    metrics[1].metric("Review", f"{int(status_counts.get('Review', 0)):,}")
    metrics[2].metric("Contact", f"{int(status_counts.get('Contact', 0)):,}")
    metrics[3].metric("Passed", f"{int(status_counts.get('Passed', 0)):,}")

    latest_financials = render_shortlist_financials(entries)

    export_frame = append_shortlist_financials(format_export_frame(entries), latest_financials)
    leading_columns = [
        "organisation_number",
        "name",
        "deal_status",
        "notes",
        "registry_screening_score",
        "registry_score_breakdown",
        "created_at",
        "updated_at",
    ]
    export_frame = export_frame[
        leading_columns
        + [column for column in export_frame.columns if column not in leading_columns]
    ]
    shortlist_csv = ("\ufeff" + export_frame.to_csv(index=False)).encode("utf-8")
    st.download_button(
        "Download shortlist CSV",
        data=shortlist_csv,
        file_name="norwegian_pe_shortlist.csv",
        mime="text/csv",
        width="stretch",
    )

    st.subheader("Manage shortlist")
    st.caption(
        "Edit notes or status directly, mark entries for removal, then save changes."
    )
    editor_frame = pd.DataFrame(
        {
            "Organisation number": entries["org_number"],
            "Company": entries["name"],
            "Registry score": [score.total_score for score in scores],
            "Deal status": entries["deal_status"],
            "Notes": entries["notes"].fillna(""),
            "Added": entries["created_at"],
            "Updated": entries["updated_at"],
            "Remove": False,
        }
    )
    edited = st.data_editor(
        editor_frame,
        hide_index=True,
        width="stretch",
        num_rows="fixed",
        key="shortlist_editor",
        disabled=(
            "Organisation number",
            "Company",
            "Registry score",
            "Added",
            "Updated",
        ),
        column_config={
            "Organisation number": st.column_config.TextColumn(width="small"),
            "Company": st.column_config.TextColumn(width="large"),
            "Registry score": st.column_config.NumberColumn(
                min_value=0,
                max_value=100,
                format="%d / 100",
                width="small",
            ),
            "Deal status": st.column_config.SelectboxColumn(
                options=list(DEAL_STATUSES),
                required=True,
                width="small",
            ),
            "Notes": st.column_config.TextColumn(width="large"),
            "Remove": st.column_config.CheckboxColumn(width="small"),
        },
    )

    if st.button("Save shortlist changes", type="primary", width="stretch"):
        original_by_org = {
            str(row["org_number"]): row for _, row in entries.iterrows()
        }
        updated_count = 0
        removed_count = 0
        for row in edited.to_dict(orient="records"):
            org_number = str(row["Organisation number"])
            if bool(row["Remove"]):
                removed_count += int(remove_from_shortlist(org_number))
                continue

            original = original_by_org[org_number]
            notes = str(row["Notes"] or "")
            deal_status = str(row["Deal status"])
            if (
                notes != str(original["notes"] or "")
                or deal_status != str(original["deal_status"])
            ):
                updated_count += int(
                    update_shortlist_entry(
                        org_number,
                        notes=notes,
                        deal_status=deal_status,
                    )
                )

        st.session_state.pop("shortlist_editor", None)
        st.session_state["_shortlist_message"] = (
            f"Saved {updated_count} update(s) and removed {removed_count} entry/entries."
        )
        st.rerun()

    available_entries = entries.loc[entries["company_available"] == 1]
    if not available_entries.empty:
        st.subheader("Open a company profile")
        company_labels = {
            str(row["org_number"]): f"{row['name']} ({row['org_number']})"
            for _, row in available_entries.iterrows()
        }
        selected_org_number = st.selectbox(
            "Company",
            options=list(company_labels),
            format_func=lambda value: company_labels[value],
            key="shortlist_profile_company",
        )
        selected_score = score_by_org[selected_org_number]
        st.caption(
            f"Registry score {selected_score.total_score}/100 — registry-based "
            "screening heuristic, not investment advice."
        )
        if st.button("Open selected company profile"):
            st.query_params.clear()
            st.query_params["company"] = selected_org_number
            st.rerun()

    st.divider()
    st.caption(
        "Registry scores are deterministic screening heuristics based only on "
        "current Brreg fields. They are not investment advice."
    )


def reset_filters() -> None:
    for key in FILTER_WIDGET_KEYS:
        st.session_state.pop(key, None)
    st.session_state.pop("_search_signature", None)
    st.session_state.pop("_export_signature", None)


def render_search(last_imported_at: str | None) -> None:
    st.title("Norwegian PE Deal Screener")
    st.caption("Search and screen public Norwegian company registry data.")

    if last_imported_at:
        st.info(f"Data last imported: {last_imported_at}")
    else:
        st.warning(
            "No Brreg data has been imported yet. Run "
            "`python -m src.ingest_brreg --download` in a terminal."
        )

    options = cached_filter_options(last_imported_at)
    legal_form_labels = {
        code: f"{code} — {description}" if description else code
        for code, description in options["legal_forms"]
    }
    municipality_labels = {
        number: f"{name or 'Unknown'} ({number})"
        for number, name in options["municipalities"]
    }
    county_labels = {
        number: f"{name} ({number})" for number, name in options["counties"]
    }
    nace_labels = {
        code: f"{code} — {description}" if description else code
        for code, description in options["nace_codes"]
    }

    st.text_input(
        "Search companies",
        placeholder="Company name starts with… or organisation number",
        key="search_term",
        help="Name searches use fast prefix matching. Organisation numbers may be partial.",
    )

    with st.sidebar:
        st.header("Filters")
        st.multiselect(
            "Legal form",
            options=list(legal_form_labels),
            format_func=lambda value: legal_form_labels[value],
            key="legal_forms",
        )
        st.multiselect(
            "County",
            options=list(county_labels),
            format_func=lambda value: county_labels[value],
            key="county_numbers",
            help="County is derived from the current municipality-number prefix.",
        )
        st.multiselect(
            "Municipality",
            options=list(municipality_labels),
            format_func=lambda value: municipality_labels[value],
            key="municipality_numbers",
        )
        st.multiselect(
            "NACE industry",
            options=list(nace_labels),
            format_func=lambda value: nace_labels[value],
            key="nace_codes",
        )

        minimum_year, maximum_year = options["year_bounds"]
        if minimum_year is not None and maximum_year is not None and minimum_year < maximum_year:
            st.slider(
                "Registration year",
                min_value=int(minimum_year),
                max_value=int(maximum_year),
                value=(int(minimum_year), int(maximum_year)),
                key="registration_years",
            )
        else:
            st.session_state["registration_years"] = (None, None)

        st.selectbox(
            "VAT registration",
            options=list(STATUS_LABELS),
            format_func=lambda value: STATUS_LABELS[value],
            key="vat_status",
        )
        st.selectbox(
            "Employee signal",
            options=list(STATUS_LABELS),
            format_func=lambda value: STATUS_LABELS[value],
            key="employer_status",
            help=(
                "Uses Brreg's 'has registered employee count' field. The current "
                "CSV does not expose a separate employer-register flag."
            ),
        )
        st.checkbox(
            "Exclude distressed companies",
            value=True,
            key="exclude_distressed",
            help="Excludes bankruptcy, liquidation, and forced liquidation/dissolution flags.",
        )
        if st.button("Reset filters", width="stretch"):
            reset_filters()
            st.rerun()

    selected_years = st.session_state.get("registration_years", (None, None))
    year_from = selected_years[0]
    year_to = selected_years[1]
    if tuple(options["year_bounds"]) == tuple(selected_years):
        year_from = None
        year_to = None

    filters = CompanyFilters(
        search_term=st.session_state.get("search_term", ""),
        legal_forms=tuple(st.session_state.get("legal_forms", ())),
        municipality_numbers=tuple(
            st.session_state.get("municipality_numbers", ())
        ),
        county_numbers=tuple(st.session_state.get("county_numbers", ())),
        nace_codes=tuple(st.session_state.get("nace_codes", ())),
        registration_year_from=year_from,
        registration_year_to=year_to,
        vat_status=st.session_state.get("vat_status", "any"),
        employer_status=st.session_state.get("employer_status", "any"),
        exclude_distressed=st.session_state.get("exclude_distressed", True),
    )

    control_columns = st.columns([2, 1])
    with control_columns[0]:
        sort_order = st.selectbox(
            "Sort by",
            options=list(SORT_LABELS),
            format_func=lambda value: SORT_LABELS[value],
            key="sort_order",
        )
    with control_columns[1]:
        page_size = st.selectbox(
            "Rows per page",
            options=PAGE_SIZE_OPTIONS,
            index=1,
            key="page_size",
        )

    signature = repr((asdict(filters), sort_order, page_size, last_imported_at))
    if st.session_state.get("_search_signature") != signature:
        st.session_state["page_number"] = 1
        st.session_state["_search_signature"] = signature
        st.session_state.pop("_export_signature", None)

    with st.spinner("Counting matching companies…"):
        total_count = cached_result_count(filters, last_imported_at)
    total_pages = max(1, math.ceil(total_count / page_size))
    st.session_state["page_number"] = min(
        max(1, int(st.session_state.get("page_number", 1))), total_pages
    )

    metric_columns = st.columns([2, 3])
    metric_columns[0].metric("Matching companies", f"{total_count:,}")
    metric_columns[1].caption(
        "Results stay in SQLite; only the current page is loaded into the app."
    )

    pagination_columns = st.columns([1, 1, 2, 1, 1])
    previous_clicked = pagination_columns[0].button(
        "← Previous",
        disabled=st.session_state["page_number"] <= 1,
        width="stretch",
    )
    next_clicked = pagination_columns[4].button(
        "Next →",
        disabled=st.session_state["page_number"] >= total_pages,
        width="stretch",
    )
    with pagination_columns[2]:
        page_number = st.number_input(
            "Page",
            min_value=1,
            max_value=total_pages,
            step=1,
            key="page_number",
        )
    pagination_columns[3].caption(f"of {total_pages:,}")

    if previous_clicked:
        st.session_state["page_number"] = max(1, int(page_number) - 1)
        st.rerun()
    if next_clicked:
        st.session_state["page_number"] = min(total_pages, int(page_number) + 1)
        st.rerun()

    offset = (int(page_number) - 1) * page_size
    companies = cached_result_page(
        filters,
        sort_order,
        page_size,
        offset,
        last_imported_at,
    )

    if companies.empty:
        st.info("No companies matched your search and filters.")
    else:
        st.subheader("Companies")
        st.caption(
            "Select any row to open its company profile. Registry scores are "
            "deterministic Brreg-only screening heuristics, not investment advice."
        )
        shortlisted_org_numbers = get_shortlisted_org_numbers(
            companies["org_number"].astype(str)
        )
        display_frame = format_results_frame(companies, shortlisted_org_numbers)
        selection = st.dataframe(
            display_frame,
            hide_index=True,
            width="stretch",
            height=min(750, 40 + 35 * len(display_frame)),
            on_select="rerun",
            selection_mode="single-row",
            key=f"company_results_{hash(signature)}_{page_number}",
            column_config={
                "Organisation number": st.column_config.TextColumn(width="small"),
                "Company name": st.column_config.TextColumn(width="large"),
                "Registry score": st.column_config.NumberColumn(
                    min_value=0,
                    max_value=100,
                    format="%d / 100",
                    width="small",
                ),
                "Shortlisted": st.column_config.TextColumn(width="small"),
                "Industry": st.column_config.TextColumn(width="large"),
                "Status": st.column_config.TextColumn(width="medium"),
            },
        )
        if selection.selection.rows:
            selected_index = selection.selection.rows[0]
            st.query_params["company"] = companies.iloc[selected_index]["org_number"]
            st.rerun()

        export_columns = st.columns(2)
        current_page_csv = (
            "\ufeff" + format_export_frame(companies).to_csv(index=False)
        ).encode("utf-8")
        export_columns[0].download_button(
            "Download current page CSV",
            data=current_page_csv,
            file_name=f"norwegian_pe_screener_page_{page_number}.csv",
            mime="text/csv",
            width="stretch",
        )

        if total_count <= EXPORT_ROW_LIMIT:
            if export_columns[1].button(
                f"Prepare filtered CSV ({total_count:,} rows)",
                width="stretch",
            ):
                st.session_state["_export_signature"] = signature

            if st.session_state.get("_export_signature") == signature:
                with st.spinner("Preparing filtered CSV…"):
                    filtered_csv = cached_filtered_csv(
                        filters,
                        sort_order,
                        total_count,
                        last_imported_at,
                    )
                export_columns[1].download_button(
                    "Download filtered CSV",
                    data=filtered_csv,
                    file_name="norwegian_pe_screener_filtered.csv",
                    mime="text/csv",
                    type="primary",
                    width="stretch",
                )
        else:
            export_columns[1].button(
                "Narrow filters for full CSV export",
                disabled=True,
                help=f"Filtered exports are capped at {EXPORT_ROW_LIMIT:,} rows.",
                width="stretch",
            )

    st.divider()
    st.caption(
        "This is a screening tool, not investment advice. "
        "Data comes from Brønnøysundregistrene's open data service."
    )


def render_navigation(current_view: str) -> None:
    """Render query-parameter-backed navigation shared by every app view."""

    with st.sidebar:
        st.header("Views")
        shortlist_size = count_shortlist()
        if st.button(
            "Company screener",
            type="primary" if current_view == "screener" else "secondary",
            width="stretch",
            key="navigate_screener",
        ):
            st.query_params.clear()
            st.rerun()
        if st.button(
            f"Shortlist ({shortlist_size:,})",
            type="primary" if current_view == "shortlist" else "secondary",
            width="stretch",
            key="navigate_shortlist",
        ):
            st.query_params.clear()
            st.query_params["view"] = "shortlist"
            st.rerun()
        st.divider()


def main() -> None:
    st.set_page_config(
        page_title="Norwegian PE Deal Screener",
        page_icon="🇳🇴",
        layout="wide",
    )
    initialize_database()
    purge_news_cache()
    last_imported_at = get_last_imported_at()
    selected_company = st.query_params.get("company")
    requested_view = str(st.query_params.get("view") or "screener")
    current_view = (
        "shortlist"
        if requested_view == "shortlist" and not selected_company
        else "screener"
    )
    render_navigation(current_view)

    if current_view == "shortlist":
        render_shortlist()
    elif selected_company:
        render_profile(str(selected_company))
    else:
        render_search(last_imported_at)


if __name__ == "__main__":
    main()
