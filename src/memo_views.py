"""Streamlit generation and review controls for Phase 3D sourcing memos."""

from __future__ import annotations

import os

import streamlit as st

from src.evidence_package import GeneratedPackage
from src.memo_models import MemoPricing, MemoSettings
from src.memo_provider import OpenAIMemoProvider
from src.memo_service import MemoGenerationError, generate_memo, preflight, set_review_state


def _configuration():
    names = ("OPENAI_MEMO_MODEL", "OPENAI_MEMO_INPUT_USD_PER_MILLION", "OPENAI_MEMO_OUTPUT_USD_PER_MILLION", "OPENAI_MEMO_PRICING_VERSION", "OPENAI_MEMO_PRICING_CHECKED_ON")
    values = {name: os.getenv(name) for name in names}
    if not os.getenv("OPENAI_API_KEY") or any(not values[name] for name in names):
        return None
    try:
        settings = MemoSettings(values["OPENAI_MEMO_MODEL"])
        pricing = MemoPricing(settings.model, float(values["OPENAI_MEMO_INPUT_USD_PER_MILLION"]), float(values["OPENAI_MEMO_OUTPUT_USD_PER_MILLION"]), values["OPENAI_MEMO_PRICING_VERSION"], values["OPENAI_MEMO_PRICING_CHECKED_ON"])
    except (TypeError, ValueError):
        return None
    return settings, pricing


def render_sourcing_memo(package: GeneratedPackage, state_suffix: str, provider=None, configuration=None) -> None:
    st.subheader("AI sourcing memo")
    st.caption("Generate an English draft from the allowlisted facts in this frozen evidence package. The configured OpenAI model receives application-authored observation and question candidates and returns only ordered eligible IDs; Python owns all displayed wording, values, citations, and mandatory limitations. Provider retention controls are separate from response storage.")
    configured = configuration or _configuration()
    if configured is None:
        st.info("Memo generation is unavailable until an explicit model, current pricing metadata, and API key are configured.")
        return
    settings, pricing = configured
    try:
        gate = preflight(package.evidence, settings, pricing)
    except MemoGenerationError as error:
        st.error(str(error))
        return
    except (KeyError, TypeError, ValueError):
        st.error("The evidence package failed integrity validation and cannot be used for memo generation.")
        return
    st.caption(f"Evidence package {package.evidence['manifest']['package_id']} · scope {package.evidence['selection'].get('resolved_scope') or 'registry only'} · snapshot {package.evidence['manifest']['generated_at']} · estimated maximum cost US${gate['estimated_max_cost_usd']:.4f}.")
    state_key = f"sourcing_memo_{state_suffix}"
    failure_key = f"sourcing_memo_failure_{state_suffix}"
    attempts_key = f"sourcing_memo_attempts_{state_suffix}"
    existing_draft = st.session_state.get(state_key)
    action_label = "Regenerate AI sourcing memo" if existing_draft is not None else "Generate AI sourcing memo"
    action_key = f"regenerate_memo_{state_suffix}" if existing_draft is not None else f"generate_memo_{state_suffix}"
    if st.button(action_label, key=action_key):
        try:
            with st.spinner("Generating one memo attempt…"):
                generated = generate_memo(package, provider or OpenAIMemoProvider(), settings, pricing)
        except MemoGenerationError as error:
            st.session_state[failure_key] = str(error)
            attempt = {"message": str(error), **error.attempt}
            st.session_state.setdefault(attempts_key, []).append(attempt)
        except (KeyError, TypeError, ValueError):
            message = "The evidence package failed integrity validation and memo generation was blocked."
            st.session_state[failure_key] = message
            st.session_state.setdefault(attempts_key, []).append({"message": message, "outcome": "blocked_invalid_evidence", "usage": None})
        else:
            st.session_state[state_key] = generated
            st.session_state.setdefault(attempts_key, []).append({
                "message": "Generation completed.",
                "provider": generated.memo["generation"]["provider"],
                "outcome": generated.memo["generation"]["outcome"],
                "requested_model": generated.memo["generation"]["requested_model"],
                "returned_model": generated.memo["generation"]["returned_model"],
                "provider_request_id": generated.memo["generation"]["provider_request_id"],
                "provider_fingerprint": generated.memo["generation"]["provider_fingerprint"],
                "error_code": None,
                "latency_ms": generated.memo["generation"]["latency_ms"],
                "usage": generated.memo["generation"]["usage"],
            })
            st.session_state.pop(failure_key, None)
    if st.session_state.get(failure_key):
        st.error(f"Latest generation attempt failed: {st.session_state[failure_key]}")
    attempts = st.session_state.get(attempts_key, [])
    if attempts:
        with st.expander("Generation attempts"):
            for index, attempt in enumerate(attempts, start=1):
                usage = attempt.get("usage") or {}
                usage_text = "usage unavailable" if not usage.get("available") else f"input {usage.get('input_tokens')}, output {usage.get('output_tokens')}, estimated charge {usage.get('estimated_charge_usd')} USD"
                st.write(f"Attempt {index}: {attempt.get('outcome', 'unknown')} · {usage_text} · {attempt.get('message', '')}")
    generated = st.session_state.get(state_key)
    if generated is None:
        return
    status = generated.memo["review"]["status"]
    {"unreviewed": st.warning, "reviewed": st.success, "rejected": st.error}[status](
        {"unreviewed": "Unreviewed AI draft", "reviewed": "Reviewed AI draft", "rejected": "Rejected AI draft"}[status]
    )
    st.components.v1.html(generated.html, height=700, scrolling=True)
    first, second = st.columns(2)
    if first.button("Mark reviewed", key=f"review_memo_{state_suffix}", disabled=status in {"reviewed", "rejected"} or generated.memo["response"]["status"] == "abstained"):
        st.session_state[state_key] = set_review_state(generated, package.evidence, "reviewed")
        st.rerun()
    if second.button("Reject draft", key=f"reject_memo_{state_suffix}", disabled=status == "rejected"):
        st.session_state[state_key] = set_review_state(generated, package.evidence, "rejected")
        st.rerun()
    st.download_button("Download sourcing memo ZIP", generated.zip_bytes, generated.filename, "application/zip", key=f"download_memo_{state_suffix}", width="stretch")
