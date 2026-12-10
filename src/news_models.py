"""Provider-neutral, metadata-only contracts. No scoring or Streamlit dependencies."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from src.news_policy import DEFAULT_WINDOW_DAYS


class NewsError(RuntimeError):
    """Safe public error; never include request URLs, keys, or response bodies."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class CompanyIdentity:
    org_number: str
    name: str
    municipality: str = ""
    website: str = ""
    alias: str = ""
    alias_provenance: str = ""
    ambiguous_alias: bool = False


@dataclass(frozen=True)
class Article:
    article_id: str
    title: str
    description: str
    url: str
    publisher: str
    published_at: str | None = None
    language: str = ""
    date_kind: str = "reported_publication"


@dataclass(frozen=True)
class SearchRequest:
    company: CompanyIdentity
    search_name: str
    language: str = "no"
    days: int = DEFAULT_WINDOW_DAYS
    limit: int = 10

    def __post_init__(self) -> None:
        if not self.company.org_number.isascii() or not self.company.org_number.isdigit() or len(self.company.org_number) != 9:
            raise ValueError("Select a company with a nine-digit organisation number.")
        if not self.company.name.strip() or not self.search_name.strip():
            raise ValueError("A company name is required.")
        if self.search_name != self.company.name and not (
            self.search_name == self.company.alias and self.company.alias_provenance.strip()
        ):
            raise ValueError("An alternative name requires explicit alias confirmation.")
        if self.days not in (7, 30, 90) or self.language not in ("no", "en", ""):
            raise ValueError("Unsupported search window or language.")
        if not 1 <= self.limit <= 25:
            raise ValueError("Request between 1 and 25 results.")


@dataclass(frozen=True)
class SearchResponse:
    articles: tuple[Article, ...]
    total: int
    incomplete: bool = False


@dataclass(frozen=True)
class Match:
    category: str
    rule: str
    reason: str


@dataclass(frozen=True)
class NewsResult:
    provider: str
    request: SearchRequest
    response: SearchResponse
    matches: tuple[Match, ...]
    retrieved_at: datetime
    rights_version: str
    run_id: str | None = None
    cached: bool = False
    stale: bool = False


@dataclass(frozen=True)
class ProviderCapabilities:
    max_results: int
    windows: tuple[int, ...]
    notice: str


class NewsProvider(Protocol):
    """Replaceable adapter; rights come from trusted policy, not API responses."""

    provider_id: str
    capabilities: ProviderCapabilities

    def preview_query(self, request: SearchRequest) -> str: ...

    def search(self, request: SearchRequest, *, now: datetime) -> SearchResponse: ...
