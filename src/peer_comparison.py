"""Pure cached-peer selection and statistics. No SQL, Streamlit or network IO."""

from collections import Counter, defaultdict
from dataclasses import dataclass
import math
import re
from typing import Iterable, Mapping

from src.financial_metrics import Metric, currency_code, number, record_metrics, revenue_growth
from src.financial_policy import account_order_key, parse_date, period_kind


METRIC_LABELS = {
    "revenue": "Revenue", "revenue_yoy": "Revenue YoY growth",
    "ebit_margin": "EBIT margin", "net_margin": "Net margin",
    "equity_ratio": "Equity ratio", "debt_equity": "Debt / equity",
}
MIN_PERCENTILE_PEERS = 3


def nace_code(value: object) -> str | None:
    """Match the five-digit primary NACE code stored by the registry importer."""
    code = value.strip() if isinstance(value, str) else ""
    return code if re.fullmatch(r"[0-9]{2}\.[0-9]{3}", code) else None


@dataclass(frozen=True)
class PeerCohort:
    target_org: str
    target_nace: str
    year: int
    account_type: str = "SELSKAP"
    industry_level: str = "exact"
    population: str = "cached"

    def __post_init__(self):
        if nace_code(self.target_nace) is None:
            raise ValueError("A valid target NACE industry code is required.")
        if self.account_type not in ("SELSKAP", "KONSERN"):
            raise ValueError("Choose SELSKAP or KONSERN accounts.")
        if self.industry_level not in ("exact", "division"):
            raise ValueError("Choose exact industry or division.")
        if self.population not in ("cached", "shortlist"):
            raise ValueError("Choose cached or shortlist population.")
        if isinstance(self.year, bool) or not isinstance(self.year, int) or not 2 <= self.year <= 9999:
            raise ValueError("A valid period-end year is required.")

    def candidate_reason(self, org: str, registry_org: object, industry: object, shortlisted: bool) -> str:
        """First applicable company-level exclusion; also used by SQLite's reader."""
        if org == self.target_org:
            return "Target company"
        if self.population == "shortlist" and not shortlisted:
            return "Not shortlisted"
        if registry_org is None:
            return "No current registry row"
        code = nace_code(industry)
        if code is None:
            return "Missing/invalid primary NACE"
        target = nace_code(self.target_nace)
        matches = code == target if self.industry_level == "exact" else code[:2] == target[:2]
        return "Eligible industry" if matches else "Outside selected industry"


def annual_periods(records: Iterable[Mapping], account_type: str) -> dict[int, dict]:
    """One full-year period per end-calendar-year, ranked by the shared policy.

    Call for one company only. The cache already resolves exact-identity amendments;
    alternative full-year periods and repeated rows cannot create extra peers.
    """
    rows = [dict(row) for row in records if row.get("account_type") == account_type]
    if len({row.get("org_number") for row in rows}) > 1:
        raise ValueError("Annual periods must belong to one company.")
    selected = {}
    for row in sorted(rows, key=account_order_key):
        if period_kind(row) == "Full year":
            selected.setdefault(parse_date(row["period_end"]).year, row)
    return selected


def period_metrics(current: Mapping, previous: Mapping | None) -> dict[str, Metric]:
    revenue = number(current.get("revenue"))
    return {
        "revenue": Metric(revenue, "" if revenue is not None else "Revenue is missing or invalid."),
        "revenue_yoy": revenue_growth(previous, current) if previous else Metric(None, "Prior full year is not cached."),
        **record_metrics(current),
    }


def quantile(values: list[float], probability: float) -> float | None:
    """Linear interpolation at (n - 1) * p; no rounding before calculation."""
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    low, high = math.floor(position), math.ceil(position)
    weight = position - low
    return number(ordered[low] * (1 - weight) + ordered[high] * weight)


@dataclass(frozen=True)
class PeerStatistic:
    target: Metric
    median: float | None
    lower_quartile: float | None
    upper_quartile: float | None
    percentile: float | None
    valid_peers: int
    exclusions: dict[str, int]


