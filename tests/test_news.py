"""Offline contracts for informational news, matching, and provider rights."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock

import pytest
import requests

from src.gnews import GNewsProvider
from src.news import search_news
from src.news_matching import match_company, normalize_url
from src.news_models import Article, CompanyIdentity, NewsError, SearchRequest, SearchResponse
from src.news_policy import GNEWS_RIGHTS, BRAVE_TRANSIENT_RIGHTS, require_memo_rights
from src.news_store import NewsStore


NOW = datetime(2026, 9, 16, 12, tzinfo=timezone.utc)
COMPANY = CompanyIdentity("123456789", "Nordvik Mekaniske AS", "Bergen", "nordvik.no")
ARTICLE = Article("one", "Nordvik Mekaniske AS wins contract", "Expansion in Bergen",
                  "https://paper.no/story?utm_source=news", "Paper", "2026-09-15T12:00:00+00:00", "no")


def request(company=COMPANY):
    return SearchRequest(company, company.name, "no", 30, 10)


def provider(provider_id="gnews", articles=(ARTICLE,)):
    result = Mock()
    result.provider_id = provider_id
    result.search.return_value = SearchResponse(articles, len(articles))
    return result


@pytest.mark.parametrize("title,description,category", [
    ("Nordvik Mekaniske AS wins contract", "Bergen expansion", "likely"),
    ("Nordvik_Mekaniske_AS wins contract", "Bergen expansion", "likely"),
    ("Nordvik Mekaniske AS wins contract", "No locality", "possible"),
    ("Nordvik Mekaniske wins contract", "Bergen", "possible"),
    ("Other firm", "Bergen", "unsupported"),
    ("Nordvik Mekaniske AS", "org.nr. 123 456 789", "identifier"),
    ("Other firm", "phone 123456789", "unsupported"),
    ("Nordvik Mekaniske AS", "https://nordvik.no.evil.com", "possible"),
    ("Nordvik Mekaniske AS", "See https://nordvik.no/about", "likely"),
    ("Nordvik Mekaniske AS", "org.nr. 987654321, Bergen", "possible"),
])
def test_matching_rules(title, description, category):
    article = replace(ARTICLE, title=title, description=description)
    assert match_company(COMPANY, article).category == category


def test_unicode_alias_and_ambiguity():
    company = CompanyIdentity("123456789", "Ørn Verksted AS", "Ålesund", "orn.no",
                              alias="Ørn", alias_provenance="User confirmed", ambiguous_alias=True)
    article = replace(ARTICLE, title="ØRN expands", description="Ålesund")
    assert match_company(company, article).category == "possible"
    assert match_company(replace(company, ambiguous_alias=False), article).category == "likely"
    assert match_company(company, replace(article, title="Ørnen expands")).category == "unsupported"


def test_query_context_is_not_matching_evidence():
    assert match_company(COMPANY, replace(ARTICLE, description="")).category == "possible"


def test_url_normalization_keeps_meaningful_parameters():
    assert normalize_url("https://Paper.no/story?id=1&utm_source=x#top") == "https://paper.no/story?id=1"
    with pytest.raises(ValueError):
        normalize_url("javascript:alert(1)")


def test_gnews_normalizes_only_metadata_and_sends_one_bounded_request():
    session = Mock()
    session.get.return_value.status_code = 200
    session.get.return_value.json.return_value = {
        "totalArticles": 40, "articles": [{
            "id": "one", "title": ARTICLE.title, "description": ARTICLE.description,
            "url": ARTICLE.url, "publishedAt": ARTICLE.published_at, "lang": "no",
            "source": {"name": "Paper"}, "content": "NEVER STORE FULL TEXT", "image": "image.jpg",
        }],
    }
    client = GNewsProvider("secret", session=session)
    response = client.search(request(), now=NOW)
    assert response.articles == (ARTICLE,)
    assert response.total == 40
    assert "NEVER STORE" not in repr(response)
    session.get.assert_called_once()
    kwargs = session.get.call_args.kwargs
    assert kwargs["timeout"] == (5, 20)
    assert kwargs["allow_redirects"] is False
    assert "apikey" not in kwargs["params"]
    assert kwargs["headers"]["X-Api-Key"] == "secret"
    assert kwargs["params"]["q"] == '"Nordvik Mekaniske AS"'
    assert kwargs["params"]["in"] == "title,description"


@pytest.mark.parametrize("status,code", [(401, "authentication"), (403, "quota_or_access"),
                                         (429, "rate_limit"), (500, "provider_error")])
def test_http_failures_are_safe_and_not_retried(status, code):
    session = Mock()
    session.get.return_value.status_code = status
    session.get.return_value.headers = {"Retry-After": "60"}
    client = GNewsProvider("secret", session=session)
    with pytest.raises(NewsError) as error:
        client.search(request(), now=NOW)
    assert error.value.code == code
    assert "secret" not in str(error.value)
    session.get.assert_called_once()


def test_network_error_does_not_expose_key_in_exception():
    session = Mock()
    session.get.side_effect = requests.Timeout("https://gnews.io?apikey=secret")
    with pytest.raises(NewsError) as error:
        GNewsProvider("secret", session=session).search(request(), now=NOW)
    assert "secret" not in str(error.value)
    assert error.value.__suppress_context__


@pytest.mark.parametrize("payload", [None, {}, {"totalArticles": 1, "articles": [{}]}])
def test_malformed_response_is_not_successful_empty_search(payload):
    session = Mock()
    session.get.return_value.status_code = 200
    session.get.return_value.json.return_value = payload
    with pytest.raises(NewsError):
        GNewsProvider("secret", session=session).search(request(), now=NOW)


def test_cache_hit_explicit_refresh_and_failed_refresh_preserves_results(tmp_path):
    store = NewsStore(tmp_path / "news.sqlite3")
    client = provider()
    first = search_news(client, store, request(), now=NOW)
    second = search_news(client, store, request(), now=NOW + timedelta(hours=1))
    assert second.cached and second.run_id == first.run_id
    client.search.assert_called_once()
    client.search.side_effect = NewsError("network", "Request failed.")
    with pytest.raises(NewsError):
        search_news(client, store, request(), now=NOW, refresh=True)
    assert store.latest("gnews", request(), now=NOW).response.articles == (ARTICLE,)


def test_transient_results_never_touch_disk_or_allow_memo(tmp_path):
    path = tmp_path / "must-not-exist.sqlite3"
    store = NewsStore(path)
    result = search_news(provider("brave"), store, request(), now=NOW)
    assert result.run_id is None
    assert not path.exists()
    with pytest.raises(PermissionError):
        store.save(result, now=NOW)
    assert not path.exists()
    for rights in (GNEWS_RIGHTS, BRAVE_TRANSIENT_RIGHTS):
        with pytest.raises(PermissionError):
            require_memo_rights(rights)


def test_expiry_purges_snapshots_hits_and_reviews(tmp_path):
    store = NewsStore(tmp_path / "news.sqlite3")
    result = search_news(provider(), store, request(), now=NOW)
    store.review(result.run_id, 0, "confirmed", now=NOW)
    assert store.reviews(result.run_id, now=NOW)[0] == "confirmed"
    assert store.latest("gnews", request(), now=NOW + timedelta(days=7)) is None
    assert store.row_counts() == {"news_search_runs": 0, "news_result_snapshots": 0,
                                 "news_search_hits": 0, "news_match_reviews": 0}


def test_policy_revocation_removes_old_results(tmp_path):
    store = NewsStore(tmp_path / "news.sqlite3")
    search_news(provider(), store, request(), now=NOW)
    store.policies = {"gnews": replace(GNEWS_RIGHTS, disk_cache=False)}
    assert store.latest("gnews", request(), now=NOW) is None
    assert not any(store.row_counts().values())


def test_changed_excerpt_requires_new_confirmation(tmp_path):
    store = NewsStore(tmp_path / "news.sqlite3")
    first = search_news(provider(), store, request(), now=NOW)
    store.review(first.run_id, 0, "confirmed", now=NOW)
    second = search_news(provider(articles=(replace(ARTICLE, description="Updated report"),)),
                         store, request(), now=NOW, refresh=True)
    assert store.reviews(second.run_id, now=NOW) == {}


def test_unknown_provider_fails_closed(tmp_path):
    with pytest.raises(PermissionError):
        search_news(provider("unknown"), NewsStore(tmp_path / "news.sqlite3"), request(), now=NOW)


def test_empty_cache_expires_sooner_without_automatic_requests(tmp_path):
    store = NewsStore(tmp_path / "news.sqlite3")
    client = provider(articles=())
    search_news(client, store, request(), now=NOW)
    assert not store.latest("gnews", request(), now=NOW + timedelta(hours=5)).stale
    assert store.latest("gnews", request(), now=NOW + timedelta(hours=6)).stale
    client.search.assert_called_once()
    search_news(client, store, request(), now=NOW + timedelta(hours=6))
    assert client.search.call_count == 2


def test_cache_key_separates_company_filters_and_alias_approval(tmp_path):
    store = NewsStore(tmp_path / "news.sqlite3")
    search_news(provider(), store, request(), now=NOW)
    assert store.latest("gnews", replace(request(), language="en"), now=NOW) is None
    assert store.latest("gnews", replace(request(), days=7), now=NOW) is None
    assert store.latest("gnews", request(replace(COMPANY, municipality="Oslo")), now=NOW) is None
    assert store.latest("gnews", request(replace(COMPANY, org_number="987654321")), now=NOW) is None


def test_new_policy_version_and_shorter_retention_apply_to_existing_cache(tmp_path):
    store = NewsStore(tmp_path / "news.sqlite3")
    search_news(provider(), store, request(), now=NOW)
    store.policies = {"gnews": replace(GNEWS_RIGHTS, retention_hours=1)}
    assert store.latest("gnews", request(), now=NOW + timedelta(hours=1)) is None
    store.policies = {"gnews": GNEWS_RIGHTS}
    search_news(provider(), store, request(), now=NOW)
    store.policies = {"gnews": replace(GNEWS_RIGHTS, version="changed")}
    assert store.latest("gnews", request(), now=NOW) is None


def test_review_of_expired_or_nonexistent_results_is_denied(tmp_path):
    store = NewsStore(tmp_path / "news.sqlite3")
    result = search_news(provider(), store, request(), now=NOW)
    with pytest.raises(PermissionError):
        store.review(result.run_id, 0, "confirmed", now=NOW + timedelta(days=7))
    assert store.reviews(result.run_id, now=NOW + timedelta(days=7)) == {}


def test_free_plan_guards_and_query_escaping():
    from src.gnews import query_for
    session = Mock()
    client = GNewsProvider("secret", session=session)
    for invalid in (replace(request(), days=90), replace(request(), limit=25)):
        with pytest.raises(ValueError):
            client.search(invalid, now=NOW)
    with pytest.raises(ValueError):
        query_for(request(replace(COMPANY, name='Bad " OR company')))
    with pytest.raises(ValueError):
        replace(request(), search_name="Unapproved name")
    session.get.assert_not_called()


def test_unknown_dates_deduplication_and_no_source_html():
    payload = {"totalArticles": 2, "articles": [
        {"id": "one", "title": "Title", "description": None, "url": url,
         "source": {"name": "Paper"}, "publishedAt": "bad date"}
        for url in ("https://paper.no/item?utm_source=a", "https://paper.no/item?utm_source=b")
    ]}
    response = GNewsProvider._normalize(payload, 10)
    assert len(response.articles) == 1
    assert response.articles[0].published_at is None
    assert response.articles[0].description == ""
    assert response.incomplete


def test_no_news_dependency_in_scoring_modules():
    import ast
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for module in ("scoring.py", "financial_scoring.py", "financial_score_policy.py"):
        tree = ast.parse((root / "src" / module).read_text(encoding="utf-8"))
        imports = [node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
        assert not any(name and ("news" in name or "gnews" in name) for name in imports)


def test_configuration_does_not_activate_subscription(monkeypatch):
    from src.news import configured_provider
    monkeypatch.delenv("NEWS_PROVIDER", raising=False)
    assert configured_provider() is None
    monkeypatch.setenv("NEWS_PROVIDER", "brave")
    with pytest.raises(ValueError, match="future transient pilot"):
        configured_provider()
    monkeypatch.setenv("NEWS_PROVIDER", "gnews")
    monkeypatch.delenv("GNEWS_API_KEY", raising=False)
    with pytest.raises(ValueError):
        configured_provider()
    monkeypatch.setenv("GNEWS_API_KEY", "secret")
    monkeypatch.setenv("GNEWS_PLAN", "free")
    client = configured_provider()
    assert client.capabilities.max_results == 10
    assert "secret" not in repr(client)


def test_switching_to_transient_purges_preexisting_content(tmp_path):
    # Simulates an old explicit storage grant being revoked, not a live Brave grant.
    store = NewsStore(tmp_path / "news.sqlite3", policies={"brave": GNEWS_RIGHTS})
    search_news(provider("brave"), store, request(), now=NOW)
    assert store.row_counts()["news_result_snapshots"] == 1
    store.policies = {"brave": BRAVE_TRANSIENT_RIGHTS}
    result = search_news(provider("brave"), store, request(), now=NOW)
    assert result.run_id is None
    assert not any(store.row_counts().values())


def test_current_policy_rejects_stale_save_and_manual_review_cannot_override_memo(tmp_path):
    store = NewsStore(tmp_path / "news.sqlite3")
    result = search_news(provider(), store, request(), now=NOW)
    store.review(result.run_id, 0, "confirmed", now=NOW)
    with pytest.raises(PermissionError):
        require_memo_rights(store.rights("gnews"), external_ai=True)
    with pytest.raises(PermissionError):
        store.save(result, now=NOW + timedelta(days=7))
    with pytest.raises(PermissionError):
        store.save(replace(result, rights_version="old"), now=NOW)


def test_invalid_json_never_leaks_provider_payload():
    session = Mock()
    session.get.return_value.status_code = 200
    session.get.return_value.json.side_effect = requests.exceptions.JSONDecodeError("bad secret", "", 0)
    with pytest.raises(NewsError) as error:
        GNewsProvider("secret", session=session).search(request(), now=NOW)
    assert error.value.code == "invalid_response"
    assert "secret" not in str(error.value)
