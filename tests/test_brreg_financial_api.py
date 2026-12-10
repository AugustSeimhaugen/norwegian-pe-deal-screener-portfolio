from __future__ import annotations

import json
from pathlib import Path

import pytest
import requests

from src.brreg_financial_api import (
    BrregFinancialApiClient,
    FinancialApiAuthenticationError,
    FinancialApiError,
    FinancialApiRateLimitError,
    FinancialApiResponseError,
)
from src.config import FinancialApiConfig, FinancialApiConfigurationError


FIXTURE_PATH = Path(__file__).parent / "fixtures" / "regnskapsregister_financials.json"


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


def fixture_payload():
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_client_parses_structured_fields_and_request_options() -> None:
    session = FakeSession(FakeResponse(200, fixture_payload()))
    client = BrregFinancialApiClient(
        FinancialApiConfig(
            base_url="https://data.brreg.no/regnskapsregisteret/regnskap",
            connect_timeout_seconds=2.5,
            read_timeout_seconds=12.0,
        ),
        session=session,
    )

    records = client.fetch_financials(
        "123 456 789",
        year=2025,
        account_type="SELSKAP",
    )

    assert len(records) == 2
    company = records[0]
    assert company.org_number == "123456789"
    assert company.period_start == "2025-01-01"
    assert company.period_end == "2025-12-31"
    assert company.accounting_year == 2025
    assert company.account_type == "SELSKAP"
    assert company.currency == "NOK"
    assert company.revenue == 11_500_000.0
    assert company.operating_profit == -45_000.0
    assert company.annual_result == -95_000.0
    assert company.total_assets == 4_200_000.0
    assert company.equity == 1_800_000.0
    assert company.short_term_debt == 2_400_000.0
    assert company.long_term_debt is None
    assert company.total_debt == 2_400_000.0
    assert company.interest_expense is None
    assert company.source_record_id == "9000001"
    assert json.loads(company.raw_json)["id"] == 9000001

    missing = records[1]
    assert missing.revenue is None
    assert missing.total_assets is None
    assert missing.equity is None
    assert missing.short_term_debt is None
    assert missing.long_term_debt is None
    assert missing.interest_expense == 1_000.0

    call = session.calls[0]
    assert call["url"].endswith("/123456789")
    assert call["params"] == {"år": 2025, "regnskapstype": "SELSKAP"}
    assert call["timeout"] == (2.5, 12.0)
    assert call["auth"] is None


@pytest.mark.parametrize(
    ("components", "expected"),
    [
        (
            {
                "rentekostnadSammeKonsern": 1_500.0,
                "annenRentekostnad": 42_500.0,
            },
            44_000.0,
        ),
        ({"rentekostnadSammeKonsern": 1_500.0}, 1_500.0),
        ({"annenRentekostnad": 42_500.0}, 42_500.0),
        ({}, None),
        (
            {
                "rentekostnadSammeKonsern": 0.0,
                "annenRentekostnad": 0.0,
            },
            0.0,
        ),
    ],
    ids=("both", "group-only", "other-only", "both-absent", "explicit-zeroes"),
)
def test_interest_expense_preserves_reported_components(
    components: dict[str, float],
    expected: float | None,
) -> None:
    payload = fixture_payload()[0]
    finance_cost = payload["resultatregnskapResultat"]["finansresultat"][
        "finanskostnad"
    ]
    finance_cost.pop("rentekostnadSammeKonsern", None)
    finance_cost.pop("annenRentekostnad", None)
    finance_cost.update(components)
    client = BrregFinancialApiClient(
        FinancialApiConfig(),
        session=FakeSession(FakeResponse(200, [payload])),
    )

    record = client.fetch_financials("123456789")[0]

    assert record.interest_expense == expected


def test_environment_configuration_supports_optional_basic_auth(monkeypatch) -> None:
    monkeypatch.setenv("BRREG_FINANCIAL_API_USERNAME", "api-user")
    monkeypatch.setenv("BRREG_FINANCIAL_API_PASSWORD", "api-password")
    monkeypatch.setenv("BRREG_FINANCIAL_API_CONNECT_TIMEOUT_SECONDS", "3")
    monkeypatch.setenv("BRREG_FINANCIAL_API_READ_TIMEOUT_SECONDS", "14.5")
    session = FakeSession(FakeResponse(200, []))
    client = BrregFinancialApiClient(FinancialApiConfig.from_env(), session=session)

    assert client.fetch_financials("123456789") == []
    assert session.calls[0]["auth"] == ("api-user", "api-password")
    assert session.calls[0]["timeout"] == (3.0, 14.5)

    monkeypatch.delenv("BRREG_FINANCIAL_API_PASSWORD")
    with pytest.raises(FinancialApiConfigurationError, match="Set both"):
        FinancialApiConfig.from_env()


@pytest.mark.parametrize(
    ("response", "error_type"),
    [
        (FakeResponse(401, {}), FinancialApiAuthenticationError),
        (
            FakeResponse(429, {}, headers={"Retry-After": "30"}),
            FinancialApiRateLimitError,
        ),
        (FakeResponse(503, {}), FinancialApiResponseError),
        (FakeResponse(200, ValueError("invalid json")), FinancialApiResponseError),
        (FakeResponse(200, "unexpected"), FinancialApiResponseError),
    ],
)
def test_client_reports_http_and_payload_errors(response, error_type) -> None:
    client = BrregFinancialApiClient(
        FinancialApiConfig(),
        session=FakeSession(response),
    )
    with pytest.raises(error_type):
        client.fetch_financials("123456789")


def test_client_reports_transport_timeout() -> None:
    client = BrregFinancialApiClient(
        FinancialApiConfig(),
        session=FakeSession(error=requests.Timeout("slow")),
    )
    with pytest.raises(FinancialApiError, match="timed out"):
        client.fetch_financials("123456789")


def test_client_rejects_ambiguous_amendments_and_collapses_identical_duplicates():
    from copy import deepcopy

    original = fixture_payload()[0]
    amendment = deepcopy(original)
    amendment["id"] = original["id"] + 1
    for payload in ([original, amendment], [amendment, original]):
        client = BrregFinancialApiClient(FinancialApiConfig(), session=FakeSession(FakeResponse(200, payload)))
        with pytest.raises(FinancialApiResponseError, match="conflicting versions"):
            client.fetch_financials("123456789")
    client = BrregFinancialApiClient(FinancialApiConfig(), session=FakeSession(FakeResponse(200, [original, original])))
    assert len(client.fetch_financials("123456789")) == 1


def test_client_rejects_reversed_accounting_period():
    payload = fixture_payload()[0]
    payload["regnskapsperiode"]["fraDato"] = "2026-01-01"
    client = BrregFinancialApiClient(FinancialApiConfig(), session=FakeSession(FakeResponse(200, [payload])))
    with pytest.raises(FinancialApiResponseError, match="period"):
        client.fetch_financials("123456789")
