"""Provider-neutral contracts for Phase 3D sourcing memos."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import json
from typing import Protocol


MEMO_RESPONSE_VERSION = "memo-response-v4"
MEMO_ENVELOPE_VERSION = "sourcing-memo-v4"
MEMO_PROJECTION_VERSION = "memo-projection-v4"
MEMO_PROMPT_VERSION = "memo-prompt-v4"
MEMO_VALIDATOR_VERSION = "memo-validator-v4"
MEMO_HTML_VERSION = "memo-html-v4"
MEMO_OBSERVATION_VERSION = "memo-observations-v2"
MEMO_FIXED_ORDER_VERSION = "memo-fixed-order-v2"
MEMO_PLACEMENT_VERSION = "memo-placement-v1"
MEMO_QUESTION_VERSION = "memo-questions-v1"
MEMO_CATEGORICAL_VERSION = "memo-categorical-implications-v1"

MAX_INPUT_TOKENS = 16_000
MAX_OUTPUT_TOKENS = 4_000
MAX_ATTEMPT_COST_USD = 0.50
REQUEST_TIMEOUT_SECONDS = 90


@dataclass(frozen=True)
class MemoSettings:
    model: str
    max_output_tokens: int = MAX_OUTPUT_TOKENS
    timeout_seconds: float = REQUEST_TIMEOUT_SECONDS
    language: str = "en"

    def __post_init__(self) -> None:
        if not self.model.strip():
            raise ValueError("A selected memo model is required.")
        if self.language != "en":
            raise ValueError("Phase 3D v1 supports English only.")
        if not 1 <= self.max_output_tokens <= MAX_OUTPUT_TOKENS:
            raise ValueError("Memo output-token limit is outside the approved range.")
        if not 0 < self.timeout_seconds <= REQUEST_TIMEOUT_SECONDS:
            raise ValueError("Memo timeout is outside the approved range.")


@dataclass(frozen=True)
class MemoPricing:
    model: str
    input_usd_per_million: float
    output_usd_per_million: float
    version: str
    checked_on: str
    currency: str = "USD"

    def __post_init__(self) -> None:
        if self.currency != "USD" or not self.version or not self.checked_on:
            raise ValueError("Complete USD pricing identity is required.")
        if self.model.strip() == "" or self.input_usd_per_million < 0 or self.output_usd_per_million < 0:
            raise ValueError("Valid non-negative model pricing is required.")


@dataclass(frozen=True)
class ProviderUsage:
    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None


@dataclass(frozen=True)
class ProviderResult:
    outcome: str
    content: dict | None
    requested_model: str
    returned_model: str | None = None
    provider_request_id: str | None = None
    provider_fingerprint: str | None = None
    usage: ProviderUsage | None = None
    latency_ms: int | None = None
    error_code: str | None = None


class MemoProvider(Protocol):
    provider_id: str

    def generate(
        self, payload: dict, response_schema: dict, settings: MemoSettings
    ) -> ProviderResult:
        """Make exactly one foreground generation attempt."""


def serialize_model_payload(payload: dict) -> str:
    """Return the exact deterministic user payload sent to the provider."""
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


MEMO_RESPONSE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "schema_version", "status", "abstention_reason",
        "observation_ids", "follow_up_question_ids",
    ],
    "properties": {
        "schema_version": {"type": "string", "const": MEMO_RESPONSE_VERSION},
        "status": {"type": "string", "enum": ["draft", "abstained"]},
        "abstention_reason": {
            "anyOf": [
                {"type": "null"},
                {"type": "string", "enum": ["insufficient_evidence", "cannot_ground_response"]},
            ]
        },
        "observation_ids": {
            "type": "array", "minItems": 0, "maxItems": 6,
            "items": {"type": "string", "minLength": 1, "maxLength": 160},
        },
        "follow_up_question_ids": {
            "type": "array", "minItems": 0, "maxItems": 5,
            "items": {"type": "string", "minLength": 1, "maxLength": 160},
        },
    },
}


def memo_response_schema(
    mode: str,
    eligible_observation_ids: list[str] | None = None,
    eligible_question_ids: list[str] | None = None,
) -> dict:
    """Return a strict ID-only schema bound to the exact eligible sets."""
    if mode not in {"financial", "registry_only"}:
        raise ValueError("Unsupported memo mode for response schema.")
    schema = deepcopy(MEMO_RESPONSE_SCHEMA)
    bindings = {
        "observation_ids": (eligible_observation_ids, 6),
        "follow_up_question_ids": (eligible_question_ids, 5),
    }
    for field, (values, limit) in bindings.items():
        if values is None:
            continue
        target = schema["properties"][field]
        target["maxItems"] = min(limit, len(values))
        if values:
            target["items"] = {"type": "string", "enum": list(values)}
    return schema
