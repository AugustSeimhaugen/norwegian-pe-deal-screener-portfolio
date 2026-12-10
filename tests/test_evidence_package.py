"""Phase 3C evidence package contract tests using invented local data only."""

from copy import deepcopy
from datetime import date, datetime, timezone
import io
import json
import sqlite3
import zipfile

import pandas as pd
import pytest

from src.database import COMPANY_COLUMNS, replace_companies, upsert_financials
from src.evidence_package import (
    FrozenSnapshot, build_evidence, canonical_json, capture_snapshot, evidence_checksum,
    generate_package, render_html, validate_evidence, verify_checksum,
)


AS_OF = date(2026, 9, 28)
GENERATED = datetime(2026, 9, 28, 12, 34, 56, tzinfo=timezone.utc)
BUILD = {"revision": "synthetic", "working_tree_clean": True, "reproducibility_status": "recorded_revision"}


def company(**changes):
    row = dict.fromkeys(COMPANY_COLUMNS)
    row.update(
        org_number="123456789", name="Fjord Verksted AS", org_form_code="AS",
        org_form_description="Aksjeselskap", municipality="Bergen",
        municipality_number="4601", county="Vestland", county_number="46",
        nace_code="33.120", nace_description="Repair of machinery",
        registered_date="2010-01-01", is_vat_registered=1, is_employer=1,
        is_bankrupt=0, is_under_liquidation=0, is_under_forced_liquidation=0,
        website="https://fjord.example", last_updated_at="2026-09-20T10:00:00+00:00",
    )
    row.update(changes)
    return row


def record(year=2025, **changes):
    row = {
        "org_number": "123456789", "period_start": f"{year}-01-01",
        "period_end": f"{year}-12-31", "accounting_year": year,
        "account_type": "SELSKAP", "currency": "NOK", "revenue": 50_000_000,
        "operating_profit": 4_000_000, "annual_result": 2_500_000,
        "total_assets": 40_000_000, "equity": 12_000_000,
        "short_term_debt": 8_000_000, "long_term_debt": 20_000_000,
        "total_debt": 28_000_000, "interest_expense": None, "employees": None,
        "source_record_id": f"synthetic-{year}", "source": "brreg_regnskapsregister",
        "retrieved_at": "2026-09-20T00:00:00+00:00", "raw_json": None,
    }
    row.update(changes)
    return row


def snapshot(records=(), company_row=None):
    return FrozenSnapshot(company_row or company(), {"last_imported_at": "2026-09-18T00:00:00+00:00"}, tuple(records))


def build(records=(record(),), company_row=None, scope="SELSKAP"):
    return build_evidence(
        snapshot(records, company_row), requested_scope=scope,
        generated_at=GENERATED, assessment_date=AS_OF, package_id="package-test",
        build_identity=BUILD,
    )


def metric(evidence, key):
    return next(item for item in evidence["metrics"] if item["metric_id"] == key)


def test_worked_example_matches_approved_results_and_partial_semantics():
    evidence = build()
    assert evidence["assessments"]["registry"]["total_score"] == 90
    assert metric(evidence, "ebit_margin")["value"] == pytest.approx(.08)
    assert metric(evidence, "net_margin")["value"] == pytest.approx(.05)
    assert metric(evidence, "equity_ratio")["value"] == pytest.approx(.30)
    assert metric(evidence, "debt_equity")["value"] == pytest.approx(28 / 12)
    assert metric(evidence, "revenue_yoy")["value"] is None
    assessment = evidence["assessments"]["financial"]
    assert assessment["status"] == "partial"
    assert assessment["partial_points"] == pytest.approx(55.5)
    assert assessment["partial_maximum"] == 80
    assert assessment["score"] is None
    assert any(item["rule_id"] == "growth.missing_prior" for item in evidence["observations"])


def test_registry_only_package_is_useful_and_explicit():
    evidence = build(records=(), scope=None)
    assert evidence["selection"]["selected_period_identity"] is None
    assert evidence["financial_records"] == {}
    assert evidence["metrics"] == []
    assert evidence["assessments"]["registry"]["total_score"] == 90
    assert evidence["assessments"]["financial"]["status"] == "unavailable"
    assert any(item["rule_id"] == "accounts.missing_full_year" for item in evidence["observations"])
    assert "registry-only" not in render_html(evidence).lower() or "no eligible full-year" in render_html(evidence).lower()


