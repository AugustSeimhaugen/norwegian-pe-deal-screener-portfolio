"""Client for on-demand company details from the official Enhetsregister API."""

from __future__ import annotations

from datetime import date
from typing import Mapping

import requests

from src.config import RegistryApiConfig
from src.database import utc_now_iso


class RegistryApiError(RuntimeError):
    """Base error for a failed or invalid Enhetsregister request."""


class RegistryCompanyNotFoundError(RegistryApiError):
    """Raised when Brreg has no entity for the requested organisation number."""


class RegistryApiRateLimitError(RegistryApiError):
    """Raised when Brreg asks the client to slow down."""

    def __init__(self, message: str, *, retry_after: str | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class RegistryApiResponseError(RegistryApiError):
    """Raised for an unexpected status or malformed response payload."""


def _optional_text(value: object, *, field: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, (dict, list, bool)):
        raise RegistryApiResponseError(
            f"Expected text or null for {field}, received {value!r}."
        )
    text = str(value).strip()
    return text or None


def _optional_boolean(value: object, *, field: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, bool):
        raise RegistryApiResponseError(
            f"Expected true, false, or null for {field}, received {value!r}."
        )
    return int(value)


def _optional_mapping(
    value: object,
    *,
    field: str,
) -> Mapping[str, object] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise RegistryApiResponseError(
            f"Expected an object or null for {field}, received {value!r}."
        )
    return value


def _format_address(value: Mapping[str, object] | None, *, field: str) -> str | None:
    if value is None:
        return None

    parts: list[str] = []
    address_lines = value.get("adresse")
    if address_lines is not None:
        if not isinstance(address_lines, list) or not all(
            isinstance(line, str) for line in address_lines
        ):
            raise RegistryApiResponseError(
                f"Expected a list of text lines for {field}.adresse."
            )
        parts.extend(line.strip() for line in address_lines if line.strip())

    postal_code = _optional_text(value.get("postnummer"), field=f"{field}.postnummer")
    postal_place = _optional_text(value.get("poststed"), field=f"{field}.poststed")
    locality = " ".join(item for item in (postal_code, postal_place) if item)
    if locality:
        parts.append(locality)

    country_code = _optional_text(value.get("landkode"), field=f"{field}.landkode")
    country = _optional_text(value.get("land"), field=f"{field}.land")
    if country and country_code not in (None, "NO"):
        parts.append(country)
    return ", ".join(parts) or None


def _location_mapping(payload: Mapping[str, object]) -> Mapping[str, object] | None:
    """Prefer business location, then postal location, when either is supplied."""

    for key in ("forretningsadresse", "postadresse"):
        if key not in payload:
            continue
        address = _optional_mapping(payload.get(key), field=key)
        if address is not None and any(
            name in address for name in ("kommune", "kommunenummer")
        ):
            return address
    return None


def normalize_registry_company(
    payload: Mapping[str, object],
    *,
    requested_org_number: str,
    retrieved_at: str,
) -> dict[str, object]:
    """Map one official response to only the company fields it actually supplies.

    Omitting absent keys is deliberate: a partial response must not erase cached
    registry details. Explicit JSON nulls remain updates to SQL NULL.
    """

    org_number = _optional_text(
        payload.get("organisasjonsnummer"),
        field="organisasjonsnummer",
    )
    if org_number != requested_org_number:
        raise RegistryApiResponseError(
            "The response organisation number does not match the request."
        )

    name = _optional_text(payload.get("navn"), field="navn")
    if not name:
        raise RegistryApiResponseError("The response is missing the company name.")

    updates: dict[str, object] = {
        "name": name,
        "last_updated_at": retrieved_at,
    }

    if "organisasjonsform" in payload:
        legal_form = _optional_mapping(
            payload.get("organisasjonsform"),
            field="organisasjonsform",
        )
        if legal_form is None:
            updates["org_form_code"] = None
            updates["org_form_description"] = None
        else:
            if "kode" in legal_form:
                updates["org_form_code"] = _optional_text(
                    legal_form.get("kode"), field="organisasjonsform.kode"
                )
            if "beskrivelse" in legal_form:
                updates["org_form_description"] = _optional_text(
                    legal_form.get("beskrivelse"),
                    field="organisasjonsform.beskrivelse",
                )

    if "naeringskode1" in payload:
        industry = _optional_mapping(payload.get("naeringskode1"), field="naeringskode1")
        if industry is None:
            updates["nace_code"] = None
            updates["nace_description"] = None
        else:
            if "kode" in industry:
                updates["nace_code"] = _optional_text(
                    industry.get("kode"), field="naeringskode1.kode"
                )
            if "beskrivelse" in industry:
                updates["nace_description"] = _optional_text(
                    industry.get("beskrivelse"),
                    field="naeringskode1.beskrivelse",
                )

    if "registreringsdatoEnhetsregisteret" in payload:
        registered_date = _optional_text(
            payload.get("registreringsdatoEnhetsregisteret"),
            field="registreringsdatoEnhetsregisteret",
        )
        if registered_date is not None:
            try:
                date.fromisoformat(registered_date)
            except ValueError as error:
                raise RegistryApiResponseError(
                    "The response contains an invalid registry registration date."
                ) from error
        updates["registered_date"] = registered_date

    boolean_fields = {
        "registrertIMvaregisteret": "is_vat_registered",
        "konkurs": "is_bankrupt",
        "underAvvikling": "is_under_liquidation",
        "underTvangsavviklingEllerTvangsopplosning": (
            "is_under_forced_liquidation"
        ),
    }
    for api_field, database_field in boolean_fields.items():
        if api_field in payload:
            updates[database_field] = _optional_boolean(
                payload.get(api_field), field=api_field
            )

    employer_field = next(
        (
            key
            for key in (
                "harRegistrertAntallAnsatte",
                "registrertIArbeidsgiverregisteret",
            )
            if key in payload
        ),
        None,
    )
    if employer_field is not None:
        updates["is_employer"] = _optional_boolean(
            payload.get(employer_field), field=employer_field
        )

    if "hjemmeside" in payload:
        updates["website"] = _optional_text(
            payload.get("hjemmeside"), field="hjemmeside"
        )

    for api_field, database_field in (
        ("forretningsadresse", "business_address"),
        ("postadresse", "postal_address"),
    ):
        if api_field in payload:
            address = _optional_mapping(payload.get(api_field), field=api_field)
            updates[database_field] = _format_address(address, field=api_field)

    location = _location_mapping(payload)
    if location is not None:
        if "kommune" in location:
            updates["municipality"] = _optional_text(
                location.get("kommune"), field="adresse.kommune"
            )
        if "kommunenummer" in location:
            updates["municipality_number"] = _optional_text(
                location.get("kommunenummer"), field="adresse.kommunenummer"
            )
    elif "forretningsadresse" in payload or "postadresse" in payload:
        updates["municipality"] = None
        updates["municipality_number"] = None

    return updates


class BrregRegistryApiClient:
    """Timeout-bound client for one explicit Enhetsregister profile refresh."""

    def __init__(
        self,
        config: RegistryApiConfig | None = None,
        *,
        session: requests.Session | None = None,
    ) -> None:
        self.config = config or RegistryApiConfig.from_env()
        self.session = session or requests.Session()

    def fetch_company(self, org_number: str) -> dict[str, object]:
        normalized_org_number = "".join(
            character for character in str(org_number) if character.isdigit()
        )
        if len(normalized_org_number) != 9:
            raise ValueError("Organisation number must contain exactly nine digits.")

        try:
            response = self.session.get(
                f"{self.config.base_url}/{normalized_org_number}",
                headers={
                    "Accept": "application/json",
                    "User-Agent": "norwegian-pe-deal-screener/profile-refresh",
                },
                timeout=(
                    self.config.connect_timeout_seconds,
                    self.config.read_timeout_seconds,
                ),
            )
        except requests.Timeout as error:
            raise RegistryApiError(
                "The Brreg company registry request timed out."
            ) from error
        except requests.RequestException as error:
            raise RegistryApiError(
                "The Brreg company registry request failed before a response was received."
            ) from error

        if response.status_code == 404:
            raise RegistryCompanyNotFoundError(
                f"Brreg has no company record for {normalized_org_number}."
            )
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            suffix = f" Retry after {retry_after}." if retry_after else ""
            raise RegistryApiRateLimitError(
                f"Brreg rate-limited the company registry request.{suffix}",
                retry_after=retry_after,
            )
        if not 200 <= response.status_code < 300:
            raise RegistryApiResponseError(
                f"Brreg company registry API returned HTTP {response.status_code}."
            )

        try:
            payload = response.json()
        except ValueError as error:
            raise RegistryApiResponseError(
                "Brreg returned a company response that was not valid JSON."
            ) from error
        if not isinstance(payload, dict):
            raise RegistryApiResponseError(
                "Brreg returned an unexpected company response shape."
            )

        return normalize_registry_company(
            payload,
            requested_org_number=normalized_org_number,
            retrieved_at=utc_now_iso(),
        )
