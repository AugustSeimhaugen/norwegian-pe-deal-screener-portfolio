"""Generation, provenance, review, rendering, and export for Phase 3D memos."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from html import escape
import hashlib
import io
import inspect
import json
import uuid
import zipfile

from src.evidence_package import GeneratedPackage, canonical_json, validate_evidence
from src.memo_models import (
    MAX_ATTEMPT_COST_USD, MAX_INPUT_TOKENS, MEMO_CATEGORICAL_VERSION,
    MEMO_ENVELOPE_VERSION, MEMO_FIXED_ORDER_VERSION, MEMO_HTML_VERSION,
    MEMO_OBSERVATION_VERSION, MEMO_QUESTION_VERSION, MEMO_VALIDATOR_VERSION,
    MemoPricing, MemoProvider, MemoSettings, ProviderResult, memo_response_schema,
    serialize_model_payload,
)
from src.memo_projection import DEVELOPER_PROMPT, build_fact_catalogue
from src.memo_rules import (
    build_categorical_implications, build_eligible_observations,
    build_eligible_questions, build_fixed_order_selection,
)
from src.memo_validation import (
    MemoValidationError, sanitise_rejected_response, sanitised_validation_failure,
    validate_memo_catalogues, validate_memo_response,
)


class MemoGenerationError(RuntimeError):
    def __init__(self, message: str, attempt: dict | None = None):
        super().__init__(message)
        self.attempt = attempt or {}


@dataclass(frozen=True)
class GeneratedMemo:
    filename: str
    zip_bytes: bytes
    memo: dict
    html: str


def estimate_input_tokens(projection: dict, response_schema: dict | None = None) -> int:
    # Conservative tokenizer-free estimate for JSON and English/Norwegian text,
    # including prompt/schema overhead and a fixed safety margin.
    schema = response_schema or memo_response_schema(projection["payload"]["mode"])
    request = serialize_model_payload(projection["payload"]).encode("utf-8") + DEVELOPER_PROMPT.encode() + canonical_json(schema)
    return (len(request) + 1) // 2 + 512


def estimate_cost(input_tokens: int, output_tokens: int, pricing: MemoPricing) -> float:
    return input_tokens * pricing.input_usd_per_million / 1_000_000 + output_tokens * pricing.output_usd_per_million / 1_000_000


def preflight(evidence: dict, settings: MemoSettings, pricing: MemoPricing) -> dict:
    validate_evidence(evidence)
    if pricing.model != settings.model:
        raise MemoGenerationError("Pricing does not match the selected model.")
    projection = build_fact_catalogue(evidence)
    validate_memo_catalogues(projection["payload"])
    if not projection["payload"]["eligible_observation_ids"]:
        raise MemoGenerationError("No eligible observations are available; use the deterministic evidence brief.")
    response_schema = memo_response_schema(
        projection["payload"]["mode"],
        projection["payload"]["eligible_observation_ids"],
        [item["question_id"] for item in projection["payload"]["eligible_questions"]],
    )
    tokens = estimate_input_tokens(projection, response_schema)
    cost = estimate_cost(tokens, settings.max_output_tokens, pricing)
    if tokens > MAX_INPUT_TOKENS:
        raise MemoGenerationError("The memo payload exceeds the approved input-token limit.")
    if cost > MAX_ATTEMPT_COST_USD:
        raise MemoGenerationError("The estimated attempt cost exceeds the approved US$0.50 limit.")
    return {"projection": projection, "response_schema": response_schema, "estimated_input_tokens": tokens, "estimated_max_cost_usd": round(cost, 6)}


def _usage(result: ProviderResult, pricing: MemoPricing) -> dict:
    if result.usage is None:
        return {"available": False, "input_tokens": None, "cached_input_tokens": None, "output_tokens": None, "reasoning_tokens": None, "estimated_charge_usd": None}
    value = asdict(result.usage)
    charge = None
    if result.usage.input_tokens is not None and result.usage.output_tokens is not None:
        charge = estimate_cost(result.usage.input_tokens, result.usage.output_tokens, pricing)
    return {"available": True, **value, "estimated_charge_usd": None if charge is None else round(charge, 6)}


def _content_hash(memo: dict) -> str:
    content = deepcopy(memo)
    content.pop("review", None)
    content.get("generation", {}).pop("memo_content_hash", None)
    return hashlib.sha256(canonical_json(content)).hexdigest()


def _assemble_memo(
    evidence_package: GeneratedPackage,
    projection: dict,
    response: dict,
    generation: dict,
    *,
    selection_method: str,
    baseline: dict | None = None,
    created_at: datetime | None = None,
    memo_id: str | None = None,
) -> GeneratedMemo:
    evidence = evidence_package.evidence
    payload = projection["payload"]
    facts = payload["facts"]
    observations_by_id = {item["observation_id"]: item for item in payload["eligible_observations"]}
    questions_by_id = {item["question_id"]: item for item in payload["eligible_questions"]}
    selected = [observations_by_id[value] for value in response["observation_ids"]]
    selected_executive = [item for item in selected if item["canonical_section"] == "executive"]
    selected_financial = [item for item in selected if item["canonical_section"] == "financial"]
    selected_questions = [questions_by_id[value] for value in response["follow_up_question_ids"]]
    cited_ids = {value for item in selected_executive + selected_financial for value in item["fact_ids"]}
    cited_ids |= {value for item in selected_questions for value in item["basis_fact_ids"]}
    coverage = evidence["selection"].get("financial_coverage")
    historical = bool(coverage and coverage.get("historical"))
    deterministic = {
        "identity": [fact for fact in facts if fact["kind"] in {"identity", "registry_context", "evidence_freshness"}],
        "mode": {
            "value": payload["mode"],
            "statement": "Registry-only memo mode; financial performance observations are withheld." if payload["mode"] == "registry_only" else "Financial memo mode using the selected eligible annual period.",
        },
        "coverage_and_required_disclosures": [fact for fact in facts if fact["kind"] in {"selection", "nonannual_period", "coverage", "evidence_gap", "registry_signals", "registry_assessment", "financial_assessment", "guardrail", "warning"}],
        "rule_triggered_items": [
            {
                "rule_id": item["rule_id"], "kind": item["kind"], "text": item["text"],
                "evidence_references": item["evidence_references"],
                "historical": historical and not str(item["rule_id"]).startswith("registry."),
            }
            for item in evidence["observations"]
        ],
        "categorical_implications": payload["categorical_implications"],
    }
    mandatory_ids = set(payload["mandatory_disclosure_fact_ids"])
    mandatory = [fact for fact in facts if fact["fact_id"] in mandatory_ids]
    if {fact["fact_id"] for fact in mandatory} != mandatory_ids:
        raise MemoGenerationError("Mandatory memo disclosures do not resolve to the frozen projection.")
    now = (created_at or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    memo = {
        "schema_version": MEMO_ENVELOPE_VERSION, "memo_id": memo_id or str(uuid.uuid4()), "created_at": now,
        "language": "en", "mode": payload["mode"], "selection_method": selection_method,
        "evidence": {"package_id": evidence["manifest"]["package_id"], "schema_version": evidence["manifest"]["schema_version"], "checksum": evidence["manifest"]["checksum"]["value"], "assessment_date": evidence["manifest"]["assessment_date"]},
        "projection": {key: projection[key] for key in ("projection_version", "prompt_version", "prompt_hash", "payload_hash")},
        "response": response,
        "placement_policy": payload["placement_policy"],
        "selected_executive_observations": selected_executive,
        "selected_financial_observations": selected_financial,
        "selected_questions": selected_questions,
        "observation_catalogue": {"version": MEMO_OBSERVATION_VERSION, "catalogue_hash": payload["observation_catalogue_hash"], "eligible_set_hash": payload["eligible_observation_set_hash"]},
        "question_catalogue": {"version": MEMO_QUESTION_VERSION, "catalogue_hash": payload["question_catalogue_hash"], "eligible_set_hash": payload["eligible_question_set_hash"]},
        "categorical_implication_policy": {"version": MEMO_CATEGORICAL_VERSION, "policy_hash": payload["categorical_implication_policy_hash"]},
        "fixed_order_baseline": baseline,
        "application_rendered": deterministic,
        "cited_facts": [fact for fact in facts if fact["fact_id"] in cited_ids],
        "mandatory_disclosures": {"fact_ids": payload["mandatory_disclosure_fact_ids"], "facts": mandatory},
        "generation": generation,
        "validation": {"structurally_valid": True, "all_visible_content_application_owned": True, "selection_quality_requires_human_review": True},
        "review": {"status": "unreviewed", "reviewed_at": None, "reviewed_by": None, "content_hash": None},
    }
    memo["generation"]["memo_content_hash"] = None
    digest = _content_hash(memo)
    memo["generation"]["memo_content_hash"] = digest
    memo["review"]["content_hash"] = digest
    return package_memo(memo, evidence)


def generate_memo(evidence_package: GeneratedPackage, provider: MemoProvider, settings: MemoSettings, pricing: MemoPricing, *, created_at: datetime | None = None, memo_id: str | None = None) -> GeneratedMemo:
    evidence = evidence_package.evidence
    gate = preflight(evidence, settings, pricing)
    projection = gate["projection"]
    response_schema = gate["response_schema"]
    result = provider.generate(projection["payload"], response_schema, settings)
    attempt = {
        "provider": provider.provider_id, "outcome": result.outcome,
        "requested_model": result.requested_model, "returned_model": result.returned_model,
        "provider_request_id": result.provider_request_id, "provider_fingerprint": result.provider_fingerprint,
        "error_code": result.error_code, "latency_ms": result.latency_ms, "usage": _usage(result, pricing),
        "payload_hash": projection["payload_hash"],
        "response_schema_hash": hashlib.sha256(canonical_json(response_schema)).hexdigest(),
        "preflight_input_tokens": gate["estimated_input_tokens"],
        "preflight_max_cost_usd": gate["estimated_max_cost_usd"],
    }
    if result.outcome != "completed" or result.content is None:
        raise MemoGenerationError(f"Memo generation did not complete ({result.outcome}).", attempt)
    try:
        response = validate_memo_response(result.content, projection["payload"])
    except MemoValidationError as error:
        attempt["outcome"] = "validation_failure"
        attempt["validation_failure"] = sanitised_validation_failure(error)
        attempt["rejected_response_summary"] = sanitise_rejected_response(result.content)
        raise MemoGenerationError("The provider response failed memo validation.", attempt) from error
    generation = {
        **attempt, "settings": asdict(settings), "pricing": asdict(pricing),
        "preflight_input_tokens": gate["estimated_input_tokens"], "preflight_max_cost_usd": gate["estimated_max_cost_usd"],
        "validator_version": MEMO_VALIDATOR_VERSION, "renderer_version": MEMO_HTML_VERSION,
        "response_schema_hash": hashlib.sha256(canonical_json(response_schema)).hexdigest(),
        "projection_code_hash": hashlib.sha256(inspect.getsource(build_fact_catalogue).encode()).hexdigest(),
        "observation_catalogue_code_hash": hashlib.sha256(inspect.getsource(build_eligible_observations).encode()).hexdigest(),
        "question_catalogue_code_hash": hashlib.sha256(inspect.getsource(build_eligible_questions).encode()).hexdigest(),
        "categorical_implication_code_hash": hashlib.sha256(inspect.getsource(build_categorical_implications).encode()).hexdigest(),
        "validator_code_hash": hashlib.sha256(inspect.getsource(validate_memo_response).encode()).hexdigest(),
        "renderer_code_hash": hashlib.sha256(inspect.getsource(render_memo_html).encode()).hexdigest(),
    }
    baseline = build_fixed_order_selection(projection["payload"])
    return _assemble_memo(evidence_package, projection, response, generation, selection_method="llm", baseline={"version": MEMO_FIXED_ORDER_VERSION, "policy_hash": baseline["policy_hash"]}, created_at=created_at, memo_id=memo_id)


def generate_fixed_order_memo(evidence_package: GeneratedPackage, *, created_at: datetime | None = None, memo_id: str | None = None) -> GeneratedMemo:
    """Render the frozen deterministic baseline without a provider call."""
    evidence = evidence_package.evidence
    validate_evidence(evidence)
    projection = build_fact_catalogue(evidence)
    validate_memo_catalogues(projection["payload"])
    if not projection["payload"]["eligible_observation_ids"]:
        raise MemoGenerationError("No eligible observations are available; use the deterministic evidence brief.")
    baseline = build_fixed_order_selection(projection["payload"])
    response = validate_memo_response(baseline["response"], projection["payload"])
    generation = {
        "provider": None, "outcome": "deterministic", "requested_model": None, "returned_model": None,
        "provider_request_id": None, "provider_fingerprint": None, "error_code": None, "latency_ms": 0,
        "usage": {"available": False, "input_tokens": None, "cached_input_tokens": None, "output_tokens": None, "reasoning_tokens": None, "estimated_charge_usd": None},
        "validator_version": MEMO_VALIDATOR_VERSION, "renderer_version": MEMO_HTML_VERSION,
        "projection_code_hash": hashlib.sha256(inspect.getsource(build_fact_catalogue).encode()).hexdigest(),
        "observation_catalogue_code_hash": hashlib.sha256(inspect.getsource(build_eligible_observations).encode()).hexdigest(),
        "question_catalogue_code_hash": hashlib.sha256(inspect.getsource(build_eligible_questions).encode()).hexdigest(),
        "fixed_order_policy_hash": baseline["policy_hash"],
        "validator_code_hash": hashlib.sha256(inspect.getsource(validate_memo_response).encode()).hexdigest(),
        "renderer_code_hash": hashlib.sha256(inspect.getsource(render_memo_html).encode()).hexdigest(),
    }
    identity = {"version": MEMO_FIXED_ORDER_VERSION, "policy_hash": baseline["policy_hash"], "policy": baseline["policy"]}
    return _assemble_memo(evidence_package, projection, response, generation, selection_method="fixed_order", baseline=identity, created_at=created_at, memo_id=memo_id)


def set_review_state(generated: GeneratedMemo, evidence: dict, status: str, *, reviewed_at: datetime | None = None) -> GeneratedMemo:
    if status not in {"reviewed", "rejected"}:
        raise ValueError("Review status must be reviewed or rejected.")
    validate_evidence(evidence)
    memo = deepcopy(generated.memo)
    evidence_identity = memo.get("evidence", {})
    manifest = evidence["manifest"]
    if evidence_identity.get("package_id") != manifest.get("package_id") or evidence_identity.get("checksum") != manifest["checksum"].get("value"):
        raise ValueError("The supplied evidence package does not match this memo.")
    if _content_hash(memo) != memo["generation"]["memo_content_hash"]:
        raise ValueError("Memo content changed after generation.")
    if status == "reviewed" and memo["review"]["status"] == "rejected":
        raise ValueError("A rejected draft cannot be marked reviewed.")
    if status == "reviewed" and memo["response"]["status"] == "abstained":
        raise ValueError("An abstained result cannot be marked reviewed.")
    now = (reviewed_at or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    memo["review"] = {"status": status, "reviewed_at": now, "reviewed_by": "local user", "content_hash": memo["generation"]["memo_content_hash"]}
    return package_memo(memo, evidence)


def render_memo_html(memo: dict) -> str:
    facts = {fact["fact_id"]: fact for fact in memo["cited_facts"]}

    def factual(ids):
        return "".join(f"<li><strong>{escape(fid)}</strong>: {escape(str(facts[fid]['statement']))}<br><small>{escape(', '.join(facts[fid]['source_refs']))}</small></li>" for fid in ids)

    def observations(items):
        return "".join(
            f"<article><p><strong>{escape(item['statement'])}</strong></p><p>{escape(item['interpretation'])}</p><details><summary>Factual support</summary><ul>{factual(item['fact_ids'])}</ul><small>{escape(', '.join(item['source_refs']))}</small></details></article>"
            for item in items
        ) or "<p>None.</p>"

    def optional_observations(title, items):
        return f"<h2>{title}</h2>{observations(items)}" if items else ""

    def questions(items):
        return "".join(
            f"<article><p>{escape(item['question'])}</p><details><summary>Factual support</summary><ul>{factual(item['basis_fact_ids'])}</ul><small>{escape(', '.join(item['source_refs']))}</small></details></article>"
            for item in items
        ) or "<p>None.</p>"

    response = memo["response"]
    application = memo["application_rendered"]

    def application_facts(items):
        return "".join(f"<li>{escape(str(item['statement']))}<br><small>{escape(', '.join(item['source_refs']))}</small></li>" for item in items) or "<li>None.</li>"

    def rule_items(items, kind):
        selected = [item for item in items if item["kind"] == kind]
        return "".join(
            f"<li>{'<strong>Historical: </strong>' if item['historical'] else ''}{escape(item['text'])}<br><small>{escape(item['rule_id'])} · {escape(', '.join(item['evidence_references']))}</small></li>"
            for item in selected
        ) or "<li>None.</li>"

    disclosure_html = "".join(f"<li>{escape(str(fact['statement']))}</li>" for fact in memo["mandatory_disclosures"]["facts"])
    abstention = "" if response["status"] == "draft" else f"<p>The model abstained: {escape(str(response['abstention_reason']).replace('_', ' '))}. Use the deterministic evidence brief.</p>"
    if memo["selection_method"] == "llm":
        label = {"unreviewed": "Unreviewed AI-selected draft", "reviewed": "Reviewed AI-selected draft", "rejected": "Rejected AI-selected draft"}[memo["review"]["status"]]
        method = "AI-selected ordering"
    else:
        label = {"unreviewed": "Unreviewed deterministic baseline", "reviewed": "Reviewed deterministic baseline", "rejected": "Rejected deterministic baseline"}[memo["review"]["status"]]
        method = "Deterministic fixed-order baseline"
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Sourcing memo</title><style>body{{font:15px/1.5 system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;color:#17202a}}h1,h2{{color:#17365d}}.status{{border:2px solid #8a5a00;padding:.7rem;font-weight:bold}}article{{margin:1rem 0}}small{{color:#555}}</style></head><body><h1>Sourcing memo</h1><p class="status">{escape(label)}</p><p><strong>{escape(method)}</strong></p><p>Memo {escape(memo['memo_id'])} · evidence package {escape(memo['evidence']['package_id'])} · checksum {escape(memo['evidence']['checksum'])} · evidence assessed {escape(memo['evidence']['assessment_date'])} · generated {escape(memo['created_at'])}</p><h2>Identity and evidence</h2><ul>{application_facts(application['identity'])}</ul><h2>Memo mode</h2><p><strong>{escape(application['mode']['value'])}</strong>: {escape(application['mode']['statement'])}</p><h2>Coverage, warnings, and gaps</h2><ul>{application_facts(application['coverage_and_required_disclosures'])}</ul><h2>Categorical coverage and status implications</h2><ul>{application_facts(application['categorical_implications'])}</ul><h2>Rule-triggered observations</h2><ul>{rule_items(application['rule_triggered_items'], 'observation')}</ul><h2>Rule-triggered follow-up questions</h2><ul>{rule_items(application['rule_triggered_items'], 'question')}</ul>{abstention}{optional_observations("Selected executive observations", memo["selected_executive_observations"])}{optional_observations("Selected financial observations", memo["selected_financial_observations"])}{("<h2>Priority follow-up questions</h2>" + questions(memo["selected_questions"])) if memo["selected_questions"] else ""}<h2>Mandatory coverage and limitations</h2><ul>{disclosure_html}</ul><p>This draft is a screening aid. Human review does not verify source accuracy or constitute investment approval.</p></body></html>'''


def package_memo(memo: dict, evidence: dict) -> GeneratedMemo:
    html = render_memo_html(memo)
    filename = f"sourcing-memo-{evidence['company']['org_number']}-{memo['memo_id']}.zip"
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("memo.html", html.encode())
        archive.writestr("memo.json", canonical_json(memo))
        archive.writestr("evidence.json", canonical_json(evidence))
    return GeneratedMemo(filename, output.getvalue(), memo, html)
