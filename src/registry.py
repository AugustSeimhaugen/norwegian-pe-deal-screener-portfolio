"""On-demand refresh orchestration for locally stored company registry details."""

from __future__ import annotations

from pathlib import Path

from src.brreg_registry_api import BrregRegistryApiClient, RegistryApiError
from src.config import DATABASE_PATH
from src.database import COUNTY_NAMES, update_company_from_registry


class LocalCompanyNotFoundError(RegistryApiError):
    """Raised when a fetched company is not present in the local inventory."""


def refresh_company_registry(
    org_number: str,
    *,
    client: BrregRegistryApiClient | None = None,
    db_path: str | Path = DATABASE_PATH,
) -> dict[str, object]:
    """Fetch and merge one explicitly requested official company record."""

    api_client = client or BrregRegistryApiClient()
    updates = api_client.fetch_company(org_number)

    if "municipality_number" in updates:
        municipality_number = str(updates.get("municipality_number") or "")
        county_number = municipality_number[:2] or None
        updates["county_number"] = county_number
        updates["county"] = COUNTY_NAMES.get(county_number or "")

    if not update_company_from_registry(org_number, updates, db_path):
        raise LocalCompanyNotFoundError(
            f"Company {org_number} is not present in the local registry database."
        )
    return updates
