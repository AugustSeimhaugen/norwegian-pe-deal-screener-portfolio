"""Project paths and external service configuration."""

import os
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PROCESSED_DATA_DIR = DATA_DIR / "processed"

DEFAULT_CSV_PATH = RAW_DATA_DIR / "brreg_enheter.csv.gz"
DATABASE_PATH = PROCESSED_DATA_DIR / "pe_screener.sqlite3"

BRREG_CSV_URL = "https://data.brreg.no/enhetsregisteret/api/enheter/lastned/csv"
DEFAULT_BRREG_REGISTRY_API_BASE_URL = (
    "https://data.brreg.no/enhetsregisteret/api/enheter"
)

DEFAULT_BRREG_FINANCIAL_API_BASE_URL = (
    "https://data.brreg.no/regnskapsregisteret/regnskap"
)


class FinancialApiConfigurationError(ValueError):
    """Raised when financial API environment variables are incomplete or invalid."""


class RegistryApiConfigurationError(ValueError):
    """Raised when registry API environment variables are invalid."""


def _positive_float_from_env(name: str, default: float) -> float:
    raw_value = os.getenv(name)
    if raw_value is None or not raw_value.strip():
        return default
    try:
        value = float(raw_value)
    except ValueError as error:
        raise FinancialApiConfigurationError(
            f"{name} must be a positive number of seconds."
        ) from error
    if value <= 0:
        raise FinancialApiConfigurationError(
            f"{name} must be a positive number of seconds."
        )
    return value


def _positive_registry_float_from_env(name: str, default: float) -> float:
    raw_value = os.getenv(name)
    if raw_value is None or not raw_value.strip():
        return default
    try:
        value = float(raw_value)
    except ValueError as error:
        raise RegistryApiConfigurationError(
            f"{name} must be a positive number of seconds."
        ) from error
    if value <= 0:
        raise RegistryApiConfigurationError(
            f"{name} must be a positive number of seconds."
        )
    return value


@dataclass(frozen=True)
class RegistryApiConfig:
    """Environment-backed configuration for Enhetsregisteret profile refreshes."""

    base_url: str = DEFAULT_BRREG_REGISTRY_API_BASE_URL
    connect_timeout_seconds: float = 5.0
    read_timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls) -> "RegistryApiConfig":
        base_url = os.getenv(
            "BRREG_REGISTRY_API_BASE_URL",
            DEFAULT_BRREG_REGISTRY_API_BASE_URL,
        ).strip().rstrip("/")
        if not base_url:
            raise RegistryApiConfigurationError(
                "BRREG_REGISTRY_API_BASE_URL cannot be empty."
            )
        return cls(
            base_url=base_url,
            connect_timeout_seconds=_positive_registry_float_from_env(
                "BRREG_REGISTRY_API_CONNECT_TIMEOUT_SECONDS", 5.0
            ),
            read_timeout_seconds=_positive_registry_float_from_env(
                "BRREG_REGISTRY_API_READ_TIMEOUT_SECONDS", 30.0
            ),
        )


@dataclass(frozen=True)
class FinancialApiConfig:
    """Environment-backed configuration for the official Regnskapsregister API."""

    base_url: str = DEFAULT_BRREG_FINANCIAL_API_BASE_URL
    username: str | None = None
    password: str | None = None
    connect_timeout_seconds: float = 5.0
    read_timeout_seconds: float = 30.0

    @classmethod
    def from_env(cls) -> "FinancialApiConfig":
        base_url = os.getenv(
            "BRREG_FINANCIAL_API_BASE_URL",
            DEFAULT_BRREG_FINANCIAL_API_BASE_URL,
        ).strip().rstrip("/")
        if not base_url:
            raise FinancialApiConfigurationError(
                "BRREG_FINANCIAL_API_BASE_URL cannot be empty."
            )

        username = os.getenv("BRREG_FINANCIAL_API_USERNAME") or None
        password = os.getenv("BRREG_FINANCIAL_API_PASSWORD") or None
        if bool(username) != bool(password):
            raise FinancialApiConfigurationError(
                "Set both BRREG_FINANCIAL_API_USERNAME and "
                "BRREG_FINANCIAL_API_PASSWORD, or leave both unset."
            )

        return cls(
            base_url=base_url,
            username=username,
            password=password,
            connect_timeout_seconds=_positive_float_from_env(
                "BRREG_FINANCIAL_API_CONNECT_TIMEOUT_SECONDS", 5.0
            ),
            read_timeout_seconds=_positive_float_from_env(
                "BRREG_FINANCIAL_API_READ_TIMEOUT_SECONDS", 30.0
            ),
        )
