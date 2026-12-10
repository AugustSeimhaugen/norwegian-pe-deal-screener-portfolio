"""Explicit-search UI. Never cache provider results in Streamlit/session state."""

from datetime import datetime, timezone
import sqlite3
from urllib.parse import urlsplit

import streamlit as st

from src.news import configured_provider, search_news
from src.news_models import CompanyIdentity, NewsError, SearchRequest
from src.news_policy import MATCH_POLICY_VERSION
from src.news_store import NEWS_CACHE_PATH, NewsStore


LABELS = {"identifier": "Identifier match", "likely": "Likely match",
          "possible": "Possible match — needs checking", "unsupported": "No supported match"}


def purge_news_cache() -> None:
    """Local maintenance only, including when searches are disabled."""
    try:
        NewsStore(NEWS_CACHE_PATH).purge(now=datetime.now(timezone.utc))
    except (OSError, sqlite3.Error):
        st.warning("News cache cleanup failed. Do not use or back up this cache until it can be purged.")


def _company(company, *, alias="", approved=False, shared=True):
    def text(key):
        value = company.get(key)
        return value.strip() if isinstance(value, str) else ""
    return CompanyIdentity(text("org_number"), text("name"), text("municipality"), text("website"),
                           alias if approved else "", "User confirmed in company profile" if approved else "", shared)


def _controls(company, provider):
    org = str(company.get("org_number", ""))
    capabilities = provider.capabilities
    language = st.selectbox("News language", ["no", "en", ""],
                            format_func=lambda value: {"no": "Norwegian", "en": "English", "": "Any language"}[value],
                            key=f"news_language_{org}")
    days = st.selectbox("News lookback (days)", capabilities.windows, key=f"news_days_{org}")
    alias = st.text_input("Optional trading name / alias", key=f"news_alias_{org}", max_chars=198).strip()
    approved = False
    shared = True
    if alias:
        approved = st.checkbox("I confirm this alias belongs to this legal entity", key=f"news_alias_confirm_{org}_{alias}")
        shared = st.checkbox("This alias may be shared with a group or another company", value=True,
                             key=f"news_alias_shared_{org}_{alias}")
    identity = _company(company, alias=alias, approved=approved, shared=shared)
    names = [identity.name] + ([alias] if approved and alias != identity.name else [])
    selected = st.selectbox("Name to search (no automatic broadening)", names, key=f"news_name_{org}")
    request = SearchRequest(identity, selected, language, days, capabilities.max_results)
    st.text(f"Exact query: {provider.preview_query(request)}")
    st.caption(f"Up to {request.limit} results, newest first, no country restriction. "
               "One API request per fresh search; no automatic pagination or retries.")
    return request


def _render_article(result, position, store, reviews):
    article = result.response.articles[position]
    match = result.matches[position]
    st.text(article.title)  # Provider text must not be interpreted as Markdown/HTML.
    st.caption(f"Publisher: {article.publisher} · {urlsplit(article.url).hostname}")
    date_label = "Provider-reported publication date" if article.date_kind == "reported_publication" else "Provider page date (may be modified date)"
    st.caption(f"{date_label}: {article.published_at or 'Unknown'}")
    if article.description:
        st.text(article.description)
        st.caption("Provider excerpt—not the full article. Claims have not been verified.")
    st.text(f"{LABELS[match.category]}: {match.reason}")
    st.caption(f"Matching policy: {MATCH_POLICY_VERSION}; rule: {match.rule}")
    st.link_button("Open publisher article", article.url)
    if result.run_id:
        decision = reviews.get(position, "Not reviewed")
        st.caption(f"Company association: {decision}. Confirmation does not verify the article's claims.")
        for label, value in (("Confirm company association", "confirmed"), ("Reject company association", "rejected")):
            if st.button(label, key=f"news_review_{result.run_id}_{position}_{value}"):
                store.review(result.run_id, position, value, now=datetime.now(timezone.utc))
                st.rerun()
    else:
        st.caption("Transient discovery only: association decisions and evidence cannot be saved.")


def _render_results(result, store):
    st.caption(f"Discovery provider: {result.provider}. Retrieved: {result.retrieved_at.isoformat()} · "
               f"{'Cached' if result.cached else 'Just searched'}{' — stale; refresh explicitly' if result.stale else ''}")
    if result.response.incomplete:
        st.warning(f"Showing {len(result.response.articles)} of {result.response.total} reported results. Coverage is incomplete.")
    if not result.response.articles:
        st.info("No articles were returned for this query and period. This does not establish that no relevant news exists.")
        return
    reviews = store.reviews(result.run_id, now=datetime.now(timezone.utc))
    main = [i for i, match in enumerate(result.matches)
            if (match.category in ("identifier", "likely") or reviews.get(i) == "confirmed")
            and reviews.get(i) != "rejected"]
    other = [i for i in range(len(result.matches)) if i not in main]
    if not main:
        st.info("Articles were returned, but none are currently supported as likely company matches. Check the candidates below.")
    for index in main:
        with st.container(border=True):
            _render_article(result, index, store, reviews)
    if other:
        with st.expander(f"Needs checking / unsupported / rejected ({len(other)})"):
            for index in other:
                with st.container(border=True):
                    _render_article(result, index, store, reviews)


def render_company_news(company) -> None:
    st.subheader("Company news — informational only")
    st.caption("News never changes registry or financial scores. No sentiment analysis, "
               "automatic conclusions, article scraping or memo export.")
    store = NewsStore(NEWS_CACHE_PATH)
    try:
        store.purge(now=datetime.now(timezone.utc))
        provider = configured_provider()
        if provider is None:
            st.info("News search is disabled. Configure NEWS_PROVIDER=gnews and GNEWS_API_KEY for explicit testing. No subscription is activated by this app.")
            return
        rights = store.rights(provider.provider_id)
        st.warning(provider.capabilities.notice)
        st.caption("Temporary cache only; durable memo evidence and external AI reuse are disabled. "
                   "Do not back up or sync data/news_cache.")
        if st.button("Purge this provider's news cache", key="news_purge"):
            store.purge(now=datetime.now(timezone.utc), provider=provider.provider_id)
            st.success("Provider cache and its review decisions purged. Company data was not changed.")
        request = _controls(company, provider)
        now = datetime.now(timezone.utc)
        result = store.latest(provider.provider_id, request, now=now) if rights.disk_cache else None
        refresh_available = result is not None
        search = st.button("Search news", key=f"news_search_{request.company.org_number}")
        refresh = st.button("Refresh news (one new request)", key=f"news_refresh_{request.company.org_number}",
                            disabled=not refresh_available)
        failed = False
        if search or refresh:
            try:
                with st.spinner("Searching article metadata…"):
                    result = search_news(provider, store, request, now=now, refresh=refresh)
                if search and result.run_id and not refresh_available:
                    # Draw Refresh again with the newly persisted search available.
                    st.rerun()
            except NewsError as error:
                failed = True
                st.error(str(error))
                if result:
                    st.info("Showing the previous successful results; the failed request did not replace them.")
        if result is None:
            st.info("Search failed; no previous successful results are available for these settings." if failed else
                    "Not searched for these settings, or the previous cache expired. Opening this page makes no API request.")
        else:
            _render_results(result, store)
    except (ValueError, PermissionError) as error:
        st.warning(str(error))
    except (OSError, sqlite3.Error):
        st.error("News cache is unavailable. No company or financial records were changed.")
