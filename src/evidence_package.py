"""Deterministic, offline single-company sourcing evidence packages."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from html import escape
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sqlite3
import subprocess
from typing import Mapping
from urllib.parse import urlparse
import uuid
import zipfile

from src.config import DATABASE_PATH
from src.database import COMPANY_COLUMNS, FINANCIAL_COLUMNS, COUNTY_NAMES, connect
from src.financial_metrics import Metric, number, record_coverage, record_metrics, revenue_growth
from src.financial_policy import account_order_key, parse_date, period_days, period_kind
from src.financial_score_policy import CANONICAL_FINANCIAL_V1
from src.financial_scoring import assess_financials
from src.peer_comparison import annual_periods
from src.scoring import (
    AGE_MAX_POINTS, COMPANY_TYPE_MAX_POINTS, DEFAULT_KNOWN_LEGAL_FORM_SCORE,
    DEFAULT_NACE_ATTRACTIVENESS_SCORES, DISTRESS_SCORE_CAP, INDUSTRY_MAX_POINTS,
    LEGAL_FORM_SCORES, NEUTRAL_INDUSTRY_SCORE, OPERATIONAL_MAX_POINTS,
    STATUS_MAX_POINTS, calculate_registry_score,
)


SCHEMA_VERSION = "company-evidence-v1"
SERIALIZATION_PROFILE = "python-json-v1"
METRIC_VERSION = "package-metrics-v1"
SELECTION_VERSION = "annual-selection-v1"
REGISTRY_RULE_VERSION = "registry-score-evidence-v1"
PRESENTATION_VERSION = "evidence-html-v1"
SCOPE_LABELS = {"SELSKAP": "Standalone", "KONSERN": "Consolidated"}
MONETARY_FIELDS = ("revenue", "operating_profit", "annual_result", "total_assets", "equity", "total_debt")
RECORD_FIELDS = (
    "org_number", "period_start", "period_end", "account_type", "currency",
    *MONETARY_FIELDS, "source_record_id", "source", "retrieved_at",
)


class EvidencePackageError(RuntimeError):
    """An actionable evidence capture or generation failure."""


@dataclass(frozen=True)
class FrozenSnapshot:
    company: dict
    metadata: dict
    financial_records: tuple[dict, ...]
    county_was_derived: bool = False


@dataclass(frozen=True)
class GeneratedPackage:
    filename: str
    zip_bytes: bytes
    evidence: dict
    html: str


def _table_columns(connection: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in connection.execute(f"PRAGMA table_info({table})")}


def capture_snapshot(org_number: str, db_path: str | Path = DATABASE_PATH) -> FrozenSnapshot:
    """Read registry, metadata and accounts in one explicit read-only transaction."""

    try:
        connection = connect(db_path, read_only=True)
    except sqlite3.Error as error:
        raise EvidencePackageError(
            "The local database could not be opened read-only. Import or repair it before generating a package."
        ) from error
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("BEGIN")
        required = {
            "companies": set(COMPANY_COLUMNS),
            "financials": set(FINANCIAL_COLUMNS),
            "metadata": {"key", "value"},
        }
        for table, columns in required.items():
            if not columns.issubset(_table_columns(connection, table)):
                raise EvidencePackageError(
                    f"The local {table} table is missing or incompatible. Open the app normally to run database setup before generating a package."
                )
        row = connection.execute(
            f"SELECT {', '.join(COMPANY_COLUMNS)} FROM companies WHERE org_number = ?",
            (str(org_number),),
        ).fetchone()
        if row is None:
            raise EvidencePackageError(f"Company {org_number} is not present in the local registry database.")
        metadata = {
            str(item["key"]): item["value"]
            for item in connection.execute("SELECT key, value FROM metadata ORDER BY key")
        }
        financial_columns = tuple(field for field in FINANCIAL_COLUMNS if field != "raw_json")
        rows = connection.execute(
            f"SELECT {', '.join(financial_columns)} FROM financials WHERE org_number = ?",
            (str(org_number),),
        ).fetchall()
        company = dict(row)
        county_was_derived = False
        if not company.get("county_number") and company.get("municipality_number"):
            company["county_number"] = str(company["municipality_number"])[:2]
        if not company.get("county"):
            company["county"] = COUNTY_NAMES.get(str(company.get("county_number") or ""))
            county_was_derived = company["county"] is not None
        snapshot = FrozenSnapshot(
            company, metadata, tuple(dict(item) for item in rows), county_was_derived
        )
        connection.commit()
        return snapshot
    except sqlite3.Error as error:
        connection.rollback()
        raise EvidencePackageError(
            "The evidence snapshot could not be read. Verify the local database schema and try again."
        ) from error
    finally:
        connection.close()


def available_scopes(snapshot: FrozenSnapshot) -> list[str]:
    rows = snapshot.financial_records
    annual = [scope for scope in CANONICAL_FINANCIAL_V1.scope_preference if annual_periods(rows, scope)]
    observed = [scope for scope in CANONICAL_FINANCIAL_V1.scope_preference if any(r.get("account_type") == scope for r in rows)]
    return annual or observed


def preview_selection(snapshot: FrozenSnapshot, requested_scope: str | None) -> dict:
    if requested_scope is not None and requested_scope not in CANONICAL_FINANCIAL_V1.scope_preference:
        raise ValueError("Choose SELSKAP or KONSERN accounts.")
    histories = {scope: annual_periods(snapshot.financial_records, scope) for scope in CANONICAL_FINANCIAL_V1.scope_preference}
    scope = requested_scope or next((item for item in CANONICAL_FINANCIAL_V1.scope_preference if histories[item]), None)
    if scope is None:
        scope = next((item for item in CANONICAL_FINANCIAL_V1.scope_preference if any(r.get("account_type") == item for r in snapshot.financial_records)), None)
    history = histories.get(scope or "", {})
    current = history[max(history)] if history else None
    return {
        "requested_scope": requested_scope,
        "resolved_scope": scope,
        "selected_period": None if current is None else {
            "period_start": current.get("period_start"), "period_end": current.get("period_end"),
            "account_type": current.get("account_type"),
        },
    }


def _require_string_keys(value: object, path: str = "$") -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"Object key at {path} must be a string.")
            _require_string_keys(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _require_string_keys(item, f"{path}[{index}]")


def canonical_json(value: object) -> bytes:
    _require_string_keys(value)
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")


def evidence_checksum(evidence: Mapping) -> str:
    payload = deepcopy(dict(evidence))
    payload["manifest"].pop("checksum", None)
    return hashlib.sha256(canonical_json(payload)).hexdigest()


def verify_checksum(evidence: Mapping) -> bool:
    checksum = evidence.get("manifest", {}).get("checksum", {})
    return checksum.get("algorithm") == "sha256" and checksum.get("value") == evidence_checksum(evidence)


def _mapping(value: object, path: str) -> Mapping:
    if not isinstance(value, Mapping):
        raise ValueError(f"{path} must be an object.")
    return value


def _required(value: Mapping, fields: set[str], path: str) -> None:
    missing = fields - set(value)
    if missing:
        raise ValueError(f"{path} is missing required field(s): {', '.join(sorted(missing))}.")


def _string(value: object, path: str, *, nullable: bool = False) -> None:
    if value is None and nullable:
        return
    if not isinstance(value, str):
        suffix = " or null" if nullable else ""
        raise ValueError(f"{path} must be a string{suffix}.")


def _nonempty_string(value: object, path: str) -> None:
    _string(value, path)
    if not value.strip():
        raise ValueError(f"{path} cannot be empty.")


def _optional_finite_number(value: object, path: str) -> None:
    if value is not None and (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        raise ValueError(f"{path} must be a finite number or null.")


def _list(value: object, path: str) -> list:
    if not isinstance(value, list):
        raise ValueError(f"{path} must be an array.")
    return value


def _resolve_pointer(document: Mapping, pointer: str) -> object:
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise ValueError(f"Invalid evidence reference: {pointer!r}.")
    current: object = document
    for raw_part in pointer[1:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            raise ValueError(f"Evidence reference does not resolve: {pointer}.")
    return current


def validate_evidence(evidence: Mapping) -> None:
    _require_string_keys(evidence)
    root = _mapping(evidence, "evidence")
    required_top = {
        "manifest", "company", "selection", "financial_records", "metrics",
        "assessments", "observations", "limitations", "exclusions",
    }
    if set(root) != required_top:
        raise ValueError("Evidence does not match the company-evidence-v1 top-level schema.")

    manifest = _mapping(root["manifest"], "manifest")
    _required(manifest, {
        "schema_version", "package_id", "generated_at", "assessment_date",
        "application_build", "calculation_versions", "presentation_version",
        "serialization_profile", "checksum",
    }, "manifest")
    for field in ("schema_version", "package_id", "generated_at", "assessment_date", "presentation_version", "serialization_profile"):
        _string(manifest[field], f"manifest.{field}")
    if manifest["schema_version"] != SCHEMA_VERSION or manifest["serialization_profile"] != SERIALIZATION_PROFILE:
        raise ValueError("Unsupported evidence schema or serialization profile.")
    application_build = _mapping(manifest["application_build"], "manifest.application_build")
    _required(application_build, {"revision", "working_tree_clean", "reproducibility_status"}, "manifest.application_build")
    _string(application_build["revision"], "manifest.application_build.revision", nullable=True)
    if application_build["working_tree_clean"] is not None and not isinstance(application_build["working_tree_clean"], bool):
        raise ValueError("manifest.application_build.working_tree_clean must be boolean or null.")
    _nonempty_string(application_build["reproducibility_status"], "manifest.application_build.reproducibility_status")
    _mapping(manifest["calculation_versions"], "manifest.calculation_versions")
    checksum = _mapping(manifest["checksum"], "manifest.checksum")
    _required(checksum, {"algorithm", "value"}, "manifest.checksum")
    if checksum["algorithm"] != "sha256" or not isinstance(checksum["value"], str) or re.fullmatch(r"[0-9a-f]{64}", checksum["value"]) is None:
        raise ValueError("manifest.checksum must contain a lowercase SHA-256 digest.")

    company = _mapping(root["company"], "company")
    _required(company, {"org_number", "legal_name", "registry_fields", "availability", "source_references", "metadata"}, "company")
    _string(company["org_number"], "company.org_number")
    _string(company["legal_name"], "company.legal_name")
    _mapping(company["registry_fields"], "company.registry_fields")
    availability = _mapping(company["availability"], "company.availability")
    _required(availability, {"missing_material_fields"}, "company.availability")
    if not all(isinstance(item, str) for item in _list(availability["missing_material_fields"], "company.availability.missing_material_fields")):
        raise ValueError("Missing material field names must be strings.")
    if not all(isinstance(item, str) for item in _list(company["source_references"], "company.source_references")):
        raise ValueError("Company source references must be strings.")
    metadata = _mapping(company["metadata"], "company.metadata")
    _required(metadata, {"inventory_last_imported_at", "local_row_last_updated_at", "county_was_derived", "county_provenance"}, "company.metadata")
    if not isinstance(metadata["county_was_derived"], bool):
        raise ValueError("company.metadata.county_was_derived must be boolean.")
    _string(metadata["county_provenance"], "company.metadata.county_provenance")

    selection = _mapping(root["selection"], "selection")
    _required(selection, {
        "requested_scope", "resolved_scope", "selected_period_identity",
        "annual_selection_policy", "scope_preference", "unavailability_reason",
        "period_selection_evidence", "newer_nonannual_periods", "financial_coverage",
    }, "selection")
    for field in ("requested_scope", "resolved_scope", "unavailability_reason"):
        _string(selection[field], f"selection.{field}", nullable=True)
    _string(selection["annual_selection_policy"], "selection.annual_selection_policy")
    if not all(isinstance(item, str) for item in _list(selection["scope_preference"], "selection.scope_preference")):
        raise ValueError("Scope preferences must be strings.")
    for field in ("period_selection_evidence", "newer_nonannual_periods"):
        if not all(isinstance(item, Mapping) for item in _list(selection[field], f"selection.{field}")):
            raise ValueError(f"selection.{field} entries must be objects.")
    selected = selection["selected_period_identity"]
    if selected is not None:
        selected = _mapping(selected, "selection.selected_period_identity")
        _required(selected, {"org_number", "period_start", "period_end", "account_type"}, "selection.selected_period_identity")
    coverage = selection["financial_coverage"]
    if coverage is not None:
        coverage = _mapping(coverage, "selection.financial_coverage")
        _required(coverage, {
            "record_reference", "period_kind", "period_days", "coverage",
            "missing_fields", "retrieval_age_days", "period_age_days", "historical",
            "retrieval_stale", "future_period", "warnings",
        }, "selection.financial_coverage")
        for field in ("historical", "retrieval_stale", "future_period"):
            if not isinstance(coverage[field], bool):
                raise ValueError(f"selection.financial_coverage.{field} must be boolean.")
        _string(coverage["record_reference"], "selection.financial_coverage.record_reference")
        _resolve_pointer(root, coverage["record_reference"])
        for field in ("period_days", "retrieval_age_days", "period_age_days"):
            if coverage[field] is not None and (isinstance(coverage[field], bool) or not isinstance(coverage[field], int)):
                raise ValueError(f"selection.financial_coverage.{field} must be an integer or null.")
        if not all(isinstance(item, str) for item in _list(coverage["warnings"], "selection.financial_coverage.warnings")):
            raise ValueError("Coverage warnings must be strings.")

    records = _mapping(root["financial_records"], "financial_records")
    for record_id, raw_record in records.items():
        record = _mapping(raw_record, f"financial_records.{record_id}")
        _required(record, set(RECORD_FIELDS) | {"invalid_numeric_fields"}, f"financial_records.{record_id}")
        if not all(isinstance(item, str) for item in _list(record["invalid_numeric_fields"], f"financial_records.{record_id}.invalid_numeric_fields")):
            raise ValueError("Invalid numeric field names must be strings.")

    metrics = _list(root["metrics"], "metrics")
    for index, raw_metric in enumerate(metrics):
        item = _mapping(raw_metric, f"metrics[{index}]")
        _required(item, {"metric_id", "value", "unit", "status", "reason", "formula_version", "inputs"}, f"metrics[{index}]")
        for field in ("metric_id", "unit", "status", "formula_version"):
            _string(item[field], f"metrics[{index}].{field}")
        _string(item["reason"], f"metrics[{index}].reason", nullable=True)
        value = item["value"]
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)):
            raise ValueError(f"metrics[{index}].value must be a finite number or null.")
        if item["status"] not in {"available", "unknown"} or (item["status"] == "available") != (value is not None):
            raise ValueError(f"metrics[{index}] has inconsistent status and value.")
        for pointer in _list(item["inputs"], f"metrics[{index}].inputs"):
            _resolve_pointer(root, pointer)

    assessments = _mapping(root["assessments"], "assessments")
    _required(assessments, {"registry", "financial", "input_references"}, "assessments")
    registry = _mapping(assessments["registry"], "assessments.registry")
    _required(registry, {
        "policy_identity", "policy_fingerprint", "reference_date", "policy_parameters",
        "inputs", "input_references", "total_score", "uncapped_score", "score_cap",
        "is_distressed", "components",
    }, "assessments.registry")
    if not isinstance(registry["is_distressed"], bool) or not isinstance(registry["total_score"], int):
        raise ValueError("Registry assessment score and distress types are invalid.")
    _list(registry["components"], "assessments.registry.components")
    financial = _mapping(assessments["financial"], "assessments.financial")
    _required(financial, {
        "policy_version", "policy_kind", "policy_fingerprint", "policy_parameters",
        "as_of", "company", "account_type", "status", "reason", "components",
        "coverage_weight", "partial_points", "partial_maximum", "raw_score",
        "score", "caps", "warnings", "historical",
        "eligible_for_current_ranking", "evidence", "freshness",
    }, "assessments.financial")
    for field in ("policy_version", "policy_kind", "policy_fingerprint", "as_of", "status", "reason"):
        _string(financial[field], f"assessments.financial.{field}")
    _string(financial["account_type"], "assessments.financial.account_type", nullable=True)
    _mapping(financial["policy_parameters"], "assessments.financial.policy_parameters")
    _mapping(financial["company"], "assessments.financial.company")
    _mapping(financial["freshness"], "assessments.financial.freshness")
    for field in (
        "coverage_weight", "partial_points", "partial_maximum", "raw_score", "score",
    ):
        _optional_finite_number(financial[field], f"assessments.financial.{field}")
    for field in ("historical", "eligible_for_current_ranking"):
        if not isinstance(financial[field], bool):
            raise ValueError(f"assessments.financial.{field} must be boolean.")
    if financial["status"] not in {"unavailable", "not_applicable", "partial", "full"}:
        raise ValueError("assessments.financial.status is invalid.")

    components = _list(financial["components"], "assessments.financial.components")
    component_fields = {
        "key", "label", "formula", "weight", "anchors", "value", "reason",
        "component_score", "points",
    }
    for index, raw_component in enumerate(components):
        path = f"assessments.financial.components[{index}]"
        component = _mapping(raw_component, path)
        _required(component, component_fields, path)
        for field in ("key", "label", "formula", "reason"):
            _string(component[field], f"{path}.{field}")
        _optional_finite_number(component["weight"], f"{path}.weight")
        if component["weight"] is None:
            raise ValueError(f"{path}.weight cannot be null.")
        for field in ("value", "component_score", "points"):
            _optional_finite_number(component[field], f"{path}.{field}")
        anchors = _list(component["anchors"], f"{path}.anchors")
        if not anchors:
            raise ValueError(f"{path}.anchors cannot be empty.")
        for anchor_index, anchor in enumerate(anchors):
            anchor_path = f"{path}.anchors[{anchor_index}]"
            if not isinstance(anchor, list) or len(anchor) != 2:
                raise ValueError(f"{anchor_path} must be a two-number array.")
            for value in anchor:
                _optional_finite_number(value, anchor_path)
                if value is None:
                    raise ValueError(f"{anchor_path} values cannot be null.")

    caps = _list(financial["caps"], "assessments.financial.caps")
    for index, raw_cap in enumerate(caps):
        path = f"assessments.financial.caps[{index}]"
        cap = _mapping(raw_cap, path)
        _required(cap, {
            "key", "field", "lower", "upper", "upper_inclusive", "maximum",
            "explanation", "provisional",
        }, path)
        for field in ("key", "field", "explanation"):
            _string(cap[field], f"{path}.{field}")
        for field in ("lower", "upper", "maximum"):
            _optional_finite_number(cap[field], f"{path}.{field}")
        if cap["upper"] is None or cap["maximum"] is None:
            raise ValueError(f"{path} upper and maximum values cannot be null.")
        for field in ("upper_inclusive", "provisional"):
            if not isinstance(cap[field], bool):
                raise ValueError(f"{path}.{field} must be boolean.")

    warnings = _list(financial["warnings"], "assessments.financial.warnings")
    if not all(isinstance(item, str) for item in warnings):
        raise ValueError("Financial assessment warnings must be strings.")
    evidence_rows = _list(financial["evidence"], "assessments.financial.evidence")
    if not all(isinstance(item, Mapping) for item in evidence_rows):
        raise ValueError("Financial assessment evidence entries must be objects.")
    references = _mapping(assessments["input_references"], "assessments.input_references")
    _required(references, {"registry", "financial"}, "assessments.input_references")
    pointer_groups = [registry["input_references"], references["registry"], references["financial"]]
    for group in pointer_groups:
        for pointer in _list(group, "assessment references"):
            _resolve_pointer(root, pointer)

    for index, raw_item in enumerate(_list(root["observations"], "observations")):
        item = _mapping(raw_item, f"observations[{index}]")
        _required(item, {"rule_id", "kind", "text", "evidence_references"}, f"observations[{index}]")
        for field in ("rule_id", "kind", "text"):
            _string(item[field], f"observations[{index}].{field}")
        if item["kind"] not in {"observation", "question"}:
            raise ValueError(f"observations[{index}].kind is invalid.")
        for pointer in _list(item["evidence_references"], f"observations[{index}].evidence_references"):
            _resolve_pointer(root, pointer)

    for index, raw_item in enumerate(_list(root["limitations"], "limitations")):
        item = _mapping(raw_item, f"limitations[{index}]")
        _required(item, {"limitation_id", "text"}, f"limitations[{index}]")
        _string(item["limitation_id"], f"limitations[{index}].limitation_id")
        _string(item["text"], f"limitations[{index}].text")
    if not all(isinstance(item, str) for item in _list(root["exclusions"], "exclusions")):
        raise ValueError("Exclusions must be strings.")

    canonical_json(root)
    if not verify_checksum(root):
        raise ValueError("Evidence checksum does not verify.")


def _build_identity(project_root: Path | None = None) -> dict:
    root = project_root or Path(__file__).resolve().parent.parent
    try:
        revision = subprocess.run(
            ["git", "-c", f"safe.directory={root}", "rev-parse", "HEAD"], cwd=root,
            check=True, capture_output=True, text=True, timeout=2,
        ).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "-c", f"safe.directory={root}", "status", "--porcelain"], cwd=root,
            check=True, capture_output=True, text=True, timeout=2,
        ).stdout.strip())
        return {
            "revision": revision or None,
            "working_tree_clean": not dirty,
            "reproducibility_status": "recorded_revision" if not dirty else "uncommitted_changes_present",
        }
    except (OSError, subprocess.SubprocessError):
        return {"revision": None, "working_tree_clean": None, "reproducibility_status": "build_identity_unavailable"}


def _registry_assessment(company: Mapping, assessment_date: date) -> dict:
    industry = dict(DEFAULT_NACE_ATTRACTIVENESS_SCORES)
    parameters = {
        "component_maxima": {"status": STATUS_MAX_POINTS, "company_type": COMPANY_TYPE_MAX_POINTS, "age": AGE_MAX_POINTS, "industry": INDUSTRY_MAX_POINTS, "operational_signals": OPERATIONAL_MAX_POINTS},
        "legal_form_scores": dict(LEGAL_FORM_SCORES),
        "default_known_legal_form_score": DEFAULT_KNOWN_LEGAL_FORM_SCORE,
        "industry_scores": industry,
        "neutral_industry_score": NEUTRAL_INDUSTRY_SCORE,
        "distress_score_cap": DISTRESS_SCORE_CAP,
        "age_rule": "completed-years tiers: <1=5, 1-<3=10, 3-<10=18, >=10=20",
        "operational_rule": "VAT=4, registered employee-count signal=4, website=2",
    }
    score = calculate_registry_score(company, as_of_date=assessment_date, industry_scores=industry)
    fingerprint = hashlib.sha256(canonical_json(parameters)).hexdigest()
    input_fields = ("org_form_code", "registered_date", "nace_code", "is_vat_registered", "is_employer", "website", "is_bankrupt", "is_under_liquidation", "is_under_forced_liquidation")
    return {
        "policy_identity": REGISTRY_RULE_VERSION, "policy_fingerprint": fingerprint,
        "reference_date": assessment_date.isoformat(), "policy_parameters": parameters,
        "inputs": {key: company.get(key) for key in input_fields},
        "input_references": [f"/company/registry_fields/{key}" for key in input_fields],
        "total_score": score.total_score, "uncapped_score": score.uncapped_score,
        "score_cap": score.score_cap, "is_distressed": score.is_distressed,
        "components": [asdict(component) for component in score.components],
    }


def _record_id(row: Mapping) -> str:
    scope = str(row.get("account_type") or "unknown").lower()
    end = re.sub(r"[^0-9]", "", str(row.get("period_end") or "unknown"))
    start = re.sub(r"[^0-9]", "", str(row.get("period_start") or "unknown"))
    return f"{scope}-{end}-{start}"


def _captured_record(row: Mapping) -> dict:
    result = {key: row.get(key) for key in RECORD_FIELDS}
    invalid = []
    for key in MONETARY_FIELDS:
        value = result[key]
        if isinstance(value, float) and not math.isfinite(value):
            result[key] = None
            invalid.append(key)
    result["invalid_numeric_fields"] = invalid
    return result


def _metric(metric_id: str, metric: Metric, unit: str, inputs: list[str]) -> dict:
    return {
        "metric_id": metric_id, "value": metric.value, "unit": unit,
        "status": "available" if metric.value is not None else "unknown",
        "reason": metric.reason or None, "formula_version": METRIC_VERSION, "inputs": inputs,
    }


def _selection(snapshot: FrozenSnapshot, requested_scope: str | None) -> tuple[dict, dict | None, dict | None, dict[int, dict]]:
    preview = preview_selection(snapshot, requested_scope)
    scope = preview["resolved_scope"]
    history = annual_periods(snapshot.financial_records, scope) if scope else {}
    current = history[max(history)] if history else None
    previous = history.get(max(history) - 1) if history else None
    selected_identity = None if current is None else {key: current.get(key) for key in ("org_number", "period_start", "period_end", "account_type")}
    compact = []
    chosen_key = None if current is None else tuple(selected_identity.values())
    for row in sorted(snapshot.financial_records, key=account_order_key):
        identity = tuple(row.get(key) for key in ("org_number", "period_start", "period_end", "account_type"))
        if row.get("account_type") != scope:
            reason = "different_scope"
        elif period_kind(row) != "Full year":
            reason = "nonannual_period"
        elif identity == chosen_key:
            reason = "selected"
        else:
            reason = "alternative_or_older_full_year"
        compact.append({
            "period_start": row.get("period_start"), "period_end": row.get("period_end"),
            "account_type": row.get("account_type"), "period_days": period_days(row),
            "period_kind": period_kind(row), "selection_result": reason,
        })
    reason = None
    if scope is None:
        reason = "No cached financial records are available."
    elif current is None:
        reason = f"No valid full-year {scope} accounts are cached."
    return ({
        "requested_scope": requested_scope, "resolved_scope": scope,
        "selected_period_identity": selected_identity,
        "annual_selection_policy": SELECTION_VERSION,
        "scope_preference": list(CANONICAL_FINANCIAL_V1.scope_preference),
        "unavailability_reason": reason, "period_selection_evidence": compact,
    }, current, previous, history)


def _source_ref(row: Mapping | None) -> str | None:
    if not row:
        return None
    source = row.get("source") or "Brønnøysundregistrene Regnskapsregister"
    record = row.get("source_record_id")
    return f"{source}: {record}" if record else str(source)


def _financial_coverage(row: Mapping | None, record_id: str | None, assessed: date) -> dict | None:
    if row is None or record_id is None:
        return None
    coverage = record_coverage(row, as_of=assessed)
    period_end = parse_date(row.get("period_end"))
    future_period = period_end is not None and period_end > assessed
    period_age = coverage["period_age_days"]
    retrieval_age = coverage["retrieval_age_days"]
    historical = period_age is not None and period_age > CANONICAL_FINANCIAL_V1.historical_after_days
    retrieval_stale = retrieval_age is not None and retrieval_age > CANONICAL_FINANCIAL_V1.refresh_after_days
    warnings = []
    if future_period:
        warnings.append("The selected accounting period ends in the future.")
    elif historical:
        warnings.append("Historical evidence: the accounting period exceeds the policy age limit.")
    if retrieval_age is None:
        warnings.append("Retrieval age is unknown or invalid; cache freshness cannot be established.")
    elif retrieval_stale:
        warnings.append("Refresh advised: retrieval age exceeds the policy limit.")
    return {
        "record_reference": f"/financial_records/{record_id}",
        "period_kind": coverage["period_kind"],
        "period_days": coverage["period_days"],
        "coverage": coverage["coverage"],
        "missing_fields": coverage["missing_fields"],
        "retrieval_age_days": retrieval_age,
        "period_age_days": period_age,
        "historical": historical,
        "retrieval_stale": retrieval_stale,
        "future_period": future_period,
        "warnings": warnings,
    }


def build_evidence(
    snapshot: FrozenSnapshot, *, requested_scope: str | None = None,
    generated_at: datetime | None = None, assessment_date: date | None = None,
    package_id: str | None = None, build_identity: dict | None = None,
) -> dict:
    generated = generated_at or datetime.now(timezone.utc)
    if generated.tzinfo is None:
        raise ValueError("Generation time must be timezone-aware.")
    generated = generated.astimezone(timezone.utc).replace(microsecond=0)
    assessed = assessment_date or generated.date()
    company = deepcopy(snapshot.company)
    selection, current, previous, history = _selection(snapshot, requested_scope)
    scope = selection["resolved_scope"]
    registry = _registry_assessment(company, assessed)
    financial = assess_financials(company, snapshot.financial_records, account_type=scope, as_of=assessed)

    chosen_rows = []
    if history:
        years = sorted(history, reverse=True)[:3]
        chosen_rows.extend(history[year] for year in years)
        if current is not None and previous is not None and previous not in chosen_rows:
            chosen_rows.append(previous)
    records = {_record_id(row): _captured_record(row) for row in chosen_rows}
    current_id = _record_id(current) if current else None
    previous_id = _record_id(previous) if previous else None
    metrics = []
    if current:
        calculated = record_metrics(current)
        calculated["revenue_yoy"] = revenue_growth(previous, current) if previous else Metric(None, "Prior comparable full year is not cached.")
        formula_inputs = {
            "ebit_margin": ["operating_profit", "revenue"], "net_margin": ["annual_result", "revenue"],
            "equity_ratio": ["equity", "total_assets"], "debt_equity": ["total_debt", "equity"],
            "revenue_yoy": ["revenue"],
        }
        for metric_id in ("ebit_margin", "net_margin", "equity_ratio", "debt_equity", "revenue_yoy"):
            pointers = [f"/financial_records/{current_id}/{field}" for field in formula_inputs[metric_id]]
            if metric_id == "revenue_yoy" and previous_id:
                pointers.insert(0, f"/financial_records/{previous_id}/revenue")
            metrics.append(_metric(metric_id, calculated[metric_id], "ratio" if metric_id != "debt_equity" else "multiple", pointers))

    missing_company = [key for key in ("org_form_code", "municipality", "county", "nace_code", "registered_date") if company.get(key) in (None, "")]
    missing_financial = list(MONETARY_FIELDS) if current is None else [key for key in MONETARY_FIELDS if number(current.get(key)) is None]
    newer_nonannual = [row for row in snapshot.financial_records if scope and row.get("account_type") == scope and period_kind(row) != "Full year" and (current is None or str(row.get("period_end")) > str(current.get("period_end")))]
    coverage = _financial_coverage(current, current_id, assessed)
    observations = _observations(company, current, previous, financial, coverage, calculated if current else {})
    identity = build_identity or _build_identity()
    limitations = [
        {"limitation_id": "registry-provenance", "text": "Registry timestamps describe local import or row update activity; partial refreshes may leave older fields and no field-level provenance history is stored."},
        {"limitation_id": "financial-cache", "text": "Financial evidence is limited to locally cached structured Brreg records and is not proof of the latest filed accounts."},
        {"limitation_id": "checksum", "text": "The checksum detects changes to structured evidence; it does not authenticate a source or filing."},
        {"limitation_id": "reproducibility", "text": "Exact code reproducibility is limited because the build identity is unavailable or uncommitted changes were present." if identity.get("reproducibility_status") != "recorded_revision" else "The recorded revision identifies the application code; external data availability may still change."},
    ]
    evidence = {
        "manifest": {
            "schema_version": SCHEMA_VERSION, "package_id": package_id or str(uuid.uuid4()),
            "generated_at": generated.isoformat().replace("+00:00", "Z"), "assessment_date": assessed.isoformat(),
            "application_build": identity, "calculation_versions": {"metrics": METRIC_VERSION, "financial_policy": financial.policy_version, "registry_rules": REGISTRY_RULE_VERSION, "selection": SELECTION_VERSION},
            "presentation_version": PRESENTATION_VERSION, "serialization_profile": SERIALIZATION_PROFILE,
        },
        "company": {
            "org_number": str(company.get("org_number")), "legal_name": company.get("name"),
            "registry_fields": {key: company.get(key) for key in COMPANY_COLUMNS if key not in ("org_number", "name")},
            "availability": {"missing_material_fields": missing_company},
            "source_references": ["Brønnøysundregistrene Enhetsregisteret local inventory/profile cache"],
            "metadata": {"inventory_last_imported_at": snapshot.metadata.get("last_imported_at"), "local_row_last_updated_at": company.get("last_updated_at"), "county_was_derived": snapshot.county_was_derived, "county_provenance": ("Derived from the current municipality-number prefix." if snapshot.county_was_derived else "Stored registry county value; no derivation was applied during capture.")},
        },
        "selection": {**selection, "financial_coverage": coverage, "newer_nonannual_periods": [{"period_start": row.get("period_start"), "period_end": row.get("period_end"), "account_type": row.get("account_type")} for row in newer_nonannual]},
        "financial_records": records,
        "metrics": metrics,
        "assessments": {
            "registry": registry,
            "financial": asdict(financial),
            "input_references": {"registry": registry["input_references"], "financial": [f"/financial_records/{key}" for key in records]},
        },
        "observations": observations,
        "limitations": limitations + ([{"limitation_id": "missing-financial-fields", "text": "Material financial fields are unknown: " + ", ".join(missing_financial)}] if missing_financial else []),
        "exclusions": ["peer comparisons", "news", "user notes and contact information", "AI-generated narrative", "sentiment", "valuation", "investment recommendation", "diligence conclusions"],
    }
    evidence = json.loads(canonical_json(evidence))
    evidence["manifest"]["checksum"] = {"algorithm": "sha256", "value": evidence_checksum(evidence)}
    validate_evidence(evidence)
    return evidence


def _observations(
    company: Mapping,
    current: Mapping | None,
    previous: Mapping | None,
    financial,
    coverage: dict | None,
    metrics: Mapping[str, Metric],
) -> list[dict]:
    items = []

    def add(rule_id: str, kind: str, text: str, refs: list[str]) -> None:
        items.append({
            "rule_id": rule_id,
            "kind": kind,
            "text": text,
            "evidence_references": refs,
        })

    distress = [
        key for key in (
            "is_bankrupt", "is_under_liquidation", "is_under_forced_liquidation",
        )
        if company.get(key) in (True, 1)
    ]
    if distress:
        add(
            "registry.active_distress",
            "question",
            "Investigate the active registry distress flag before any outreach decision.",
            [f"/company/registry_fields/{key}" for key in distress],
        )

    if current is None:
        add(
            "accounts.missing_full_year",
            "question",
            "Obtain eligible full-year accounts before assessing financial performance.",
            ["/selection/unavailability_reason"],
        )
        return items

    current_id = _record_id(current)
    growth = metrics.get("revenue_yoy")
    if growth is not None and growth.value is None:
        year = str(current.get("period_end") or "")[:4]
        prior_year = str(int(year) - 1) if year.isdigit() else "the preceding year"
        scope = SCOPE_LABELS.get(
            str(current.get("account_type")), str(current.get("account_type"))
        ).lower()
        reason = growth.reason or "Comparable prior-year evidence is unavailable."
        add(
            "growth.missing_prior",
            "question",
            f"Obtain or reconcile comparable {prior_year} {scope} accounts to assess revenue growth. Current validity result: {reason}",
            [f"/financial_records/{current_id}", "/metrics"],
        )
    if coverage and coverage["historical"]:
        add(
            "freshness.historical_period",
            "question",
            "Obtain more recent annual accounts and assess why the cached accounting period is historical.",
            [f"/financial_records/{current_id}/period_end", "/selection/financial_coverage"],
        )
    if not current.get("currency"):
        add(
            "currency.missing",
            "question",
            "Confirm the reporting currency before comparing monetary amounts or growth.",
            [f"/financial_records/{current_id}/currency"],
        )
    ebit = number(current.get("operating_profit"))
    if ebit is not None and ebit < 0:
        add(
            "financial.negative_ebit",
            "question",
            "Investigate the drivers and persistence of the reported operating loss.",
            [f"/financial_records/{current_id}/operating_profit"],
        )
    equity = number(current.get("equity"))
    if equity is not None and equity <= 0:
        add(
            "financial.nonpositive_equity",
            "question",
            "Assess the causes and financing implications of nonpositive reported equity.",
            [f"/financial_records/{current_id}/equity"],
        )
    if financial.partial_points is not None:
        add(
            "assessment.partial",
            "observation",
            f"The financial assessment contains a subtotal of {financial.partial_points:.1f} out of {financial.partial_maximum:g} available points; it is not a full score.",
            ["/assessments/financial"],
        )
    return items


def _safe_url(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = urlparse(value.strip())
    except ValueError:
        return None
    return value.strip() if parsed.scheme.lower() in {"http", "https"} and parsed.netloc else None


def _display(value: object) -> str:
    if value is None or value == "":
        return "Unknown"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value)


def render_html(evidence: Mapping) -> str:
    company = evidence["company"]
    fields = company["registry_fields"]
    selection = evidence["selection"]
    registry = evidence["assessments"]["registry"]
    financial = evidence["assessments"]["financial"]
    records = evidence["financial_records"]
    metric_by_id = {item["metric_id"]: item for item in evidence["metrics"]}
    website = _safe_url(fields.get("website"))
    website_html = f'<a href="{escape(website, quote=True)}">{escape(website)}</a>' if website else "Unknown or unsafe URL omitted"
    selected = selection.get("selected_period_identity")
    selected_label = (f"{selected.get('period_start')} to {selected.get('period_end')} ({selected.get('account_type')})" if selected else "No eligible annual period")
    freshness = selection.get("financial_coverage")
    if freshness is None:
        financial_retrieval_label = "Not applicable"
        period_age_label = "Not applicable"
        retrieval_age_label = "Not applicable"
        historical_label = "Not applicable"
        future_label = "Not applicable"
        retrieval_stale_label = "Not applicable"
    else:
        financial_retrieval_label = _display(next((record.get("retrieved_at") for record in records.values() if selected and all(record.get(key) == selected.get(key) for key in ("period_start", "period_end", "account_type"))), None))
        period_age_label = f"{freshness['period_age_days']} days" if freshness.get("period_age_days") is not None else "Unknown"
        retrieval_age_label = f"{freshness['retrieval_age_days']} days" if freshness.get("retrieval_age_days") is not None else "Unknown"
        historical_label = "Yes" if freshness.get("historical") else "No"
        future_label = "Yes" if freshness.get("future_period") else "No"
        retrieval_stale_label = "Yes" if freshness.get("retrieval_stale") else "No"

    def amount(record, key):
        value = number(record.get(key))
        if value is None:
            return "Unknown (missing or invalid)"
        return f"{value:,.2f} {record.get('currency') or '(currency unknown)'}"
    def ratio_value(key):
        item = metric_by_id.get(key)
        if not item or item["value"] is None:
            return "Unknown — " + escape((item or {}).get("reason") or "not calculated")
        return f"{item['value']:.1%}" if item["unit"] == "ratio" else f"{item['value']:.2f}x"
    current = next((record for record in records.values() if selected and all(record.get(k) == selected.get(k) for k in ("period_start", "period_end", "account_type"))), None)
    history_rows = "".join(
        "<tr>" + "".join(f"<td>{escape(_display(record.get(key))) if key in ('period_start','period_end') else escape(amount(record, key))}</td>" for key in ("period_start", "period_end", "revenue", "operating_profit", "annual_result")) + "</tr>"
        for record in records.values()
    ) or '<tr><td colspan="5">No eligible annual records captured.</td></tr>'
    def observation_item(item):
        references = ", ".join(item["evidence_references"])
        return (f"<li><strong>{escape(item['rule_id'])}</strong>: "
                f"{escape(item['text'])}<br><small>Evidence: "
                f"<code>{escape(references)}</code></small></li>")

    components = "".join(f"<li>{escape(item['label'])}: {item['points']:+g} — {escape(item['explanation'])}</li>" for item in registry["components"])
    questions = "".join(observation_item(item) for item in evidence["observations"] if item["kind"] == "question") or "<li>No rule-triggered follow-up question.</li>"
    factual_observations = "".join(observation_item(item) for item in evidence["observations"] if item["kind"] == "observation") or "<li>No additional rule-triggered observation.</li>"
    coverage_warnings = ("<li>Not applicable: no eligible annual financial coverage.</li>" if freshness is None else ("".join(f"<li>{escape(item)}</li>" for item in freshness.get("warnings", [])) or "<li>No coverage warning.</li>"))
    assessment_warnings = "".join(f"<li>{escape(item)}</li>" for item in financial.get("warnings", [])) or "<li>No financial-assessment warning.</li>"
    limitations = "".join(f"<li>{escape(item['text'])}</li>" for item in evidence["limitations"])
    exclusions = ", ".join(escape(item) for item in evidence["exclusions"])
    current_rows = "<p>No eligible full-year financial snapshot is available.</p>" if not current else f"""
      <table><tr><th>Revenue</th><th>EBIT</th><th>Net income</th><th>Assets</th><th>Equity</th><th>Total debt</th></tr>
      <tr>{''.join(f'<td>{escape(amount(current, key))}</td>' for key in MONETARY_FIELDS)}</tr></table>
      <p>EBIT margin: {ratio_value('ebit_margin')} · Net margin: {ratio_value('net_margin')} · Equity ratio: {ratio_value('equity_ratio')} · Debt/equity: {ratio_value('debt_equity')} · Revenue YoY: {ratio_value('revenue_yoy')}</p>"""
    financial_components = "".join(f"<tr><td>{escape(item['label'])}</td><td>{escape(_display(item.get('value')))}</td><td>{escape(_display(item.get('points')))}</td><td>{escape(_display(item.get('weight')))}</td><td>{escape(_display(item.get('reason')))}</td></tr>" for item in financial.get("components", [])) or "<tr><td colspan='5'>No financial score components available.</td></tr>"
    caps = "".join(f"<li>{escape(item['explanation'])} Maximum {item['maximum']:g}.</li>" for item in financial.get("caps", [])) or "<li>No guardrail triggered.</li>"
    newer = "".join(f"<li>{escape(_display(item.get('period_start')))} to {escape(_display(item.get('period_end')))} ({escape(_display(item.get('account_type')))})</li>" for item in selection.get("newer_nonannual_periods", [])) or "<li>None identified.</li>"
    policy_parameters = escape(json.dumps(financial.get("policy_parameters", {}), sort_keys=True, ensure_ascii=False))
    financial_summary = escape(financial.get("reason") or "")
    if financial.get("score") is not None:
        financial_summary = f"Financial score{' (historical)' if financial.get('historical') else ''}: {financial['score']:.1f}/100 (raw {financial['raw_score']:.1f}/100)."
    elif financial.get("partial_points") is not None:
        financial_summary = f"Observed subtotal: {financial['partial_points']:.1f} of {financial['partial_maximum']:g} available points. No full score."
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{escape(_display(company['legal_name']))} evidence package</title><style>
body{{font:15px/1.5 system-ui,sans-serif;max-width:1050px;margin:2rem auto;padding:0 1.25rem;color:#17202a}}h1,h2{{color:#17365d}}section{{break-inside:avoid;margin:1.7rem 0}}table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #bbb;padding:.45rem;text-align:left}}.meta{{color:#555}}@media print{{body{{margin:0;max-width:none}}a{{color:inherit}}}}
</style></head><body><h1>{escape(_display(company['legal_name']))}</h1><p class="meta">Package {escape(evidence['manifest']['package_id'])} · checksum {escape(evidence['manifest']['checksum']['value'])}</p>
<section><h2>1. Identity and context</h2><p>Organisation number: {escape(company['org_number'])} · Legal form: {escape(_display(fields.get('org_form_code')))} · Municipality/county: {escape(_display(fields.get('municipality')))} / {escape(_display(fields.get('county')))} · County provenance: {escape(company['metadata']['county_provenance'])} · NACE: {escape(_display(fields.get('nace_code')))} — {escape(_display(fields.get('nace_description')))} · Registered: {escape(_display(fields.get('registered_date')))} · Website: {website_html} · Selected scope: {escape(_display(selection.get('resolved_scope')))}</p></section>
<section><h2>2. Evidence coverage</h2><p>Generated: {escape(evidence['manifest']['generated_at'])} · Assessed: {escape(evidence['manifest']['assessment_date'])} · Inventory imported: {escape(_display(company['metadata'].get('inventory_last_imported_at')))} · Local row updated: {escape(_display(company['metadata'].get('local_row_last_updated_at')))} · Selected period: {escape(selected_label)} · Financial retrieval: {escape(financial_retrieval_label)} · Accounting-period age: {escape(period_age_label)} · Retrieval age: {escape(retrieval_age_label)}</p><p>Material missing registry fields: {escape(', '.join(company['availability']['missing_material_fields']) or 'None identified')}.</p><p>Historical period: {historical_label} · Future period: {future_label} · Retrieval stale: {retrieval_stale_label}.</p><h3>Coverage warnings</h3><ul>{coverage_warnings}</ul></section>
<section><h2>3. Registry screening</h2><p>Registry score: {registry['total_score']}/100 · uncapped {registry['uncapped_score']}/100 · distress cap: {escape(_display(registry['score_cap']))}.</p><ul>{components}</ul><p>Registered employee count is a Brreg signal that an employee count is registered; it is not proof of employer-register membership.</p></section>
<section><h2>4. Financial snapshot</h2><p>Period and scope: {escape(selected_label)}.</p>{current_rows}<h3>Newer nonannual records excluded from the annual assessment</h3><ul>{newer}</ul></section>
<section><h2>5. Financial screening</h2><p>{financial_summary}</p><p>Status: {escape(_display(financial.get('status')))} · coverage weight: {escape(_display(financial.get('coverage_weight')))}% · policy: {escape(_display(financial.get('policy_version')))} · fingerprint: {escape(_display(financial.get('policy_fingerprint')))}</p><table><tr><th>Component</th><th>Value</th><th>Points</th><th>Maximum</th><th>Reason</th></tr>{financial_components}</table><h3>Triggered caps</h3><ul>{caps}</ul><h3>Assessment warnings</h3><ul>{assessment_warnings}</ul><details><summary>Full policy parameters</summary><pre>{policy_parameters}</pre></details></section>
<section><h2>6. Recent annual comparison</h2><table><tr><th>Start</th><th>End</th><th>Revenue</th><th>EBIT</th><th>Net income</th></tr>{history_rows}</table><p>No FX conversion, annualisation, or gap filling is performed.</p></section>
<section><h2>7. Follow-up questions</h2><h3>Observations</h3><ul>{factual_observations}</ul><h3>Questions</h3><ul>{questions}</ul></section>
<section><h2>8. Sources and limitations</h2><p>Schema: {escape(evidence['manifest']['schema_version'])} · serialization: {escape(evidence['manifest']['serialization_profile'])} · generated package identity: {escape(evidence['manifest']['package_id'])}.</p><p>Definitions: EBIT margin = EBIT / positive revenue; net margin = annual result / positive revenue; equity ratio = equity / positive assets; debt/equity = reported total debt / positive equity; revenue YoY = current / prior revenue - 1 for comparable consecutive full years.</p><ul>{limitations}</ul><p>Sources: {escape('; '.join(company['source_references']))}; {escape(_source_ref(current) or 'no financial source record')}.</p><p>Excluded: {exclusions}.</p><p>This is a screening tool based on locally cached public registry data, not investment advice, valuation, or diligence.</p></section></body></html>"""


def generate_package(snapshot: FrozenSnapshot, **kwargs) -> GeneratedPackage:
    evidence = build_evidence(snapshot, **kwargs)
    html = render_html(evidence)
    generated = evidence["manifest"]["generated_at"].replace(":", "").replace("-", "").replace("Z", "Z")
    folder = f"company-{evidence['company']['org_number']}-{generated}"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(f"{folder}/brief.html", html.encode("utf-8"))
        archive.writestr(f"{folder}/evidence.json", canonical_json(evidence))
    return GeneratedPackage(f"{folder}.zip", buffer.getvalue(), evidence, html)