def test_scope_currency_comparability_zeros_and_invalid_denominators():
    prior = record(2024, currency="EUR")
    current = record(revenue=0, total_assets=0, equity=0, total_debt=0)
    evidence = build((current, prior))
    assert metric(evidence, "ebit_margin")["value"] is None
    assert metric(evidence, "equity_ratio")["value"] is None
    assert metric(evidence, "debt_equity")["value"] is None
    assert metric(evidence, "revenue_yoy")["value"] is None
    assert evidence["financial_records"]["selskap-20251231-20250101"]["revenue"] == 0
    assert any(item["rule_id"] == "financial.nonpositive_equity" for item in evidence["observations"])


def test_distress_caps_sector_applicability_and_negative_signals_are_preserved():
    distressed = company(is_bankrupt=1, nace_code="64.200")
    evidence = build((record(operating_profit=-1, equity=-1),), company_row=distressed)
    registry = evidence["assessments"]["registry"]
    assert registry["score_cap"] == 20 and registry["total_score"] <= 20
    assert evidence["assessments"]["financial"]["status"] == "not_applicable"
    rules = {item["rule_id"] for item in evidence["observations"]}
    assert {"registry.active_distress", "financial.negative_ebit", "financial.nonpositive_equity"} <= rules


def test_newer_stub_is_disclosed_but_does_not_replace_annual_selection():
    stub = record(2026, period_start="2026-01-01", period_end="2026-06-30")
    evidence = build((stub, record()))
    assert evidence["selection"]["selected_period_identity"]["period_end"] == "2025-12-31"
    assert evidence["selection"]["newer_nonannual_periods"][0]["period_end"] == "2026-06-30"
    assert all(row["period_end"] != "2026-06-30" for row in evidence["financial_records"].values())


def test_future_full_year_is_selected_and_assessment_withheld_without_fallback():
    future = record(2027, retrieved_at="2026-09-20T00:00:00+00:00")
    evidence = build((future, record()))
    assert evidence["selection"]["selected_period_identity"]["period_end"] == "2027-12-31"
    assert evidence["assessments"]["financial"]["status"] == "unavailable"
    assert "future" in evidence["assessments"]["financial"]["reason"].lower()


def test_schema_canonical_checksum_and_tamper_detection():
    evidence = build()
    validate_evidence(evidence)
    assert verify_checksum(evidence)
    assert b"\n" not in canonical_json(evidence)
    tampered = deepcopy(evidence)
    tampered["company"]["legal_name"] = "Changed"
    assert not verify_checksum(tampered)
    with pytest.raises(ValueError, match="checksum"):
        validate_evidence(tampered)


def test_zip_has_exact_files_and_html_is_offline_and_escapes_source_text():
    unsafe = company(name='<script src="https://evil.example/x.js">x</script>', website="javascript:alert(1)")
    package = generate_package(
        snapshot((record(),), unsafe), requested_scope="SELSKAP", generated_at=GENERATED,
        assessment_date=AS_OF, package_id="package-test", build_identity=BUILD,
    )
    with zipfile.ZipFile(io.BytesIO(package.zip_bytes)) as archive:
        assert len(archive.namelist()) == 2
        assert {name.rsplit("/", 1)[-1] for name in archive.namelist()} == {"brief.html", "evidence.json"}
        exported = json.loads(archive.read(next(name for name in archive.namelist() if name.endswith("evidence.json"))))
    assert exported == package.evidence
    assert "<script" not in package.html.lower()
    assert "javascript:" not in package.html.lower()
    assert "<img" not in package.html.lower()
    assert "<link" not in package.html.lower()
    assert package.evidence["manifest"]["package_id"] in package.html
    assert package.evidence["manifest"]["checksum"]["value"] in package.html


