"""Deterministic financial score over cached records; no UI, SQL or network IO."""

from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
import math
from typing import Iterable, Mapping

from src.financial_metrics import Metric, number, record_metrics, revenue_growth, record_coverage
from src.financial_policy import parse_date
from src.peer_comparison import annual_periods, nace_code
from src.financial_score_policy import CANONICAL_FINANCIAL_V1, FinancialScorePolicy, validate_policy_identity


@dataclass
class FinancialAssessment:
    policy_version: str
    policy_kind: str
    policy_fingerprint: str
    policy_parameters: dict
    as_of: str
    company: dict
    account_type: str | None = None
    status: str = "unavailable"
    reason: str = ""
    components: list[dict] = field(default_factory=list)
    coverage_weight: float = 0
    partial_points: float | None = None
    partial_maximum: float | None = None
    raw_score: float | None = None
    score: float | None = None
    caps: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    historical: bool = False
    eligible_for_current_ranking: bool = False
    evidence: list[dict] = field(default_factory=list)
    freshness: dict = field(default_factory=dict)


def anchor_score(value: float, anchors: tuple[tuple[float, float], ...]) -> float:
    if not math.isfinite(value):
        raise ValueError("Cannot score a non-finite metric.")
    if value <= anchors[0][0]:
        return anchors[0][1]
    for (left, low), (right, high) in zip(anchors, anchors[1:]):
        if value <= right:
            return low + (value - left) / (right - left) * (high - low)
    return anchors[-1][1]


def assess_financials(
    company: Mapping, records: Iterable[Mapping], *, account_type: str | None = None,
    as_of: date | None = None, policy: FinancialScorePolicy = CANONICAL_FINANCIAL_V1,
) -> FinancialAssessment:
    validate_policy_identity(policy)
    today = as_of or datetime.now(timezone.utc).date()
    result = FinancialAssessment(policy.version, policy.kind, policy.fingerprint, asdict(policy),
                                 today.isoformat(), {key: company.get(key) for key in
                                 ("org_number", "name", "nace_code", "is_bankrupt", "is_under_liquidation", "is_under_forced_liquidation")})
    code = nace_code(company.get("nace_code"))
    if policy.require_valid_nace and code is None:
        result.reason = "A valid primary NACE code is required to establish model applicability."
        return result
    if code and code[:2] in policy.excluded_nace_divisions:
        result.status, result.reason = "not_applicable", "Financial-sector NACE divisions are outside this operating-company model."
        return result
    rows = [dict(row) for row in records]
    if any(str(row.get("org_number")) != str(company.get("org_number")) for row in rows):
        raise ValueError("Financial records must belong to the assessed company.")
    if account_type is not None and account_type not in policy.scope_preference:
        raise ValueError("Unsupported account scope.")
    histories = {scope: annual_periods(rows, scope) for scope in policy.scope_preference}
    scope = account_type or next((scope for scope in policy.scope_preference if histories[scope]), None)
    result.account_type = scope
    if scope is None or not histories[scope]:
        result.reason = "No valid full-year accounts are cached for this scope."
        return result
    history = histories[scope]
    year = max(history)
    current, previous = history[year], history.get(year - 1)
    evidence_fields = ("org_number", "period_start", "period_end", "account_type", "currency", "revenue",
                       "operating_profit", "annual_result", "equity", "total_assets", "total_debt",
                       "source", "source_record_id", "retrieved_at")
    result.evidence = [{key: row.get(key) for key in evidence_fields} for row in (current, previous) if row is not None]
    end = parse_date(current["period_end"])
    if policy.withhold_future_periods and end > today:
        result.reason = "The latest full-year period ends in the future; assessment withheld."
        return result
    result.freshness = record_coverage(current, as_of=today)
    age = result.freshness["period_age_days"]
    result.historical = age is not None and age > policy.historical_after_days
    if result.historical:
        result.warnings.append("Historical assessment: accounting period exceeds the policy age limit.")
    cache_age = result.freshness["retrieval_age_days"]
    if cache_age is None:
        result.warnings.append("Retrieval age is unknown or invalid; refresh status cannot be established.")
    elif cache_age > policy.refresh_after_days:
        result.warnings.append("Refresh advised: retrieval age exceeds the policy limit. No points deducted.")
    if any(row.get("account_type") == scope and (day := parse_date(row.get("period_end"))) and day > end for row in rows):
        result.warnings.append("Newer non-annual records exist and are excluded from this annual assessment.")
    net = number(current.get("annual_result"))
    if net is not None and net < 0:
        result.warnings.append("Reported net loss: investigate financing, taxes and other non-operating effects.")
    if any(company.get(key) in (True, 1) for key in ("is_bankrupt", "is_under_liquidation", "is_under_forced_liquidation")):
        result.warnings.append("Registry distress flag is active. Historical financial results do not override it.")
    metrics = record_metrics(current)
    metrics["revenue_yoy"] = revenue_growth(previous, current) if previous else Metric(None, "Prior comparable full year is not cached.")
    for component in policy.components:
        metric = metrics[component.key]
        normalized = anchor_score(metric.value, component.anchors) if metric.value is not None else None
        result.components.append({**asdict(component), "value": metric.value, "reason": metric.reason,
                                  "component_score": normalized,
                                  "points": None if normalized is None else normalized * component.weight / 100})
    available = {c["key"] for c in result.components if c["points"] is not None}
    result.coverage_weight = math.fsum(c["weight"] for c in result.components if c["key"] in available)
    for cap in policy.caps:
        value = metrics["equity_ratio"].value if cap.field == "equity_ratio" else number(current.get(cap.field))
        if value is not None and (cap.lower is None or value > cap.lower) and (
            value <= cap.upper if cap.upper_inclusive else value < cap.upper
        ):
            result.caps.append(asdict(cap))
    if set(policy.full_required) <= available and result.coverage_weight >= policy.minimum_full_coverage:
        result.status = "full"
        result.raw_score = math.fsum(c["points"] for c in result.components if c["points"] is not None)
        result.score = min([result.raw_score, *[cap["maximum"] for cap in result.caps]])
        result.eligible_for_current_ranking = not result.historical and policy.kind == "canonical"
    elif set(policy.partial_required) <= available:
        result.status = "partial"
        result.reason = "Overall score unavailable: " + "; ".join(c["reason"] for c in result.components if c["points"] is None)
        result.partial_points = math.fsum(c["points"] for c in result.components if c["points"] is not None)
        result.partial_maximum = result.coverage_weight
    else:
        result.reason = "Required profitability or balance-sheet information is unavailable; components only."
    return result
