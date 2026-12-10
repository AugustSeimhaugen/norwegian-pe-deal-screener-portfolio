"""Deterministic question and categorical policies for Phase 3D memos."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping

from src.evidence_package import canonical_json
from src.financial_metrics import comparable_periods, currency_code
from src.memo_models import (
    MEMO_CATEGORICAL_VERSION, MEMO_FIXED_ORDER_VERSION,
    MEMO_OBSERVATION_VERSION, MEMO_QUESTION_VERSION, MEMO_RESPONSE_VERSION,
)


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _fact_ids(facts: list[dict], refs: list[str]) -> list[str]:
    matched = []
    for fact in facts:
        fact_refs = fact.get("source_refs", [])
        if any(a == b or a.startswith(f"{b}/") or b.startswith(f"{a}/") for a in refs for b in fact_refs):
            matched.append(fact["fact_id"])
    return matched[:3]


def _candidate(question_id: str, question: str, refs: list[str], facts: list[dict], context: dict | None = None) -> dict:
    basis = _fact_ids(facts, refs)
    if not basis:
        raise ValueError(f"Question {question_id} has no projected factual basis.")
    return {
        "question_id": question_id,
        "question": question,
        "basis_fact_ids": basis,
        "source_refs": refs,
        "context": context or {},
    }


def _growth_context(evidence: Mapping, selected_id: str | None) -> tuple[int | None, Mapping | None, str | None, Mapping | None]:
    index = next((i for i, metric in enumerate(evidence["metrics"]) if metric.get("metric_id") == "revenue_yoy"), None)
    growth = evidence["metrics"][index] if index is not None else None
    if not growth:
        return index, growth, None, None
    for pointer in growth.get("inputs") or []:
        if not isinstance(pointer, str) or not pointer.startswith("/financial_records/"):
            continue
        record_id = pointer.split("/")[2]
        if record_id != selected_id and record_id in evidence["financial_records"]:
            return index, growth, record_id, evidence["financial_records"][record_id]
    return index, growth, None, None


def build_eligible_questions(evidence: Mapping, facts: list[dict], mode: str, selected_id: str | None, selected_record: Mapping | None) -> dict:
    """Return the exact eligible canonical question set for frozen evidence."""
    selection = evidence["selection"]
    coverage = selection.get("financial_coverage")
    selected = selection.get("selected_period_identity")
    context = {
        "period_start": selected.get("period_start") if selected else None,
        "period_end": selected.get("period_end") if selected else None,
        "account_type": selection.get("resolved_scope"),
        "currency": currency_code(selected_record.get("currency")) if selected_record else None,
    }
    candidates: list[dict] = []
    growth_index, growth, comparison_id, comparison_record = _growth_context(evidence, selected_id)

    # Financial questions are excluded with the financial facts in registry-only/future mode.
    if mode == "financial" and selected_record is not None and selected_id is not None:
        current_currency = currency_code(selected_record.get("currency"))
        if current_currency is None:
            candidates.append(_candidate(
                "confirm_reporting_currency", "Confirm the reporting currency for the selected annual accounts.",
                [f"/financial_records/{selected_id}/currency"], facts, context,
            ))
        if comparison_record is not None and comparison_id is not None:
            comparison_currency = currency_code(comparison_record.get("currency"))
            comparison_context = {
                "period_start": comparison_record.get("period_start"),
                "period_end": comparison_record.get("period_end"),
                "account_type": comparison_record.get("account_type"),
                "currency": comparison_currency,
            }
            if comparison_currency is None:
                candidates.append(_candidate(
                    "confirm_comparison_currency", "Confirm the reporting currency for the prior comparison record.",
                    [f"/financial_records/{comparison_id}/currency"], facts, comparison_context,
                ))
            elif current_currency is not None and comparison_currency != current_currency:
                candidates.append(_candidate(
                    "reconcile_comparison_currencies", "Reconcile the incompatible reporting currencies before comparing revenue across periods.",
                    [f"/financial_records/{selected_id}/currency", f"/financial_records/{comparison_id}/currency"], facts, context,
                ))
            comparison_reason = comparable_periods(comparison_record, selected_record)
            if comparison_reason == "Fiscal year-ends differ.":
                candidates.append(_candidate(
                    "reconcile_fiscal_year_ends", "Reconcile the incompatible fiscal year-ends before comparing revenue across periods.",
                    [f"/financial_records/{selected_id}/period_end", f"/financial_records/{comparison_id}/period_end"], facts, context,
                ))
        if growth and growth_index is not None and growth.get("status") != "available":
            reason = str(growth.get("reason") or "")
            if "Prior comparable full year is not cached" in reason or "previous comparable year is not cached" in reason:
                candidates.append(_candidate(
                    "obtain_comparable_prior_year", "Obtain a comparable prior full-year record to assess revenue growth.",
                    [f"/metrics/{growth_index}"], facts, context,
                ))
        ebit = _number(selected_record.get("operating_profit"))
        if ebit is not None and ebit < 0:
            candidates.append(_candidate(
                "investigate_operating_loss", "Investigate the drivers and persistence of the reported operating loss.",
                [f"/financial_records/{selected_id}/operating_profit"], facts, context,
            ))
        equity = _number(selected_record.get("equity"))
        if equity is not None and equity <= 0:
            candidates.append(_candidate(
                "investigate_nonpositive_equity", "Assess the causes and financing implications of nonpositive reported equity.",
                [f"/financial_records/{selected_id}/equity"], facts, context,
            ))
        if coverage and coverage.get("retrieval_stale") is True:
            candidates.append(_candidate(
                "refresh_cached_accounts", "Refresh the cached annual accounts before relying on their current availability.",
                ["/selection/financial_coverage/retrieval_stale"], facts, context,
            ))
        if coverage and coverage.get("historical") is True:
            candidates.append(_candidate(
                "obtain_recent_annual_accounts", "Obtain more recent eligible annual accounts before assessing current performance.",
                ["/selection/financial_coverage/historical"], facts, context,
            ))

    registry_fields = evidence["company"]["registry_fields"]
    distress_refs = [
        f"/company/registry_fields/{key}" for key in
        ("is_bankrupt", "is_under_liquidation", "is_under_forced_liquidation")
        if registry_fields.get(key) in (True, 1)
    ]
    if distress_refs:
        candidates.append(_candidate(
            "investigate_registry_distress", "Investigate the active registry distress status and its current implications.",
            distress_refs, facts,
        ))
    if selected is None:
        candidates.append(_candidate(
            "obtain_eligible_annual_accounts", "Obtain eligible annual accounts for the selected company and scope.",
            ["/selection/unavailability_reason"], facts, context,
        ))
    checksum = evidence["manifest"]["checksum"]["value"]
    instances = []
    for index, candidate in enumerate(candidates, 1):
        candidate = dict(candidate)
        rule_id = candidate.pop("question_id")
        seed = {"binding": checksum, "rule_id": rule_id, "candidate": candidate}
        candidate["question_id"] = f"Q{index:03d}-{hashlib.sha256(canonical_json(seed)).hexdigest()[:12]}"
        candidate["rule_id"] = rule_id
        instances.append(candidate)
    rules = {"version": MEMO_QUESTION_VERSION, "rule_ids": [item["rule_id"] for item in instances]}
    body = {
        "version": MEMO_QUESTION_VERSION,
        "catalogue_hash": hashlib.sha256(canonical_json(rules)).hexdigest(),
        "candidates": instances,
    }
    body["eligible_set_hash"] = hashlib.sha256(canonical_json(body)).hexdigest()
    return body


def build_categorical_implications(evidence: Mapping, facts: list[dict], mode: str, selected_id: str | None, selected_record: Mapping | None) -> dict:
    """Render bounded meanings of structured coverage and assessment states."""
    selection = evidence["selection"]
    coverage = selection.get("financial_coverage")
    implications: list[dict] = []

    def add(implication_id: str, statement: str, refs: list[str]) -> None:
        implications.append({
            "implication_id": implication_id,
            "statement": statement,
            "source_refs": refs,
            "basis_fact_ids": _fact_ids(facts, refs),
        })

    growth_index, growth, comparison_id, comparison_record = _growth_context(evidence, selected_id)
    if mode == "financial" and selected_record is not None and selected_id is not None:
        current_currency = currency_code(selected_record.get("currency"))
        if current_currency is not None:
            add("known_currency", f"Reported amounts retain the recorded {current_currency} currency.", [f"/financial_records/{selected_id}/currency"])
        else:
            add("unknown_currency", "The selected record has no valid reporting currency; comparisons requiring one are limited.", [f"/financial_records/{selected_id}/currency"])
        if comparison_record is not None and comparison_id is not None:
            comparison_currency = currency_code(comparison_record.get("currency"))
            if comparison_currency is None:
                add("unknown_comparison_currency", "The prior comparison record has no valid reporting currency; the selected record's currency is unchanged.", [f"/financial_records/{comparison_id}/currency"])
            elif current_currency is not None and comparison_currency != current_currency:
                add("incompatible_comparison_currencies", "The selected and prior records use incompatible known currencies, so no cross-currency growth is inferred.", [f"/financial_records/{selected_id}/currency", f"/financial_records/{comparison_id}/currency"])
            if comparable_periods(comparison_record, selected_record) == "Fiscal year-ends differ.":
                add("incompatible_fiscal_year_ends", "The selected and prior records have incompatible fiscal year-ends, so revenue growth is unavailable.", [f"/financial_records/{selected_id}/period_end", f"/financial_records/{comparison_id}/period_end"])
    if coverage and coverage.get("retrieval_stale") is True:
        add("stale_retrieval", "Refresh is advised because retrieval is stale; this does not make a recorded currency unknown.", ["/selection/financial_coverage/retrieval_stale"])
    if coverage and coverage.get("historical") is True:
        add("historical_period", "Financial findings concern historical accounts.", ["/selection/financial_coverage/historical"])
    elif coverage and coverage.get("historical") is False and coverage.get("future_period") is False:
        add("current_period", "Financial findings concern the current accounting period under the recorded age policy.", ["/selection/financial_coverage/historical"])
    financial = evidence["assessments"]["financial"]
    if financial.get("status") == "full":
        add("full_assessment", "A full financial screening score is available under the recorded policy.", ["/assessments/financial/status"])
    if financial.get("status") == "partial":
        add("partial_assessment", "No full financial score is available; the observed subtotal retains its recorded denominator.", ["/assessments/financial"])
    if financial.get("status") == "unavailable":
        add("unavailable_assessment", "No financial screening score is available from the recorded evidence.", ["/assessments/financial/status"])
    if financial.get("status") == "not_applicable":
        add("inapplicable_model", "The financial screening model does not apply to this company.", ["/assessments/financial/status"])
    scope = selection.get("resolved_scope")
    if scope:
        label = "standalone" if scope == "SELSKAP" else "consolidated" if scope == "KONSERN" else str(scope)
        add("selected_scope", f"Financial findings concern the selected {label} scope only.", ["/selection/resolved_scope", "/selection/selected_period_identity"])
    body = {"version": MEMO_CATEGORICAL_VERSION, "implications": implications}
    body["policy_hash"] = hashlib.sha256(canonical_json(body)).hexdigest()
    return body


_OBSERVATION_INTERPRETATIONS = {
    "registry_screening": "Treat the registry result as a separate screening heuristic, not a financial assessment.",
    "registry_distress": "Resolve the active registry distress status before relying on other screening signals.",
    "stale_retrieval": "Refresh the cached accounts before relying on their filing recency.",
    "historical_period": "Treat the financial findings as historical rather than current performance.",
    "metric.ebit_margin": "Review the reported operating margin and whether it is sustainable.",
    "metric.net_margin": "Review the relationship between reported net result and revenue.",
    "metric.equity_ratio": "Review the reported equity cushion in the selected scope.",
    "metric.debt_equity": "Review the reported debt relative to positive equity.",
    "metric.revenue_yoy": "Review the reported comparable year-on-year revenue change.",
    "growth_unavailable": "The available evidence does not support a comparable year-on-year revenue-growth assessment.",
    "operating_loss": "Investigate the drivers and persistence of the reported operating loss.",
    "nonpositive_equity": "Assess the causes and financing implications of nonpositive reported equity.",
    "financial_assessment": "Treat the financial result as a screening heuristic under its recorded status and denominator.",
    "partial_assessment": "The recorded subtotal is not a full financial score.",
    "inapplicable_assessment": "The financial screening model does not apply; retain the reported financial facts separately.",
}


# Canonical placement is independent of model ranking and baseline selection.
PLACEMENT_POLICY = {
    rule: "executive" if rule in {"registry_screening", "registry_distress", "stale_retrieval", "historical_period"} else "financial"
    for rule in _OBSERVATION_INTERPRETATIONS
}

def placement_identity() -> dict:
    from src.memo_models import MEMO_PLACEMENT_VERSION
    policy = {"version": MEMO_PLACEMENT_VERSION, "sections": PLACEMENT_POLICY, "section_order": ["executive", "financial"], "within_section_order": "relative_global_ranking"}
    return {**policy, "policy_hash": hashlib.sha256(canonical_json(policy)).hexdigest()}


def build_eligible_observations(evidence: Mapping, facts: list[dict], mode: str, categorical: Mapping) -> dict:
    """Instantiate snapshot-bound, fully application-authored observations."""
    implications = {item["implication_id"] for item in categorical["implications"]}
    candidates: list[dict] = []

    def fact_for_ref(ref: str) -> dict | None:
        return next((fact for fact in facts if ref in fact.get("source_refs", []) or any(value.startswith(ref + "/") for value in fact.get("source_refs", []))), None)

    def add(rule_id: str, fact_ids: list[str], source_refs: list[str], context: dict, dependencies: list[str] | None = None) -> None:
        if not fact_ids:
            raise ValueError(f"Observation {rule_id} has no factual support.")
        primary = next(fact for fact in facts if fact["fact_id"] == fact_ids[0])
        candidates.append({
            "rule_id": rule_id,
            "canonical_section": PLACEMENT_POLICY[rule_id],
            "statement": primary["statement"],
            "interpretation": _OBSERVATION_INTERPRETATIONS[rule_id],
            "fact_ids": fact_ids,
            "source_refs": source_refs,
            "context": context,
            "required_disclosure_ids": dependencies or [],
        })

    registry = next((fact for fact in facts if fact["kind"] == "registry_assessment"), None)
    if registry:
        add("registry_screening", [registry["fact_id"]], registry["source_refs"], registry["context"])
    fields = evidence["company"]["registry_fields"]
    if any(fields.get(key) in (True, 1) for key in ("is_bankrupt", "is_under_liquidation", "is_under_forced_liquidation")):
        signal = next((fact for fact in facts if fact["kind"] == "registry_signals"), None)
        if signal:
            add("registry_distress", [signal["fact_id"]], signal["source_refs"], signal["context"])
    coverage = evidence["selection"].get("financial_coverage")
    coverage_fact = next((fact for fact in facts if fact["kind"] == "coverage"), None)
    if coverage_fact and coverage and coverage.get("retrieval_stale") is True:
        add("stale_retrieval", [coverage_fact["fact_id"]], coverage_fact["source_refs"], coverage_fact["context"], ["stale_retrieval"])
    if coverage_fact and coverage and coverage.get("historical") is True:
        add("historical_period", [coverage_fact["fact_id"]], coverage_fact["source_refs"], coverage_fact["context"], ["historical_period"])

    if mode == "financial":
        for index, metric in enumerate(evidence["metrics"]):
            fact = fact_for_ref(f"/metrics/{index}")
            if not fact:
                continue
            metric_id = str(metric.get("metric_id"))
            if metric.get("status") == "available" and f"metric.{metric_id}" in _OBSERVATION_INTERPRETATIONS:
                add(f"metric.{metric_id}", [fact["fact_id"]], fact["source_refs"], fact["context"])
            elif metric_id == "revenue_yoy" and metric.get("status") != "available":
                add("growth_unavailable", [fact["fact_id"]], fact["source_refs"], fact["context"])
        selected_id = next((key for key, record in evidence["financial_records"].items() if all(record.get(field) == evidence["selection"]["selected_period_identity"].get(field) for field in ("org_number", "period_start", "period_end", "account_type"))), None)
        selected = evidence["financial_records"].get(selected_id) if selected_id else None
        financial_fact = next((fact for fact in facts if fact["kind"] == "financial_record"), None)
        if selected and financial_fact:
            if _number(selected.get("operating_profit")) is not None and _number(selected.get("operating_profit")) < 0:
                add("operating_loss", [financial_fact["fact_id"]], [f"/financial_records/{selected_id}/operating_profit"], financial_fact["context"])
            if _number(selected.get("equity")) is not None and _number(selected.get("equity")) <= 0:
                add("nonpositive_equity", [financial_fact["fact_id"]], [f"/financial_records/{selected_id}/equity"], financial_fact["context"])
        assessment = evidence["assessments"]["financial"]
        assessment_fact = next((fact for fact in facts if fact["kind"] == "financial_assessment"), None)
        if assessment_fact:
            rule_id = "partial_assessment" if assessment.get("status") == "partial" else "inapplicable_assessment" if assessment.get("status") == "not_applicable" else "financial_assessment"
            dependency = {"partial_assessment": "partial_assessment", "inapplicable_assessment": "inapplicable_model"}.get(rule_id)
            add(rule_id, [assessment_fact["fact_id"]], assessment_fact["source_refs"], assessment_fact["context"], [dependency] if dependency else [])

    checksum = evidence["manifest"]["checksum"]["value"]
    instances = []
    for index, candidate in enumerate(candidates, 1):
        if not set(candidate["required_disclosure_ids"]) <= implications:
            raise ValueError(f"Observation {candidate['rule_id']} has an unavailable disclosure dependency.")
        seed = {"binding": checksum, "candidate": candidate}
        instances.append({"observation_id": f"O{index:03d}-{hashlib.sha256(canonical_json(seed)).hexdigest()[:12]}", **candidate})
    rules = {"version": MEMO_OBSERVATION_VERSION, "templates": _OBSERVATION_INTERPRETATIONS, "placement": placement_identity()}
    body = {
        "version": MEMO_OBSERVATION_VERSION,
        "catalogue_hash": hashlib.sha256(canonical_json(rules)).hexdigest(),
        "candidates": instances,
    }
    body["eligible_set_hash"] = hashlib.sha256(canonical_json(body)).hexdigest()
    return body


_EXECUTIVE_PRIORITY = (
    "registry_distress", "operating_loss", "nonpositive_equity", "growth_unavailable",
    "stale_retrieval", "historical_period", "partial_assessment", "inapplicable_assessment",
    "metric.ebit_margin", "metric.equity_ratio", "metric.revenue_yoy", "registry_screening",
)
_FINANCIAL_PRIORITY = (
    "operating_loss", "nonpositive_equity", "growth_unavailable", "metric.ebit_margin",
    "metric.equity_ratio", "metric.revenue_yoy", "metric.net_margin", "metric.debt_equity",
    "partial_assessment", "financial_assessment", "inapplicable_assessment",
)
_QUESTION_PRIORITY = (
    "investigate_registry_distress", "investigate_operating_loss", "investigate_nonpositive_equity",
    "confirm_reporting_currency", "confirm_comparison_currency", "reconcile_comparison_currencies",
    "reconcile_fiscal_year_ends", "refresh_cached_accounts", "obtain_recent_annual_accounts",
    "obtain_comparable_prior_year", "obtain_eligible_annual_accounts",
)


def build_fixed_order_selection(payload: Mapping) -> dict:
    """Select from the exact eligible sets using a frozen deterministic priority."""
    observations = payload["eligible_observations"]
    questions = payload["eligible_questions"]

    priorities = tuple(dict.fromkeys(_EXECUTIVE_PRIORITY + _FINANCIAL_PRIORITY))
    rank = {value: index for index, value in enumerate(priorities)}
    ordered = sorted(observations, key=lambda item: (rank.get(item["rule_id"], len(rank)), item["observation_id"]))
    observation_ids = [item["observation_id"] for item in ordered[:6]]
    question_rank = {value: index for index, value in enumerate(_QUESTION_PRIORITY)}
    question_ids = [item["question_id"] for item in sorted(questions, key=lambda item: (question_rank.get(item["rule_id"], len(question_rank)), item["question_id"]))[:5]]
    response = {
        "schema_version": MEMO_RESPONSE_VERSION,
        "status": "draft",
        "abstention_reason": None,
        "observation_ids": observation_ids,
        "follow_up_question_ids": question_ids,
    }
    policy = {
        "version": MEMO_FIXED_ORDER_VERSION,
        "observation_priority": list(priorities),
        "placement": placement_identity(),
        "question_priority": list(_QUESTION_PRIORITY),
        "stable_tie_break": "bound_instance_id",
        "limits": {"observations": 6, "questions": 5},
    }
    return {"response": response, "policy": policy, "policy_hash": hashlib.sha256(canonical_json(policy)).hexdigest()}