def test_read_only_capture_uses_local_schema_and_omits_raw_json(tmp_path, monkeypatch):
    db_path = tmp_path / "evidence.sqlite3"
    replace_companies([pd.DataFrame([company()])], "2026-09-18T00:00:00+00:00", db_path)
    upsert_financials([record(raw_json='{"secret":"excluded"}')], db_path)
    statements = []
    original = sqlite3.connect

    def traced_connect(*args, **kwargs):
        connection = original(*args, **kwargs)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(sqlite3, "connect", traced_connect)
    captured = capture_snapshot("123456789", db_path)
    assert captured.company["name"] == "Fjord Verksted AS"
    assert "raw_json" not in captured.financial_records[0]
    assert any(statement == "BEGIN" for statement in statements)
    assert not any(statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP")) for statement in statements)
    evidence = build_evidence(captured, requested_scope="SELSKAP", generated_at=GENERATED, assessment_date=AS_OF, package_id="package-test", build_identity=BUILD)
    assert "secret" not in canonical_json(evidence).decode()


def test_capture_holds_one_consistent_snapshot_during_concurrent_update(tmp_path, monkeypatch):
    db_path = tmp_path / "snapshot.sqlite3"
    replace_companies([pd.DataFrame([company()])], "2026-09-18T00:00:00+00:00", db_path)
    upsert_financials([record()], db_path)

    from src import database as database_module
    from src import evidence_package as package_module

    real_connect = database_module.connect
    reader = real_connect(db_path, read_only=True)

    class InterleavedConnection:
        changed = False

        @property
        def row_factory(self):
            return reader.row_factory

        @row_factory.setter
        def row_factory(self, value):
            reader.row_factory = value

        def execute(self, statement, parameters=()):
            if "SELECT key, value FROM metadata" in statement and not self.changed:
                self.changed = True
                with real_connect(db_path) as writer:
                    writer.execute(
                        "UPDATE financials SET revenue = ? WHERE org_number = ?",
                        (99_000_000, "123456789"),
                    )
                    writer.commit()
            return reader.execute(statement, parameters)

        def commit(self): reader.commit()
        def rollback(self): reader.rollback()
        def close(self): reader.close()

    proxy = InterleavedConnection()
    monkeypatch.setattr(package_module, "connect", lambda *args, **kwargs: proxy)
    captured = capture_snapshot("123456789", db_path)
    assert proxy.changed
    assert captured.financial_records[0]["revenue"] == 50_000_000
    with real_connect(db_path, read_only=True) as connection:
        stored = connection.execute("SELECT revenue FROM financials").fetchone()[0]
    assert stored == 99_000_000


def resign(evidence):
    evidence["manifest"].pop("checksum", None)
    evidence["manifest"]["checksum"] = {
        "algorithm": "sha256",
        "value": evidence_checksum(evidence),
    }
    return evidence


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (lambda item: item.__setitem__("company", {}), "company is missing"),
        (lambda item: item.__setitem__("selection", {}), "selection is missing"),
        (lambda item: item.__setitem__("assessments", {}), "assessments is missing"),
        (
            lambda item: item["metrics"][0].__setitem__(
                "inputs", ["/financial_records/does-not-exist/revenue"]
            ),
            "does not resolve",
        ),
    ],
)
def test_schema_rejects_malformed_nested_evidence_with_valid_checksum(mutation, message):
    malformed = deepcopy(build())
    mutation(malformed)
    resign(malformed)
    with pytest.raises(ValueError, match=message):
        validate_evidence(malformed)


def test_canonical_serialization_rejects_non_string_object_keys():
    with pytest.raises(ValueError, match="must be a string"):
        canonical_json({1: "value"})


def test_coverage_survives_inapplicable_financial_model_and_renders_warnings():
    excluded = company(nace_code="64.200")
    evidence = build((record(),), company_row=excluded)
    assert evidence["assessments"]["financial"]["status"] == "not_applicable"
    assert evidence["assessments"]["financial"]["freshness"] == {}
    coverage = evidence["selection"]["financial_coverage"]
    assert coverage["period_age_days"] == 271
    assert coverage["retrieval_age_days"] == 8
    assert coverage["historical"] is False
    html = render_html(evidence)
    assert "Accounting-period age: 271 days" in html
    assert "Retrieval age: 8 days" in html
    assert "Historical period: No" in html


def test_historical_coverage_is_independent_and_visible_when_model_inapplicable():
    old = record(2023, retrieved_at="2024-01-10T00:00:00+00:00")
    evidence = build((old,), company_row=company(nace_code="65.110"))
    coverage = evidence["selection"]["financial_coverage"]
    assert coverage["historical"] is True
    assert coverage["retrieval_stale"] is True
    html = render_html(evidence)
    assert "Historical period: Yes" in html
    assert "Historical evidence" in html
    assert "Refresh advised" in html


def test_registry_distress_followup_remains_in_registry_only_package():
    evidence = build(records=(), company_row=company(is_bankrupt=1), scope=None)
    rules = {item["rule_id"] for item in evidence["observations"]}
    assert {"registry.active_distress", "accounts.missing_full_year"} <= rules


def test_growth_followup_uses_metric_comparability_not_prior_row_presence():
    evidence = build((record(), record(2024, currency="EUR")))
    growth = metric(evidence, "revenue_yoy")
    assert growth["value"] is None
    assert "Currencies differ" in growth["reason"]
    question = next(
        item for item in evidence["observations"]
        if item["rule_id"] == "growth.missing_prior"
    )
    assert "Currencies differ" in question["text"]


def test_html_treats_invalid_non_null_amount_as_unknown():
    evidence = build((record(revenue="invalid"),))
    assert metric(evidence, "ebit_margin")["value"] is None
    html = render_html(evidence)
    assert "Unknown (missing or invalid)" in html


