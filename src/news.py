"""Explicit news orchestration; never imported by either scoring engine."""

from datetime import datetime, timezone
import os

from src.gnews import GNewsProvider
from src.news_matching import match_company
from src.news_models import NewsProvider, NewsResult, SearchRequest
from src.news_store import NewsStore, utc


def configured_provider() -> NewsProvider | None:
    name = os.getenv("NEWS_PROVIDER", "disabled").strip().lower()
    if name == "disabled":
        return None
    if name == "gnews":
        return GNewsProvider(os.getenv("GNEWS_API_KEY", ""), plan=os.getenv("GNEWS_PLAN", "free"))
    raise ValueError("Unsupported NEWS_PROVIDER. Use disabled or gnews; Brave is reserved for a future transient pilot.")


def search_news(provider: NewsProvider, store: NewsStore, request: SearchRequest, *,
                now: datetime | None = None, refresh: bool = False) -> NewsResult:
    """Call only after a user search action. A fresh cache hit spends no request."""
    now = utc(now or datetime.now(timezone.utc))
    store.purge(now=now)
    rights = store.rights(provider.provider_id)
    if rights.disk_cache:
        cached = store.latest(provider.provider_id, request, now=now)
        if cached is not None and not cached.stale and not refresh:
            return cached
    response = provider.search(request, now=now)
    matches = tuple(match_company(request.company, article) for article in response.articles)
    result = NewsResult(provider.provider_id, request, response, matches, now, rights.version)
    if rights.disk_cache:
        return store.save(result, now=now)
    # Local return value only: caller must not put transient results in session
    # state, Streamlit caches, files, exports, logs, or memo evidence.
    return result
