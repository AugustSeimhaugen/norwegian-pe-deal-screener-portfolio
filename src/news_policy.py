"""Versioned news policy. These settings are not a purchase or legal grant."""

from dataclasses import dataclass
from types import MappingProxyType


MATCH_POLICY_VERSION = "company_news_match_v1"
QUERY_POLICY_VERSION = "company_news_query_v1"
SUCCESS_FRESH_HOURS = 24
EMPTY_FRESH_HOURS = 6
DEFAULT_WINDOW_DAYS = 30
CONNECT_TIMEOUT_SECONDS = 5
READ_TIMEOUT_SECONDS = 20
LEGAL_SUFFIXES = ("as", "asa", "ans", "da", "enk", "nuf", "sa")


@dataclass(frozen=True)
class ProviderRights:
    version: str
    disk_cache: bool = False
    retention_hours: int = 0
    memo_export: bool = False
    external_ai: bool = False
    terms_url: str = ""


# Reasonable operational cache only, not an archive or licence to republish.
GNEWS_RIGHTS = ProviderRights(
    "gnews_operational_v1", disk_cache=True, retention_hours=7 * 24,
    terms_url="https://gnews.io/legal/terms-of-service",
)
# Reserved for a future separately piloted adapter. No disk, session cache,
# export, saved URLs, match decisions, or derived evidence for this provider.
BRAVE_TRANSIENT_RIGHTS = ProviderRights(
    "brave_transient_v1",
    terms_url="https://api-dashboard.search.brave.com/documentation/resources/terms-of-service",
)
PROVIDER_RIGHTS = MappingProxyType({"gnews": GNEWS_RIGHTS, "brave": BRAVE_TRANSIENT_RIGHTS})


def require_memo_rights(rights: ProviderRights, *, external_ai: bool = False) -> None:
    """Mandatory future export gate, separate from company-match confirmation."""
    if not rights.memo_export or (external_ai and not rights.external_ai):
        raise PermissionError("Provider rights do not permit this memo/evidence use.")