def summarize_metric(target: Metric, peers: list[Metric]) -> PeerStatistic:
    valid = [value for item in peers if (value := number(item.value)) is not None]
    excluded = Counter(item.reason or "Missing/invalid metric" for item in peers if number(item.value) is None)
    target_value = number(target.value)
    percentile = None
    if target_value is not None and len(valid) >= MIN_PERCENTILE_PEERS:
        # Midrank empirical percentile, exact numeric ties, target excluded from n.
        percentile = 100 * (sum(value < target_value for value in valid)
                            + .5 * sum(value == target_value for value in valid)) / len(valid)
    return PeerStatistic(target, quantile(valid, .5), quantile(valid, .25),
                         quantile(valid, .75), percentile, len(valid), dict(excluded))


@dataclass
class PeerComparison:
    cohort: PeerCohort
    target: dict
    peers: list[dict]
    statistics: dict[str, PeerStatistic]
    excluded_companies: dict[str, int]
    excluded_periods: dict[str, int]


def compare_peers(
    cohort: PeerCohort, target_records: Iterable[Mapping], candidates: Iterable[Mapping],
    financial_records: Iterable[Mapping], *, initial_exclusions: Mapping[str, int] | None = None,
) -> PeerComparison:
    """Select peers and compute six independent benchmarks, never a composite score.

    Candidate input has one metadata row per cached company. Exclusions are
    sequential company counts; period and metric exclusions are separate units.
    """
    target_history = annual_periods(target_records, cohort.account_type)
    target = target_history.get(cohort.year)
    if target is None or target.get("org_number") != cohort.target_org:
        raise ValueError("The target has no full-year record for this scope and year.")
    target = {**target, "metrics": period_metrics(target, target_history.get(cohort.year - 1))}
    histories = defaultdict(list)
    for record in financial_records:
        histories[str(record["org_number"])].append(record)
    excluded = Counter(initial_exclusions or {})
    skipped_periods = Counter()
    peers, seen = [], set()
    for company in sorted(candidates, key=lambda item: str(item["org_number"])):
        org = str(company["org_number"])
        if org in seen:
            continue
        seen.add(org)
        reason = cohort.candidate_reason(org, company.get("registry_org"),
                                         company.get("nace_code"), bool(company.get("shortlisted")))
        if reason != "Eligible industry":
            excluded[reason] += 1
            continue
        records = [row for row in histories[org] if row.get("account_type") == cohort.account_type]
        year_records = [row for row in records if (end := parse_date(row.get("period_end"))) and end.year == cohort.year]
        annual = annual_periods(records, cohort.account_type)
        chosen = annual.get(cohort.year)
        for row in records:
            end = parse_date(row.get("period_end"))
            if end is None or end.year == cohort.year:
                kind = period_kind(row)
                if kind != "Full year":
                    skipped_periods[kind] += 1
        skipped_periods["Alternative full-year records"] += max(
            0, sum(period_kind(row) == "Full year" for row in year_records) - 1,
        )
        if chosen is None:
            if not records:
                reason = "No selected account scope"
            elif not year_records and any(parse_date(row.get("period_end")) for row in records):
                reason = "No period ending in selected year"
            elif any(period_kind(row) in ("Stub period", "Extended period") for row in year_records):
                reason = "No full-year period (stub/extended present)"
            else:
                reason = "No eligible period; dates invalid"
            excluded[reason] += 1
            continue
        metrics = period_metrics(chosen, annual.get(cohort.year - 1))
        target_currency, peer_currency = currency_code(target.get("currency")), currency_code(chosen.get("currency"))
        if target_currency is None or peer_currency != target_currency:
            metrics["revenue"] = Metric(None, "Revenue currency differs or is unknown.")
        peers.append({**chosen, "name": company.get("name"), "nace_code": company.get("nace_code"), "metrics": metrics})
    statistics = {field: summarize_metric(target["metrics"][field], [row["metrics"][field] for row in peers])
                  for field in METRIC_LABELS}
    return PeerComparison(cohort, target, peers, statistics, dict(excluded),
                          {key: value for key, value in skipped_periods.items() if value})
