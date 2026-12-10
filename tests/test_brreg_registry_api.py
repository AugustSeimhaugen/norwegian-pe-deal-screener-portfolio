from __future__ import annotations

import json
from pathlib import Path

import pytest
import requests

from src.brreg_registry_api import (
    BrregRegistryApiClient,
    RegistryApiError,
    RegistryApiRateLimitError,
    RegistryApiResponseError,
    RegistryCompanyNotFoundError,
    normalize_registry_company,
)
from src.config import RegistryApiConfig, RegistryApiConfigurationError


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "enhetsregister_company.json"


class FakeResponse:
    def __init__(self, status_code: int, payload, *, headers=None) -> None:
        self.status_code = status_code
        self.payload = payload
        self.headers = headers or {}

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FakeSession:
    def __init__(self, response=None, *, error=None) -> None:
        self.response = response
        self.error = error
        self.calls: list[dict[str, object]] = []

    def get(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if self.error:
            raise self.error
        return self.response


def fixture_payload() -> dict[str, object]:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_client_parses_official_company_fields_and_uses_timeouts() -> None:
    session = FakeSession(FakeResponse(200, fixture_payload()))
    client = BrregRegistryApiClient(
        RegistryApiConfig(
            base_url="https://data.brreg.no/enhetsregisteret/api/enheter",
            connect_timeout_seconds=2.5,
            read_timeout_seconds=12.0,
        ),
        session=session,
    )

    updates = client.fetch_company("123 456 789")

    assert updates["name"] == "ALPHA EKSEMPEL HOLDING AS"
    assert updates["org_form_code"] == "AS"
    assert updates["org_form_description"] == "Aksjeselskap"
    assert updates["nace_code"] == "62.010"
    assert updates["registered_date"] == "2018-05-12"
    assert updates["is_vat_registered"] == 0
    assert updates["is_employer"] == 1
    assert updates["is_bankrupt"] == 0
    assert updates["website"] == "https://alpha.example.no"
    assert updates["business_address"] == "Langgata 1, 4306 SANDNES"
    assert updates["postal_address"] is None
    assert updates["municipality"] == "SANDNES"
    assert updates["municipality_number"] == "1108"
    assert updates["last_updated_at"]

    call = session.calls[0]
    assert call["url"].endswith("/123456789")
    assert call["timeout"] == (2.5, 12.0)
    assert call["headers"]["Accept"] == "application/json"


def test_normalizer_omits_absent_optional_fields_instead_of_clearing_them() -> None:
    updates = normalize_registry_company(
        {
            "organisasjonsnummer": "123456789",
            "navn": "ALPHA AS",
        },
        requested_org_number="123456789",
        retrieved_at="2026-09-01T10:00:00+00:00",
    )

    assert updates == {
        "name": "ALPHA AS",
        "last_updated_at": "2026-09-01T10:00:00+00:00",
    }


def test_normalizer_preserves_explicit_nulls_as_unknown() -> None:
    updates = normalize_registry_company(
        {
            "organisasjonsnummer": "123456789",
            "navn": "ALPHA AS",
            "hjemmeside": None,
            "forretningsadresse": None,
        },
        requested_org_number="123456789",
        retrieved_at="2026-09-01T10:00:00+00:00",
    )

    assert updates["website"] is None
    assert updates["business_address"] is None
    assert updates["municipality"] is None
    assert updates["municipality_number"] is None


def test_registry_environment_configuration(monkeypatch) -> None:
    monkeypatch.setenv(
        "BRREG_REGISTRY_API_BASE_URL",
        "https://registry.example.test/entities/",
    )
    monkeypatch.setenv("BRREG_REGISTRY_API_CONNECT_TIMEOUT_SECONDS", "3")
    monkeypatch.setenv("BRREG_REGISTRY_API_READ_TIMEOUT_SECONDS", "14.5")

    config = RegistryApiConfig.from_env()

    assert config.base_url == "https://registry.example.test/entities"
    assert config.connect_timeout_seconds == 3.0
    assert config.read_timeout_seconds == 14.5

    monkeypatch.setenv("BRREG_REGISTRY_API_READ_TIMEOUT_SECONDS", "0")
    with pytest.raises(RegistryApiConfigurationError, match="positive"):
        RegistryApiConfig.from_env()


@pytest.mark.parametrize(
    ("response", "error_type"),
    [
        (FakeResponse(404, {}), RegistryCompanyNotFoundError),
        (
            FakeResponse(429, {}, headers={"Retry-After": "30"}),
            RegistryApiRateLimitError,
        ),
        (FakeResponse(503, {}), RegistryApiResponseError),
        (FakeResponse(200, ValueError("invalid json")), RegistryApiResponseError),
        (FakeResponse(200, []), RegistryApiResponseError),
        (
            FakeResponse(
                200,
                {"organisasjonsnummer": "987654321", "navn": "WRONG AS"},
            ),
            RegistryApiResponseError,
        ),
    ],
)
def test_client_reports_http_and_payload_errors(response, error_type) -> None:
    client = BrregRegistryApiClient(
        RegistryApiConfig(),
        session=FakeSession(response),
    )
    with pytest.raises(error_type):
        client.fetch_company("123456789")


def test_client_reports_transport_timeout() -> None:
    client = BrregRegistryApiClient(
        RegistryApiConfig(),
        session=FakeSession(error=requests.Timeout("slow")),
    )
    with pytest.raises(RegistryApiError, match="timed out"):
        client.fetch_company("123456789")
