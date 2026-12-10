"""Offline UI tests: rerenders are reads, only explicit searches use the adapter."""

from datetime import datetime, timezone
from dataclasses import replace
from unittest.mock import Mock

from streamlit.testing.v1 import AppTest

from src.news_models import Article, NewsError, ProviderCapabilities, SearchResponse
from src import news_views


def news_page():
    from src.news_views import render_company_news
    render_company_news({"org_number": "123456789", "name": "Nordvik Mekaniske AS",
                         "municipality": "Bergen", "website": "nordvik.no"})


def setup_page(monkeypatch, tmp_path, provider_id="gnews"):
    client = Mock()
    client.provider_id = provider_id
    client.capabilities = ProviderCapabilities(10, (30, 7), "Offline provider fixture")
    client.preview_query.return_value = '"Nordvik Mekaniske AS"'
    client.search.return_value = SearchResponse((Article(
        "one", "Nordvik Mekaniske AS expands", "New plant in Bergen", "https://paper.no/one",
        "Paper", datetime.now(timezone.utc).isoformat(), "no",
    ),), 1)
    path = tmp_path / "cache.sqlite3"
    monkeypatch.setattr(news_views, "NEWS_CACHE_PATH", path)
    monkeypatch.setattr(news_views, "configured_provider", lambda: client)
    return AppTest.from_function(news_page, default_timeout=10), client, path


def click(page, label):
    return next(button for button in page.button if button.label == label).click().run()


def test_rerenders_search_reviews_and_failed_refresh(monkeypatch, tmp_path):
    page, client, path = setup_page(monkeypatch, tmp_path)
    page.run()
    page.run()
    assert not page.exception
    client.search.assert_not_called()
    assert not path.exists()
    click(page, "Search news")
    assert not page.exception
    client.search.assert_called_once()
    page.run()
    click(page, "Confirm company association")
    assert not page.exception
    assert any("Company association: confirmed" in item.value for item in page.caption)
    client.search.assert_called_once()
    client.search.side_effect = NewsError("rate_limit", "Quota exceeded; stopped.")
    click(page, "Refresh news (one new request)")
    assert not page.exception
    assert any("Quota exceeded" in item.value for item in page.error)
    assert any("Nordvik Mekaniske AS expands" == item.value for item in page.text)
    click(page, "Purge this provider's news cache")
    assert not page.exception
    assert not any("Nordvik Mekaniske AS expands" == item.value for item in page.text)
    assert client.search.call_count == 2


def test_transient_provider_has_no_saved_results_or_review_controls(monkeypatch, tmp_path):
    page, client, path = setup_page(monkeypatch, tmp_path, "brave")
    page.run()
    click(page, "Search news")
    assert not page.exception
    assert any("Nordvik Mekaniske AS expands" == item.value for item in page.text)
    assert not any("Confirm company" in button.label for button in page.button)
    assert not path.exists()
    page.run()
    assert not any("Nordvik Mekaniske AS expands" == item.value for item in page.text)
    client.search.assert_called_once()
    assert not path.exists()


def test_ambiguous_results_remain_candidates_and_no_result_claims(monkeypatch, tmp_path):
    page, client, path = setup_page(monkeypatch, tmp_path)
    article = client.search.return_value.articles[0]
    client.search.return_value = SearchResponse((replace(article, description="Unclear identity"),), 1)
    page.run()
    assert page.button(key="news_refresh_123456789").disabled
    click(page, "Search news")
    assert not page.exception
    assert any("none are currently supported" in item.value for item in page.info)
    assert any("Needs checking" in item.label for item in page.expander)
    assert not page.button(key="news_refresh_123456789").disabled
    client.search.assert_called_once()
    client.search.return_value = SearchResponse((), 0)
    click(page, "Refresh news (one new request)")
    assert any("does not establish" in item.value for item in page.info)
    assert client.search.call_count == 2


def test_disabled_page_never_calls_a_provider(monkeypatch, tmp_path):
    monkeypatch.setattr(news_views, "NEWS_CACHE_PATH", tmp_path / "news.sqlite3")
    monkeypatch.setattr(news_views, "configured_provider", lambda: None)
    page = AppTest.from_function(news_page).run()
    assert not page.exception
    assert any("disabled" in item.value for item in page.info)
    assert not list(tmp_path.iterdir())