def test_html_renders_observation_references_and_matches_json_fields():
    evidence = build()
    html = render_html(evidence)
    observation = next(
        item for item in evidence["observations"]
        if item["rule_id"] == "growth.missing_prior"
    )
    for reference in observation["evidence_references"]:
        assert reference in html
    assert evidence["company"]["legal_name"] in html
    assert evidence["company"]["org_number"] in html
    assert evidence["selection"]["resolved_scope"] in html
    selected = evidence["selection"]["selected_period_identity"]
    assert selected["period_start"] in html and selected["period_end"] in html
    assert str(evidence["assessments"]["registry"]["total_score"]) in html
    assert evidence["manifest"]["checksum"]["value"] in html
    for exclusion in evidence["exclusions"]:
        assert exclusion in html


def test_capture_records_and_html_discloses_derived_county(tmp_path):
    db_path = tmp_path / "county.sqlite3"
    derived = company(county=None, county_number=None)
    replace_companies(
        [pd.DataFrame([derived])], "2026-09-18T00:00:00+00:00", db_path
    )
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            "UPDATE companies SET county = NULL, county_number = NULL"
        )
    captured = capture_snapshot("123456789", db_path)
    assert captured.company["county"] == "Vestland"
    assert captured.county_was_derived is True
    evidence = build_evidence(
        captured, generated_at=GENERATED, assessment_date=AS_OF,
        package_id="package-test", build_identity=BUILD,
    )
    metadata = evidence["company"]["metadata"]
    assert metadata["county_was_derived"] is True
    assert "Derived" in metadata["county_provenance"]
    assert metadata["county_provenance"] in render_html(evidence)


def test_generated_package_is_frozen_and_company_scope_identities_do_not_cross():
    source_company = company()
    source_records = [record(), record(account_type="KONSERN", currency="EUR")]
    source = snapshot(source_records, source_company)
    first = generate_package(
        source, requested_scope="SELSKAP", generated_at=GENERATED,
        assessment_date=AS_OF, package_id="first", build_identity=BUILD,
    )
    original_bytes = first.zip_bytes
    original_evidence = deepcopy(first.evidence)

    source_company["name"] = "Changed after generation"
    source_records[0]["revenue"] = 1
    assert first.zip_bytes == original_bytes
    assert first.evidence == original_evidence

    consolidated = generate_package(
        source, requested_scope="KONSERN", generated_at=GENERATED,
        assessment_date=AS_OF, package_id="second", build_identity=BUILD,
    )
    other = snapshot(
        (record(),), company_row=company(org_number="987654321", name="Other AS")
    )
    other.financial_records[0]["org_number"] = "987654321"
    other_package = generate_package(
        other, requested_scope="SELSKAP", generated_at=GENERATED,
        assessment_date=AS_OF, package_id="third", build_identity=BUILD,
    )
    assert first.evidence["selection"]["resolved_scope"] == "SELSKAP"
    assert consolidated.evidence["selection"]["resolved_scope"] == "KONSERN"
    assert other_package.evidence["company"]["org_number"] == "987654321"
    assert len({first.filename, consolidated.filename, other_package.filename}) == 2
    assert first.evidence["manifest"]["package_id"] != consolidated.evidence["manifest"]["package_id"]


@pytest.mark.parametrize(
    ("mutation", "message"),
    [
        (
            lambda item: item["manifest"].__setitem__("application_build", {}),
            "manifest.application_build is missing",
        ),
        (
            lambda item: item["manifest"]["application_build"].__setitem__(
                "reproducibility_status", ""
            ),
            "reproducibility_status cannot be empty",
        ),
        (
            lambda item: item["assessments"]["financial"].__setitem__(
                "score", "85"
            ),
            "financial.score must be a finite number or null",
        ),
        (
            lambda item: item["assessments"]["financial"]["components"].__setitem__(
                0, {}
            ),
            "financial.components\\[0\\] is missing",
        ),
    ],
)
def test_schema_rejects_unusable_assessment_and_build_data_with_valid_checksum(
    mutation, message
):
    evidence = build((record(), record(2024)))
    mutation(evidence)
    resign(evidence)
    with pytest.raises(ValueError, match=message):
        validate_evidence(evidence)


def test_registry_only_coverage_renders_unknown_or_not_applicable_states():
    evidence = build(records=(), scope=None)
    assert evidence["selection"]["financial_coverage"] is None
    html = render_html(evidence)
    assert "Financial retrieval: Not applicable" in html
    assert "Accounting-period age: Not applicable" in html
    assert "Retrieval age: Not applicable" in html
    assert "Historical period: Not applicable" in html
    assert "Future period: Not applicable" in html
    assert "Retrieval stale: Not applicable" in html
    assert "Historical period: No ·" not in html
    assert "Future period: No ·" not in html
