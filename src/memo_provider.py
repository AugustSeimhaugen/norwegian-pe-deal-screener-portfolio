"""Provider adapters for Phase 3D memo generation."""

from __future__ import annotations

import json
import time
from collections.abc import Callable

from src.memo_models import (
    MemoSettings, ProviderResult, ProviderUsage, serialize_model_payload,
)
from src.memo_projection import DEVELOPER_PROMPT


class FakeMemoProvider:
    provider_id = "fake"

    def __init__(self, result: ProviderResult | Callable[..., ProviderResult]):
        self.result = result
        self.calls: list[tuple[dict, dict, MemoSettings]] = []

    def generate(self, payload: dict, response_schema: dict, settings: MemoSettings) -> ProviderResult:
        self.calls.append((payload, response_schema, settings))
        return self.result(payload, response_schema, settings) if callable(self.result) else self.result


def _provider_usage(result) -> ProviderUsage | None:
    usage = getattr(result, "usage", None)
    if usage is None:
        return None
    return ProviderUsage(
        getattr(usage, "input_tokens", None),
        getattr(getattr(usage, "input_tokens_details", None), "cached_tokens", None),
        getattr(usage, "output_tokens", None),
        getattr(getattr(usage, "output_tokens_details", None), "reasoning_tokens", None),
    )


def _refusal_text(response) -> str | None:
    """Extract refusals without coupling the application to SDK model classes."""
    for item in getattr(response, "output", None) or []:
        for content in getattr(item, "content", None) or []:
            if getattr(content, "type", None) == "refusal" or getattr(content, "refusal", None):
                return str(getattr(content, "refusal", None) or "refusal")
    return None


def _safe_exception_field(error: Exception, name: str) -> str | None:
    """Read one bounded scalar provider field without serialising error bodies."""
    try:
        value = getattr(error, name, None)
    except Exception:
        return None
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        return None
    text = str(value)
    return text if 0 < len(text) <= 200 else None


class OpenAIMemoProvider:
    provider_id = "openai"

    def __init__(self, client=None):
        self._client = client

    def generate(self, payload: dict, response_schema: dict, settings: MemoSettings) -> ProviderResult:
        started = time.monotonic()
        try:
            client = self._client
            if client is None:
                from openai import OpenAI
                client = OpenAI(max_retries=0, timeout=settings.timeout_seconds)
            result = client.responses.create(
                model=settings.model,
                input=[
                    {"role": "developer", "content": DEVELOPER_PROMPT},
                    {"role": "user", "content": serialize_model_payload(payload)},
                ],
                text={"format": {"type": "json_schema", "name": "memo_response", "strict": True, "schema": response_schema}},
                max_output_tokens=settings.max_output_tokens,
                tools=[], store=False,
            )
            common = {
                "requested_model": settings.model,
                "returned_model": getattr(result, "model", None),
                "provider_request_id": getattr(result, "id", None),
                "provider_fingerprint": getattr(result, "system_fingerprint", None),
                "usage": _provider_usage(result),
                "latency_ms": round((time.monotonic() - started) * 1000),
            }
            refusal = _refusal_text(result)
            if refusal is not None:
                return ProviderResult("refused", None, error_code="refusal", **common)
            status = getattr(result, "status", None)
            if status != "completed":
                outcome = status if status in {"incomplete", "failed", "cancelled", "queued", "in_progress"} else "unsuccessful"
                detail = getattr(result, "incomplete_details", None) or getattr(result, "error", None)
                error_code = getattr(detail, "reason", None) or getattr(detail, "code", None) or str(status or "unknown_status")
                return ProviderResult(outcome, None, error_code=str(error_code), **common)
            try:
                content = json.loads(result.output_text)
            except (AttributeError, TypeError, json.JSONDecodeError):
                return ProviderResult("malformed", None, error_code="invalid_json", **common)
            return ProviderResult("completed", content, **common)
        except Exception as error:
            return ProviderResult(
                "error", None, settings.model,
                provider_request_id=_safe_exception_field(error, "request_id"),
                latency_ms=round((time.monotonic() - started) * 1000),
                error_code=_safe_exception_field(error, "code") or type(error).__name__,
            )
