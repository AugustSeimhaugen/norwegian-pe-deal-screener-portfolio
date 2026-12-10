"""Application-owned validation for Phase 3D ID-only memo selections."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping

from src.evidence_package import canonical_json
from src.memo_models import MEMO_RESPONSE_VERSION
from src.memo_rules import PLACEMENT_POLICY, placement_identity


class MemoValidationError(ValueError):
    pass


_TOP_KEYS = {
    "schema_version", "status", "abstention_reason",
    "observation_ids", "follow_up_question_ids",
}
_ID_FIELDS = ("observation_ids", "follow_up_question_ids")


def _hash(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def validate_memo_catalogues(payload: Mapping) -> None:
    """Validate frozen catalogue structure, references, sections, hashes, and disclosures."""
    facts = payload.get("facts")
    if not isinstance(facts, list) or any(not isinstance(item, Mapping) for item in facts):
        raise MemoValidationError("Invalid fact catalogue.")
    fact_ids = [item.get("fact_id") for item in facts]
    if any(not isinstance(value, str) for value in fact_ids) or len(fact_ids) != len(set(fact_ids)):
        raise MemoValidationError("Fact catalogue IDs must be unique strings.")
    fact_set = set(fact_ids)
    implications = payload.get("categorical_implications")
    if not isinstance(implications, list) or any(not isinstance(item, Mapping) for item in implications):
        raise MemoValidationError("Invalid categorical implication catalogue.")
    implication_ids = {item.get("implication_id") for item in implications}
    if None in implication_ids or len(implication_ids) != len(implications):
        raise MemoValidationError("Categorical implication IDs must be unique strings.")

    observations = payload.get("eligible_observations")
    if not isinstance(observations, list) or any(not isinstance(item, Mapping) for item in observations):
        raise MemoValidationError("Invalid observation catalogue.")
    observation_ids = []
    expected_keys = {
        "observation_id", "rule_id", "canonical_section", "statement", "interpretation",
        "fact_ids", "source_refs", "context", "required_disclosure_ids",
    }
    for item in observations:
        if set(item) != expected_keys:
            raise MemoValidationError("Malformed observation candidate.")
        observation_id = item["observation_id"]
        section = item["canonical_section"]
        if not isinstance(observation_id, str) or not isinstance(item["rule_id"], str):
            raise MemoValidationError("Observation identifiers must be strings.")
        if not isinstance(section, str) or section not in {"executive", "financial"} or PLACEMENT_POLICY.get(item["rule_id"]) != section:
            raise MemoValidationError("Observation candidate has invalid canonical section.")
        if not isinstance(item["statement"], str) or not item["statement"] or not isinstance(item["interpretation"], str) or not item["interpretation"]:
            raise MemoValidationError("Observation wording must be application-authored text.")
        ids = item["fact_ids"]
        if not isinstance(ids, list) or not ids or len(ids) != len(set(ids)) or not set(ids) <= fact_set:
            raise MemoValidationError("Observation candidate has invalid fact references.")
        if not isinstance(item["source_refs"], list) or not item["source_refs"] or any(not isinstance(value, str) for value in item["source_refs"]):
            raise MemoValidationError("Observation candidate has invalid source references.")
        if not isinstance(item["context"], Mapping):
            raise MemoValidationError("Observation candidate has invalid context.")
        dependencies = item["required_disclosure_ids"]
        if not isinstance(dependencies, list) or len(dependencies) != len(set(dependencies)) or not set(dependencies) <= implication_ids:
            raise MemoValidationError("Observation candidate has invalid disclosure dependencies.")
        observation_ids.append(observation_id)
    if len(observation_ids) != len(set(observation_ids)):
        raise MemoValidationError("Observation candidate IDs must be unique.")
    identities = [{key: value for key, value in item.items() if key != "observation_id"} for item in observations]
    if len({_hash(item) for item in identities}) != len(identities) or len({item["rule_id"] for item in observations}) != len(observations):
        raise MemoValidationError("Observation catalogue contains duplicate bound instances or aliases.")
    if payload.get("eligible_observation_ids") != observation_ids:
        raise MemoValidationError("Observation index does not match the catalogue.")
    if payload.get("placement_policy") != placement_identity():
        raise MemoValidationError("Invalid canonical placement policy.")
    observation_body = {
        "version": payload.get("observation_catalogue_version"),
        "catalogue_hash": payload.get("observation_catalogue_hash"),
        "candidates": observations,
    }
    if payload.get("eligible_observation_set_hash") != _hash(observation_body):
        raise MemoValidationError("Observation eligible-set hash does not match the catalogue.")

    questions = payload.get("eligible_questions")
    if not isinstance(questions, list) or any(not isinstance(item, Mapping) for item in questions):
        raise MemoValidationError("Invalid question catalogue.")
    question_ids = []
    for item in questions:
        if set(item) != {"question_id", "rule_id", "question", "basis_fact_ids", "source_refs", "context"}:
            raise MemoValidationError("Malformed question candidate.")
        if not all(isinstance(item[key], str) and item[key] for key in ("question_id", "rule_id", "question")):
            raise MemoValidationError("Question identifiers and wording must be application-authored text.")
        if not isinstance(item["basis_fact_ids"], list) or not item["basis_fact_ids"] or not set(item["basis_fact_ids"]) <= fact_set:
            raise MemoValidationError("Question candidate has invalid fact references.")
        if not isinstance(item["source_refs"], list) or not item["source_refs"] or any(not isinstance(value, str) for value in item["source_refs"]):
            raise MemoValidationError("Question candidate has invalid source references.")
        if not isinstance(item["context"], Mapping):
            raise MemoValidationError("Question candidate has invalid context.")
        question_ids.append(item["question_id"])
    if len(question_ids) != len(set(question_ids)):
        raise MemoValidationError("Question candidate IDs must be unique.")
    question_body = {
        "version": payload.get("question_catalogue_version"),
        "catalogue_hash": payload.get("question_catalogue_hash"),
        "candidates": questions,
    }
    if payload.get("eligible_question_set_hash") != _hash(question_body):
        raise MemoValidationError("Question eligible-set hash does not match the catalogue.")
    mandatory = payload.get("mandatory_disclosure_fact_ids")
    if not isinstance(mandatory, list) or len(mandatory) != len(set(mandatory)) or not set(mandatory) <= fact_set:
        raise MemoValidationError("Mandatory disclosure IDs do not resolve to the fact catalogue.")
    if payload.get("mode") == "registry_only" and any(item["canonical_section"] == "financial" for item in observations):
        raise MemoValidationError("Registry-only projection exposes financial observations.")


def _id_array(value: object, label: str, maximum: int) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum or any(not isinstance(item, str) for item in value):
        raise MemoValidationError(f"{label} must be an array of at most {maximum} string IDs.")
    if len(value) != len(set(value)):
        raise MemoValidationError(f"{label} contains duplicate IDs.")
    return value


def validate_memo_response(response: object, catalogue: Mapping) -> dict:
    validate_memo_catalogues(catalogue)
    if not isinstance(response, Mapping) or set(response) != _TOP_KEYS:
        raise MemoValidationError("Memo response has invalid ID-only top-level structure.")
    if response["schema_version"] != MEMO_RESPONSE_VERSION:
        raise MemoValidationError("Unsupported memo response version.")
    status = response["status"]
    if not isinstance(status, str) or status not in {"draft", "abstained"}:
        raise MemoValidationError("Invalid memo response status.")
    observations = _id_array(response["observation_ids"], "observation_ids", 6)
    questions = _id_array(response["follow_up_question_ids"], "follow_up_question_ids", 5)
    eligible = set(catalogue["eligible_observation_ids"])
    eligible_questions = {item["question_id"] for item in catalogue["eligible_questions"]}
    if not set(observations) <= eligible:
        raise MemoValidationError("Observation selection contains an ineligible or foreign ID.")
    if not set(questions) <= eligible_questions:
        raise MemoValidationError("Question selection contains an ineligible or foreign ID.")
    reason = response["abstention_reason"]
    if reason is not None and not isinstance(reason, str):
        raise MemoValidationError("Invalid memo abstention reason.")
    if status == "abstained":
        if not isinstance(reason, str) or reason not in {"insufficient_evidence", "cannot_ground_response"} or observations or questions:
            raise MemoValidationError("Abstention reason and empty selection arrays are required for abstention.")
    elif reason is not None or not 1 <= len(observations) <= min(6, len(eligible)):
        raise MemoValidationError("A draft requires an eligible observation selection and no abstention reason.")
    return dict(response)


def sanitised_validation_failure(error: MemoValidationError) -> dict:
    reason = str(error)
    if len(reason) > 240 or any(ord(char) < 32 and char not in "\t\n" for char in reason):
        reason = "Memo response failed deterministic validation."
    code = re.sub(r"[^a-z0-9]+", "_", reason.lower()).strip("_")[:96]
    return {"code": code or "memo_validation_failure", "reason": reason}


def sanitise_rejected_response(response: object) -> dict:
    """Summarise malformed ID-only output without retaining unsafe values."""
    try:
        if not isinstance(response, Mapping):
            return {"top_level_type": type(response).__name__}
        summary = {
            "top_level_type": "object",
            "known_keys_present": sorted(key for key in response if isinstance(key, str) and key in _TOP_KEYS),
            "additional_property_count": sum(1 for key in response if not isinstance(key, str) or key not in _TOP_KEYS),
        }
        schema_version = response.get("schema_version")
        if isinstance(schema_version, str) and schema_version == MEMO_RESPONSE_VERSION:
            summary["schema_version"] = MEMO_RESPONSE_VERSION
        status = response.get("status")
        if isinstance(status, str) and status in {"draft", "abstained"}:
            summary["status"] = status
        reason = response.get("abstention_reason")
        if reason is None or (isinstance(reason, str) and reason in {"insufficient_evidence", "cannot_ground_response"}):
            summary["abstention_reason"] = reason
        for field in _ID_FIELDS:
            value = response.get(field)
            summary[field] = {
                "type": "array" if isinstance(value, list) else type(value).__name__,
                "count": len(value) if isinstance(value, list) else None,
                "safe_ids": [item for item in value[:6] if isinstance(item, str) and re.fullmatch(r"[OQ][0-9]{3}-[a-f0-9]{12}", item)] if isinstance(value, list) else [],
            }
        return summary
    except Exception:
        # Diagnostics must never replace the deterministic validation failure.
        return {"top_level_type": type(response).__name__, "summary_unavailable": True}

