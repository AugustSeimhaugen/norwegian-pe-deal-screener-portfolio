"""Client for structured annual-account data from Regnskapsregisteret.

Only the official Brønnøysundregistrene endpoint is supported. The API is
currently accessible without credentials, while optional HTTP Basic credentials
can be supplied through the environment if Brreg requires them for a deployment.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date
from typing import Literal

import requests

from src.config import FinancialApiConfig
from src.database import utc_now_iso


AccountType = Literal["SELSKAP", "KONSERN"]
ACCOUNT_TYPES: tuple[AccountType, ...] = ("SELSKAP", "KONSERN")
FINANCIAL_SOURCE = "Brønnøysundregistrene Regnskapsregister API"


class FinancialApiError(RuntimeError):
    """Base error for a failed or invalid Regnskapsregister request."""


class FinancialApiAuthenticationError(FinancialApiError):
    """Raised when the endpoint rejects the configured credentials."""


class FinancialApiRateLimitError(FinancialApiError):
    """Raised when Brreg asks the client to slow down."""

    def __init__(self, message: str, *, retry_after: str | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class FinancialApiResponseError(FinancialApiError):
    """Raised for an unexpected status or malformed response payload."""


def _nested_value(payload: dict[str, object], *keys: str) -> object:
    value: object = payload
    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _optional_number(value: object) -> int | float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise FinancialApiResponseError(
            f"Expected a JSON number or null, received {value!r}."
        )
    return value


def _interest_expense(payload: dict[str, object]) -> int | float | None:
    """Return the sum of interest components that Brreg actually reports.

    Completeness is intentionally separate from numeric presence:

    - both components reported: the value is their complete sum;
    - one component reported: the value is that reported subtotal;
    - neither component reported: the value is unknown (``None``).

    A missing component is never converted to zero. Explicit numeric zero is a
    reported value and is therefore preserved. The cached raw JSON retains which
    components were present so downstream consumers can distinguish a complete
    sum from a partial reported subtotal.
    """

    group_interest = _optional_number(
        _nested_value(
            payload,
            "resultatregnskapResultat",
            "finansresultat",
            "finanskostnad",
            "rentekostnadSammeKonsern",
        )
    )
    other_interest = _optional_number(
        _nested_value(
            payload,
            "resultatregnskapResultat",
            "finansresultat",
            "finanskostnad",
            "annenRentekostnad",
        )
    )
    reported_components = tuple(
        value for value in (group_interest, other_interest) if value is not None
    )
    if not reported_components:
        return None
    return sum(reported_components)


@dataclass(frozen=True)
class FinancialRecord:
    """Normalized subset of one official annual-account response record."""

    org_number: str
    period_start: str
    period_end: str
    accounting_year: int
    account_type: AccountType
    currency: str | None
    revenue: int | float | None
    operating_profit: int | float | None
    annual_result: int | float | None
    total_assets: int | float | None
    equity: int | float | None
    short_term_debt: int | float | None
    long_term_debt: int | float | None
    total_debt: int | float | None
    interest_expense: int | float | None
    employees: int | None
    source_record_id: str | None
    source: str
    retrieved_at: str
    raw_json: str

    def to_database_row(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_api(
        cls,
        payload: dict[str, object],
        *,
        requested_org_number: str,
        retrieved_at: str,
    ) -> "FinancialRecord":
        org_number = str(
            _nested_value(payload, "virksomhet", "organisasjonsnummer") or ""
        ).strip()
        if org_number != requested_org_number:
            raise FinancialApiResponseError(
                "The response organisation number does not match the request."
            )

        account_type = str(payload.get("regnskapstype") or "").upper()
        if account_type not in ACCOUNT_TYPES:
            raise FinancialApiResponseError(
                f"Unsupported or missing account type: {account_type or 'unknown'}."
            )

        period_start = str(
            _nested_value(payload, "regnskapsperiode", "fraDato") or ""
        )
        period_end = str(
            _nested_value(payload, "regnskapsperiode", "tilDato") or ""
        )
        try:
            period_start_date = date.fromisoformat(period_start)
            period_end_date = date.fromisoformat(period_end)
            if period_end_date < period_start_date:
                raise ValueError("Period end precedes start.")
        except ValueError as error:
            raise FinancialApiResponseError(
                "The response is missing a valid accounting period."
            ) from error

        source_record_id_value = payload.get("id")
        source_record_id = (
            str(source_record_id_value) if source_record_id_value is not None else None
        )
        currency_value = payload.get("valuta")
        currency = str(currency_value).strip() if currency_value else None

        return cls(
            org_number=org_number,
            period_start=period_start_date.isoformat(),
            period_end=period_end_date.isoformat(),
            accounting_year=period_end_date.year,
            account_type=account_type,  # type: ignore[arg-type]
            currency=currency,
            revenue=_optional_number(
                _nested_value(
                    payload,
                    "resultatregnskapResultat",
                    "driftsresultat",
                    "driftsinntekter",
                    "sumDriftsinntekter",
                )
            ),
            operating_profit=_optional_number(
                _nested_value(
                    payload,
                    "resultatregnskapResultat",
                    "driftsresultat",
                    "driftsresultat",
                )
            ),
            annual_result=_optional_number(
                _nested_value(payload, "resultatregnskapResultat", "aarsresultat")
            ),
            total_assets=_optional_number(
                _nested_value(payload, "eiendeler", "sumEiendeler")
            ),
            equity=_optional_number(
                _nested_value(
                    payload, "egenkapitalGjeld", "egenkapital", "sumEgenkapital"
                )
            ),
            short_term_debt=_optional_number(
                _nested_value(
                    payload,
                    "egenkapitalGjeld",
                    "gjeldOversikt",
                    "kortsiktigGjeld",
                    "sumKortsiktigGjeld",
                )
            ),
            long_term_debt=_optional_number(
                _nested_value(
                    payload,
                    "egenkapitalGjeld",
                    "gjeldOversikt",
                    "langsiktigGjeld",
                    "sumLangsiktigGjeld",
                )
            ),
            total_debt=_optional_number(
                _nested_value(
                    payload, "egenkapitalGjeld", "gjeldOversikt", "sumGjeld"
                )
            ),
            interest_expense=_interest_expense(payload),
            employees=None,
            source_record_id=source_record_id,
            source=FINANCIAL_SOURCE,
            retrieved_at=retrieved_at,
            raw_json=json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ),
        )


class BrregFinancialApiClient:
    """Timeout-bound client for the official structured financial endpoint."""

    def __init__(
        self,
        config: FinancialApiConfig | None = None,
        *,
        session: requests.Session | None = None,
    ) -> None:
        self.config = config or FinancialApiConfig.from_env()
        self.session = session or requests.Session()

    def fetch_financials(
        self,
        org_number: str,
        *,
        year: int | None = None,
        account_type: AccountType | None = None,
    ) -> list[FinancialRecord]:
        normalized_org_number = "".join(
            character for character in str(org_number) if character.isdigit()
        )
        if len(normalized_org_number) != 9:
            raise ValueError("Organisation number must contain exactly nine digits.")
        if account_type is not None and account_type not in ACCOUNT_TYPES:
            raise ValueError(f"Unsupported account type: {account_type}")

        params: dict[str, object] = {}
        if year is not None:
            params["år"] = int(year)
        if account_type is not None:
            params["regnskapstype"] = account_type

        auth = None
        if self.config.username and self.config.password:
            auth = (self.config.username, self.config.password)

        try:
            response = self.session.get(
                f"{self.config.base_url}/{normalized_org_number}",
                params=params,
                headers={
                    "Accept": "application/json",
                    "User-Agent": "norwegian-pe-deal-screener/phase-2a",
                },
                timeout=(
                    self.config.connect_timeout_seconds,
                    self.config.read_timeout_seconds,
                ),
                auth=auth,
            )
        except requests.Timeout as error:
            raise FinancialApiError(
                "The Brreg financial API request timed out."
            ) from error
        except requests.RequestException as error:
            raise FinancialApiError(
                "The Brreg financial API request failed before a response was received."
            ) from error

        if response.status_code in (401, 403):
            raise FinancialApiAuthenticationError(
                "Brreg rejected the financial API credentials. Check the optional "
                "BRREG_FINANCIAL_API_USERNAME/PASSWORD settings."
            )
        if response.status_code == 404:
            return []
        if response.status_code == 429:
            retry_after = response.headers.get("Retry-After")
            suffix = f" Retry after {retry_after}." if retry_after else ""
            raise FinancialApiRateLimitError(
                f"Brreg rate-limited the financial API request.{suffix}",
                retry_after=retry_after,
            )
        if not 200 <= response.status_code < 300:
            raise FinancialApiResponseError(
                f"Brreg financial API returned HTTP {response.status_code}."
            )

        try:
            payload = response.json()
        except ValueError as error:
            raise FinancialApiResponseError(
                "Brreg returned a response that was not valid JSON."
            ) from error

        if isinstance(payload, dict):
            records_payload = [payload]
        elif isinstance(payload, list) and all(
            isinstance(record, dict) for record in payload
        ):
            records_payload = payload
        else:
            raise FinancialApiResponseError(
                "Brreg returned an unexpected financial response shape."
            )

        retrieved_at = utc_now_iso()
        records = [
            FinancialRecord.from_api(
                record,
                requested_org_number=normalized_org_number,
                retrieved_at=retrieved_at,
            )
            for record in records_payload
        ]
        unique: dict[tuple, FinancialRecord] = {}
        for record in records:
            key = (record.org_number, record.period_start, record.period_end, record.account_type)
            if key in unique and unique[key] != record:
                raise FinancialApiResponseError(
                    "Brreg returned conflicting versions of the same accounting period. "
                    "No reliable amendment order is supplied; the cache was not changed."
                )
            unique[key] = record
        return list(unique.values())
