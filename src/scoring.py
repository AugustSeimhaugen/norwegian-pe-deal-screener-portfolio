"""Deterministic registry-only PE attractiveness scoring.

The score follows the five dimensions in ``PROJECT_SPEC.md`` and intentionally
uses only fields already imported from Brreg. It is a transparent sourcing
heuristic, not an investment recommendation or a proxy for financial diligence.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Mapping


STATUS_MAX_POINTS = 30
COMPANY_TYPE_MAX_POINTS = 20
AGE_MAX_POINTS = 20
INDUSTRY_MAX_POINTS = 20
OPERATIONAL_MAX_POINTS = 10
DISTRESS_SCORE_CAP = 20
NEUTRAL_INDUSTRY_SCORE = 10


# These values are deliberately module-level and easy to revise. A caller can
# also pass a different dictionary to calculate_registry_score().
DEFAULT_NACE_ATTRACTIVENESS_SCORES: dict[str, int] = {
    "62": 20,  # Computer programming, consultancy, and related activities
    "63": 18,  # Information service activities
    "69": 14,  # Legal and accounting activities
    "70": 16,  # Head-office and management consultancy activities
    "71": 16,  # Architecture, engineering, and technical testing
    "72": 18,  # Scientific research and development
    "73": 14,  # Advertising and market research
    "74": 14,  # Other professional, scientific, and technical activities
    "78": 16,  # Employment activities
    "86": 16,  # Human health activities
}


LEGAL_FORM_SCORES: dict[str, int] = {
    "AS": 20,
    "ASA": 15,
    "NUF": 12,
    "SA": 10,
    "BA": 10,
    "ANS": 8,
    "DA": 8,
    "ENK": 5,
}
DEFAULT_KNOWN_LEGAL_FORM_SCORE = 8


@dataclass(frozen=True)
class ScoreComponent:
    """One visible contribution to a registry screening score."""

    key: str
    label: str
    points: int
    explanation: str


@dataclass(frozen=True)
class RegistryScore:
    """Total score and the complete, auditable component breakdown."""

    total_score: int
    components: tuple[ScoreComponent, ...]
    is_distressed: bool
    uncapped_score: int
    score_cap: int | None

    @property
    def breakdown_text(self) -> str:
        """Return a compact explanation suitable for CSV exports."""

        return "; ".join(
            f"{component.label}: {component.points:+d} ({component.explanation})"
            for component in self.components
        )


def _registry_flag(value: object) -> bool | None:
    """Normalize common database/CSV boolean representations."""

    if value is None:
        return None
    try:
        if value != value:  # NaN and pandas.NA-like values
            return None
    except TypeError:
        return None

    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "ja"}:
            return True
        if normalized in {"0", "false", "no", "nei"}:
            return False
        return None
    if value in (0, False):
        return False
    if value in (1, True):
        return True
    return None


def _clean_text(value: object) -> str:
    if value is None:
        return ""
    try:
        if value != value:
            return ""
    except TypeError:
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"nan", "<na>", "none"} else text


def _coerce_reference_date(value: date | datetime | str | None) -> date:
    if value is None:
        return date.today()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError as error:
        raise ValueError(f"Unsupported score reference date: {value}") from error


def _coerce_registered_date(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = _clean_text(value)
    if not text:
        return None
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def _completed_years(registered_date: date, reference_date: date) -> int | None:
    if registered_date > reference_date:
        return None
    return reference_date.year - registered_date.year - (
        (reference_date.month, reference_date.day)
        < (registered_date.month, registered_date.day)
    )


def _age_component(company: Mapping[str, object], reference_date: date) -> ScoreComponent:
    registered_date = _coerce_registered_date(company.get("registered_date"))
    if registered_date is None:
        return ScoreComponent(
            key="age",
            label="Company age",
            points=0,
            explanation="Registration date is missing or invalid.",
        )

    age_years = _completed_years(registered_date, reference_date)
    if age_years is None:
        return ScoreComponent(
            key="age",
            label="Company age",
            points=0,
            explanation="Registration date is later than the score reference date.",
        )
    if age_years < 1:
        points = 5
        tier = "less than 1 year old"
    elif age_years < 3:
        points = 10
        tier = "1–3 years old"
    elif age_years < 10:
        points = 18
        tier = "3–10 years old"
    else:
        points = 20
        tier = "at least 10 years old"
    return ScoreComponent(
        key="age",
        label="Company age",
        points=points,
        explanation=(
            f"Registered {registered_date.isoformat()}; {tier} as of "
            f"{reference_date.isoformat()}."
        ),
    )


def _industry_component(
    company: Mapping[str, object],
    industry_scores: Mapping[str, int],
) -> ScoreComponent:
    nace_code = _clean_text(company.get("nace_code"))
    normalized_scores: dict[str, int] = {}
    for raw_prefix, raw_points in industry_scores.items():
        prefix = str(raw_prefix).strip()
        points = int(raw_points)
        if points != raw_points or not 0 <= points <= INDUSTRY_MAX_POINTS:
            raise ValueError(
                f"NACE attractiveness score for {raw_prefix!r} must be 0–20."
            )
        if prefix:
            normalized_scores[prefix] = points

    matched_prefix = next(
        (
            prefix
            for prefix in sorted(normalized_scores, key=len, reverse=True)
            if nace_code.startswith(prefix)
        ),
        None,
    )
    if matched_prefix is not None:
        points = normalized_scores[matched_prefix]
        explanation = (
            f"NACE {nace_code} matched configured prefix {matched_prefix}."
        )
    elif nace_code:
        points = NEUTRAL_INDUSTRY_SCORE
        explanation = f"NACE {nace_code} has no configured prefix; neutral score."
    else:
        points = NEUTRAL_INDUSTRY_SCORE
        explanation = "NACE code is missing; neutral industry score."

    return ScoreComponent(
        key="industry",
        label="Industry attractiveness",
        points=points,
        explanation=explanation,
    )


def calculate_registry_score(
    company: Mapping[str, object],
    *,
    as_of_date: date | datetime | str | None = None,
    industry_scores: Mapping[str, int] | None = None,
) -> RegistryScore:
    """Calculate the specification's 0–100 registry screening heuristic.

    The five dimensions are registry status (30), company type (20), age (20),
    configurable NACE attractiveness (20), and operational signals (10). If any
    distress flag is active, the final total is capped at 20. The optional date
    and NACE mapping make the calculation reproducible and configurable in tests
    or future deployments.
    """

    reference_date = _coerce_reference_date(as_of_date)
    components: list[ScoreComponent] = []

    distress_fields = (
        ("is_bankrupt", "bankruptcy"),
        ("is_under_liquidation", "liquidation"),
        ("is_under_forced_liquidation", "forced liquidation"),
    )
    distress_values = {
        label: _registry_flag(company.get(field))
        for field, label in distress_fields
    }
    active_distress = [
        label for label, flag in distress_values.items() if flag is True
    ]
    is_distressed = bool(active_distress)
    confirmed_clear = all(flag is False for flag in distress_values.values())
    status_points = STATUS_MAX_POINTS if confirmed_clear else 0
    if confirmed_clear:
        status_explanation = "All imported distress flags are confirmed false."
    elif is_distressed:
        status_explanation = f"Active distress flag(s): {', '.join(active_distress)}."
    else:
        status_explanation = "One or more distress flags are unknown."
    components.append(
        ScoreComponent(
            key="status",
            label="Registry status",
            points=status_points,
            explanation=status_explanation,
        )
    )

    legal_form = _clean_text(company.get("org_form_code")).upper()
    if legal_form:
        company_type_points = LEGAL_FORM_SCORES.get(
            legal_form, DEFAULT_KNOWN_LEGAL_FORM_SCORE
        )
        type_explanation = (
            f"Legal form {legal_form} receives {company_type_points}/20 points."
        )
    else:
        company_type_points = 0
        type_explanation = "Legal form is unknown."
    components.append(
        ScoreComponent(
            key="company_type",
            label="Company type",
            points=company_type_points,
            explanation=type_explanation,
        )
    )

    components.append(_age_component(company, reference_date))
    components.append(
        _industry_component(
            company,
            (
                industry_scores
                if industry_scores is not None
                else DEFAULT_NACE_ATTRACTIVENESS_SCORES
            ),
        )
    )

    vat_registered = _registry_flag(company.get("is_vat_registered"))
    employer_signal = _registry_flag(company.get("is_employer"))
    has_website = bool(_clean_text(company.get("website")))
    operational_points = (
        (4 if vat_registered is True else 0)
        + (4 if employer_signal is True else 0)
        + (2 if has_website else 0)
    )
    operational_details = (
        f"VAT {'+4' if vat_registered is True else '+0'}, "
        f"employee signal {'+4' if employer_signal is True else '+0'}, "
        f"website {'+2' if has_website else '+0'}."
    )
    components.append(
        ScoreComponent(
            key="operational_signals",
            label="Operational signals",
            points=operational_points,
            explanation=operational_details,
        )
    )

    uncapped_score = sum(component.points for component in components)
    score_cap = DISTRESS_SCORE_CAP if is_distressed else None
    total_score = min(uncapped_score, score_cap) if score_cap else uncapped_score
    if score_cap is not None:
        cap_adjustment = total_score - uncapped_score
        components.append(
            ScoreComponent(
                key="distress_cap",
                label="Distress score cap",
                points=cap_adjustment,
                explanation=(
                    f"Active distress limits the total to at most {score_cap}/100; "
                    f"uncapped score was {uncapped_score}/100."
                ),
            )
        )

    return RegistryScore(
        total_score=max(0, min(100, total_score)),
        components=tuple(components),
        is_distressed=is_distressed,
        uncapped_score=uncapped_score,
        score_cap=score_cap,
    )
