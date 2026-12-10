from __future__ import annotations

from datetime import date

import pytest

from src.scoring import calculate_registry_score


REFERENCE_DATE = date(2026, 8, 28)


def component_points(score, key: str) -> int:
    return next(component.points for component in score.components if component.key == key)


def active_company(**values) -> dict[str, object]:
    company: dict[str, object] = {
        "org_form_code": "AS",
        "registered_date": "2010-01-01",
        "nace_code": "62.010",
        "is_vat_registered": 1,
        "is_employer": True,
        "website": "https://example.no",
        "is_bankrupt": 0,
        "is_under_liquidation": False,
        "is_under_forced_liquidation": "false",
    }
    company.update(values)
    return company


def test_fully_positive_active_as_scores_100_across_five_dimensions() -> None:
    score = calculate_registry_score(active_company(), as_of_date=REFERENCE_DATE)

    assert score.total_score == 100
    assert score.uncapped_score == 100
    assert score.score_cap is None
    assert score.is_distressed is False
    assert {component.key: component.points for component in score.components} == {
        "status": 30,
        "company_type": 20,
        "age": 20,
        "industry": 20,
        "operational_signals": 10,
    }


@pytest.mark.parametrize(
    ("legal_form", "expected_points"),
    [
        ("AS", 20),
        ("ASA", 15),
        ("NUF", 12),
        ("SA", 10),
        ("ANS", 8),
        ("ENK", 5),
        ("STF", 8),
        (None, 0),
    ],
)
def test_company_type_uses_graduated_legal_form_scores(
    legal_form: str | None,
    expected_points: int,
) -> None:
    score = calculate_registry_score(
        active_company(org_form_code=legal_form),
        as_of_date=REFERENCE_DATE,
    )

    assert component_points(score, "company_type") == expected_points


@pytest.mark.parametrize(
    ("registered_date", "expected_points"),
    [
        ("2026-03-01", 5),
        ("2025-08-28", 10),
        ("2024-08-28", 10),
        ("2023-08-28", 18),
        ("2021-08-28", 18),
        ("2016-08-28", 20),
        (None, 0),
        ("not-a-date", 0),
        ("2027-01-01", 0),
    ],
)
def test_age_scoring_uses_specification_tiers(
    registered_date: str | None,
    expected_points: int,
) -> None:
    score = calculate_registry_score(
        active_company(registered_date=registered_date),
        as_of_date=REFERENCE_DATE,
    )

    assert component_points(score, "age") == expected_points


def test_industry_scoring_is_configurable_and_uses_longest_prefix() -> None:
    configured_scores = {"62": 14, "62.01": 19, "86": 17}

    matched = calculate_registry_score(
        active_company(nace_code="62.010"),
        as_of_date=REFERENCE_DATE,
        industry_scores=configured_scores,
    )
    neutral = calculate_registry_score(
        active_company(nace_code="99.999"),
        as_of_date=REFERENCE_DATE,
        industry_scores=configured_scores,
    )
    missing = calculate_registry_score(
        active_company(nace_code=None),
        as_of_date=REFERENCE_DATE,
        industry_scores=configured_scores,
    )
    no_configured_prefixes = calculate_registry_score(
        active_company(nace_code="62.010"),
        as_of_date=REFERENCE_DATE,
        industry_scores={},
    )

    assert component_points(matched, "industry") == 19
    assert "prefix 62.01" in matched.breakdown_text
    assert component_points(neutral, "industry") == 10
    assert component_points(missing, "industry") == 10
    assert component_points(no_configured_prefixes, "industry") == 10


def test_invalid_industry_configuration_is_rejected() -> None:
    with pytest.raises(ValueError, match="must be 0–20"):
        calculate_registry_score(
            active_company(),
            as_of_date=REFERENCE_DATE,
            industry_scores={"62": 21},
        )


def test_operational_signals_total_10_with_visible_subweights() -> None:
    score = calculate_registry_score(
        active_company(
            is_vat_registered=1,
            is_employer=0,
            website="example.no",
        ),
        as_of_date=REFERENCE_DATE,
    )
    operational = next(
        component
        for component in score.components
        if component.key == "operational_signals"
    )

    assert operational.points == 6
    assert "VAT +4" in operational.explanation
    assert "employee signal +0" in operational.explanation
    assert "website +2" in operational.explanation


@pytest.mark.parametrize(
    "distress_field",
    [
        "is_bankrupt",
        "is_under_liquidation",
        "is_under_forced_liquidation",
    ],
)
def test_any_distress_flag_caps_the_total_at_20(distress_field: str) -> None:
    company = active_company(**{distress_field: 1})

    score = calculate_registry_score(company, as_of_date=REFERENCE_DATE)

    assert score.is_distressed is True
    assert score.uncapped_score == 70
    assert score.total_score == 20
    assert score.score_cap == 20
    assert component_points(score, "status") == 0
    assert component_points(score, "distress_cap") == -50
    assert "limits the total to at most 20/100" in score.breakdown_text


def test_unknown_fields_receive_only_neutral_industry_points() -> None:
    score = calculate_registry_score({}, as_of_date=REFERENCE_DATE)

    assert score.total_score == 10
    assert score.is_distressed is False
    assert score.score_cap is None
    assert {component.key: component.points for component in score.components} == {
        "status": 0,
        "company_type": 0,
        "age": 0,
        "industry": 10,
        "operational_signals": 0,
    }


def test_score_is_deterministic_for_explicit_reference_date() -> None:
    company = active_company()

    first = calculate_registry_score(company, as_of_date="2026-08-28")
    second = calculate_registry_score(company, as_of_date=REFERENCE_DATE)

    assert first == second
