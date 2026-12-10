"""Initial provider adapter. No automatic requests, retries, scraping or subscriptions."""

from datetime import datetime, timedelta, timezone

import requests

from src.news_matching import normalize_url
from src.news_models import Article, NewsError, ProviderCapabilities, SearchRequest, SearchResponse
from src.news_policy import CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS


def query_for(request: SearchRequest) -> str:
    # Never interpret a registry name as user-supplied Boolean search operators.
    name = " ".join(request.search_name.split())
    if '"' in name or "\\" in name or len(name) > 198:
        raise ValueError("This name cannot safely fit an exact-phrase query; use a confirmed alias.")
    return f'"{name}"'


def _text(value: object, *, required: bool = False) -> str:
    if value is None and not required:
        return ""
    if not isinstance(value, str) or (required and not value.strip()):
        raise ValueError("Invalid text field")
    return value.strip()


def _date(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc).isoformat() if parsed.tzinfo else None
    except ValueError:
        return None


class GNewsProvider:
    provider_id = "gnews"

    def __init__(self, api_key: str, *, plan: str = "free", session=None) -> None:
        if not api_key.strip():
            raise ValueError("Set GNEWS_API_KEY to enable explicit searches.")
        if plan not in ("free", "essential"):
            raise ValueError("GNEWS_PLAN must be free or essential; this setting does not buy a plan.")
        self._api_key = api_key
        self.plan = plan
        self._session = session
        self.capabilities = ProviderCapabilities(
            10 if plan == "free" else 25, (30, 7) if plan == "free" else (30, 7, 90),
            "GNews free: development/testing only; 12-hour provider delay. Not for commercial production."
            if plan == "free" else "GNews Essential capabilities configured; this app does not purchase or verify a subscription.",
        )

    def preview_query(self, request: SearchRequest) -> str:
        return query_for(request)

    def search(self, request: SearchRequest, *, now: datetime) -> SearchResponse:
        if self.plan == "free" and (request.limit > 10 or request.days > 30):
            raise ValueError("The configured free plan allows up to 10 results and 30 days.")
        params = {"q": query_for(request), "max": request.limit,
                  "in": "title,description", "nullable": "description,content,image",
                  "sortby": "publishedAt", "truncate": "content",
                  "from": (now - timedelta(days=request.days)).isoformat(), "to": now.isoformat()}
        if request.language:
            params["lang"] = request.language
        session = self._session or requests.Session()
        try:
            response = session.get("https://gnews.io/api/v4/search", params=params,
                                   headers={"X-Api-Key": self._api_key, "Accept": "application/json"},
                                   timeout=(CONNECT_TIMEOUT_SECONDS, READ_TIMEOUT_SECONDS),
                                   allow_redirects=False)
            try:
                if response.status_code != 200:
                    codes = {401: "authentication", 403: "quota_or_access", 429: "rate_limit"}
                    code = codes.get(response.status_code, "provider_error")
                    raise NewsError(code, f"News request stopped ({code}). Check provider access/quota; no retry was made.")
                payload = response.json()
            finally:
                response.close()
        except requests.exceptions.JSONDecodeError:
            raise NewsError("invalid_response", "Provider response was not valid JSON.") from None
        except requests.RequestException:
            raise NewsError("network", "News request failed or timed out. No retry was made.") from None
        except ValueError:
            raise NewsError("invalid_response", "Provider response was not valid JSON.") from None
        finally:
            if self._session is None:
                session.close()
        return self._normalize(payload, request.limit)

    @staticmethod
    def _normalize(payload: object, limit: int) -> SearchResponse:
        try:
            if not isinstance(payload, dict) or not isinstance(payload.get("articles"), list):
                raise ValueError("Invalid response shape")
            total = payload["totalArticles"]
            if type(total) is not int or total < 0 or total < len(payload["articles"]):
                raise ValueError("Invalid total")
            articles = []
            seen = set()
            for item in payload["articles"][:limit]:
                if not isinstance(item, dict) or not isinstance(item.get("source"), dict):
                    raise ValueError("Invalid article")
                url = _text(item.get("url"), required=True)
                identity = normalize_url(url)
                article = Article(
                    _text(item.get("id")), _text(item.get("title"), required=True),
                    _text(item.get("description")), url,
                    _text(item["source"].get("name")) or "Unknown publisher",
                    _date(item.get("publishedAt")), _text(item.get("lang")),
                )
                if identity not in seen:
                    articles.append(article)
                    seen.add(identity)
            return SearchResponse(tuple(articles), total, total > len(articles))
        except (ValueError, KeyError, TypeError):
            raise NewsError("invalid_response", "Provider returned malformed article metadata; previous results were preserved.") from None
