"""Versioned, immutable financial screening policy. Ratios use fractions."""

from dataclasses import asdict, dataclass
import hashlib
import json
import math


@dataclass(frozen=True)
class ComponentPolicy:
    key: str
    label: str
    formula: str
    weight: float
    anchors: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class CapPolicy:
    key: str
    field: str
    lower: float | None
    upper: float
    upper_inclusive: bool
    maximum: float
    explanation: str
    provisional: bool = True


@dataclass(frozen=True)
class FinancialScorePolicy:
    version: str
    kind: str
    components: tuple[ComponentPolicy, ...]
    caps: tuple[CapPolicy, ...]
    full_required: tuple[str, ...]
    partial_required: tuple[str, ...]
    minimum_full_coverage: float
    historical_after_days: int
    refresh_after_days: int
    scope_preference: tuple[str, ...]
    excluded_nace_divisions: tuple[str, ...]
    require_valid_nace: bool
    withhold_future_periods: bool

    def __post_init__(self):
        keys = {c.key for c in self.components}
        if not self.version or self.kind not in ("canonical", "custom"):
            raise ValueError("A version and canonical/custom policy kind are required.")
        if keys != {"ebit_margin", "equity_ratio", "revenue_yoy"} or len(self.components) != len(keys):
            raise ValueError("Exactly the three supported score components are required.")
        if any(not math.isfinite(c.weight) or c.weight <= 0 for c in self.components) or not math.isclose(sum(c.weight for c in self.components), 100):
            raise ValueError("Positive component weights must sum to 100.")
        for c in self.components:
            if len(c.anchors) < 2 or any(not math.isfinite(v) for pair in c.anchors for v in pair):
                raise ValueError("Finite component anchors are required.")
            if c.anchors[0][1] != 0 or c.anchors[-1][1] != 100 or any(
                x1 >= x2 or not 0 <= y1 <= y2 <= 100
                for (x1, y1), (x2, y2) in zip(c.anchors, c.anchors[1:])
            ):
                raise ValueError("Anchors must increase in x and monotonically span scores 0–100.")
        if (not self.full_required or not self.partial_required
                or not set(self.full_required) <= keys
                or not set(self.partial_required) <= set(self.full_required)
                or not 0 < self.minimum_full_coverage <= 100):
            raise ValueError("Invalid coverage policy.")
        if self.historical_after_days < 0 or self.refresh_after_days < 0:
            raise ValueError("Freshness ages cannot be negative.")
        if not self.scope_preference or len(set(self.scope_preference)) != len(self.scope_preference) or not set(self.scope_preference) <= {"SELSKAP", "KONSERN"}:
            raise ValueError("Invalid account scope preference.")
        for cap in self.caps:
            if cap.field not in ("equity", "equity_ratio", "operating_profit") or not 0 <= cap.maximum <= 100:
                raise ValueError("Invalid cap field or maximum.")
            if not math.isfinite(cap.upper) or (cap.lower is not None and (not math.isfinite(cap.lower) or cap.lower >= cap.upper)):
                raise ValueError("Invalid cap boundaries.")

    @property
    def fingerprint(self) -> str:
        payload = json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()


CANONICAL_FINANCIAL_V1 = FinancialScorePolicy(
    version="financial-v1", kind="canonical",
    components=(
        ComponentPolicy("ebit_margin", "EBIT margin", "EBIT / revenue (positive revenue)", 45,
                        ((-.05, 0), (0, 20), (.05, 50), (.10, 75), (.20, 100))),
        ComponentPolicy("equity_ratio", "Equity / assets", "Equity / total assets (positive assets)", 35,
                        ((0, 0), (.10, 20), (.20, 50), (.30, 75), (.50, 100))),
        ComponentPolicy("revenue_yoy", "Revenue YoY growth", "Current / prior revenue - 1 (comparable consecutive full years)", 20,
                        ((-.20, 0), (-.10, 20), (0, 50), (.10, 75), (.20, 100))),
    ),
    caps=(
        CapPolicy("nonpositive_equity", "equity", None, 0, True, 25, "Equity is zero or negative."),
        CapPolicy("thin_equity", "equity_ratio", 0, .10, False, 59, "Equity/assets is above 0% but below 10%."),
        CapPolicy("operating_loss", "operating_profit", None, 0, False, 49, "EBIT is negative."),
    ),
    full_required=("ebit_margin", "equity_ratio", "revenue_yoy"),
    partial_required=("ebit_margin", "equity_ratio"), minimum_full_coverage=100,
    historical_after_days=730, refresh_after_days=90,
    scope_preference=("SELSKAP", "KONSERN"), excluded_nace_divisions=("64", "65", "66"),
    require_valid_nace=True, withhold_future_periods=True,
)


def validate_policy_identity(policy: FinancialScorePolicy) -> None:
    """Custom parameters may never masquerade as the canonical default."""
    if policy != CANONICAL_FINANCIAL_V1 and (
        policy.kind == "canonical" or policy.version == CANONICAL_FINANCIAL_V1.version
    ):
        raise ValueError("Changed parameters require a distinct custom policy version and kind.")
