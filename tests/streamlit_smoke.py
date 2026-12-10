"""Subprocess-only UI smoke runner: isolated SQLite, no live external requests."""

import io
import json
import os
import sqlite3
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

import src.config as config


@patch("src.financial_scoring.datetime")
def run(database_path: Path, scoring_clock) -> None:
    # Freeze only the scoring clock; retain the real scorer and restore the
    # patch after this isolated runner. Fixture dates must not age with CI.
    scoring_clock.now.return_value = datetime(2026, 9, 15, tzinfo=timezone.utc)
    # Set the default before importing any module with bound database arguments.
    config.DATABASE_PATH = database_path
    config.DATA_DIR = database_path.parent
    os.environ["NEWS_PROVIDER"] = "disabled"
    original_connect = sqlite3.connect

    def guarded_connect(database, *args, **kwargs):
        target = str(database)
        assert target in (str(database_path), f"file:{database_path.as_posix()}?mode=ro"), target
        return original_connect(database, *args, **kwargs)

    sqlite3.connect = guarded_connect
    network_calls = []

    def forbidden_request(*args, **kwargs):
        network_calls.append("unexpected request")
        raise AssertionError("Live external requests are forbidden in UI smoke tests")

    requests.sessions.Session.request = forbidden_request
    from src.database import (
        COMPANY_COLUMNS, add_to_shortlist, replace_companies, upsert_financials,
        get_financials, get_shortlist_entry, count_companies,
    )
    from src.brreg_financial_api import BrregFinancialApiClient, FinancialRecord

    timestamp = "2026-09-05T12:00:00+00:00"
    companies = []
    for org, name in (("123456789", "ALPHA TEST AS"), ("999999999", "BETA EMPTY AS")):
        row = dict.fromkeys(COMPANY_COLUMNS)
        row.update(org_number=org, name=name, org_form_code="AS",
                   nace_code="62.010",
                   registered_date="2010-01-01" if org == "123456789" else "2020-01-01",
                   is_bankrupt=0, is_under_liquidation=0, is_under_forced_liquidation=0,
                   last_updated_at=timestamp)
        companies.append(row)
    replace_companies([pd.DataFrame(companies)], timestamp, database_path)
    for row in companies:
        add_to_shortlist(row["org_number"], notes="Preserve smoke note", db_path=database_path)
    fixtures = Path(__file__).parent / "fixtures"
    upsert_financials(json.loads((fixtures / "financial_history.json").read_text()), database_path)

    downloads = {}
    original_download = st.download_button

    def capture_download(label, *args, **kwargs):
        downloads[label] = kwargs.get("data")
        return original_download(label, *args, **kwargs)

    st.download_button = capture_download

    def checked(app):
        app.run()
        assert not app.exception, [e.message for e in app.exception]
        assert not network_calls
        return app

    app = checked(AppTest.from_file(str(config.PROJECT_ROOT / "app.py"), default_timeout=20))
    assert any("Norwegian" in item.value for item in app.title)
    app.query_params["company"] = "123456789"
    checked(app)
    metrics = {item.label: item.value for item in app.metric}
    assert metrics["Revenue"] == "NOK 17.28 million", metrics
    assert metrics["Revenue CAGR"] == "20.0%"
    assert metrics["Revenue YoY"] == "Unknown"
    assert not any(item.label == "Financial score" for item in app.metric)
    assert any("No overall score; unassessed points are not zero" in item.value for item in app.caption)

    # Phase 3C generation is explicit, local, and returns exactly HTML + JSON.
    app.button(key="generate_evidence_123456789").click()
    checked(app)
    package_bytes = downloads["Download evidence package ZIP"]
    with zipfile.ZipFile(io.BytesIO(package_bytes)) as package:
        assert len(package.namelist()) == 2
        assert {name.rsplit("/", 1)[-1] for name in package.namelist()} == {"brief.html", "evidence.json"}
        evidence = json.loads(package.read(next(
            name for name in package.namelist() if name.endswith("evidence.json")
        )))
    assert evidence["company"]["org_number"] == "123456789"
    assert evidence["selection"]["resolved_scope"] == "SELSKAP"
    assert evidence["manifest"]["checksum"]["algorithm"] == "sha256"
    assert not network_calls
    checked(app)
    assert downloads["Download evidence package ZIP"] == package_bytes
    app.selectbox(key="evidence_scope_123456789").select("KONSERN")
    checked(app)
    assert not any(
        item.label == "Download evidence package ZIP"
        for item in app.get("download_button")
    )
    app.selectbox(key="evidence_scope_123456789").select("SELSKAP")
    checked(app)
    assert downloads["Download evidence package ZIP"] == package_bytes
    charts = app.get("vega_lite_chart")
    assert len(charts) == 2
    assert "NOK (millions)" in charts[0].proto.spec
    assert any("Period age" in item.value for item in app.caption)
    app.selectbox(key="financial_scale_123456789").select("Units")
    checked(app)
    assert {item.label: item.value for item in app.metric}["Revenue"] == "NOK 17,280,000.00 units"
    app.selectbox(key="financial_scope_123456789").select("KONSERN")
    checked(app)
    metrics = {item.label: item.value for item in app.metric}
    assert metrics["Revenue"] == "EUR 40,000,000.00 units"
    assert metrics["Revenue CAGR"] == "Unknown"

    # Profile refresh is still explicit and on demand; exercise it with saved JSON.
    payload = json.loads((fixtures / "regnskapsregister_financials.json").read_text(encoding="utf-8"))[0]
    payload["virksomhet"]["organisasjonsnummer"] = "123456789"
    response = FinancialRecord.from_api(payload, requested_org_number="123456789", retrieved_at=timestamp)
    mock_calls = []

    def mock_fetch(self, org_number, **kwargs):
        mock_calls.append(org_number)
        return [response]

    BrregFinancialApiClient.fetch_financials = mock_fetch
    app.button(key="refresh_financials_123456789").click()
    checked(app)
    assert mock_calls == ["123456789"]
    assert len(get_financials("123456789", database_path)) == 6

    app.query_params["company"] = "999999999"
    checked(app)
    assert not any(
        item.label == "Download evidence package ZIP"
        for item in app.get("download_button")
    )
    assert any("No financial records are cached" in item.value for item in app.info)
    assert not app.get("vega_lite_chart")
    app.query_params.clear()
    app.query_params["view"] = "shortlist"
    checked(app)
    assert any("1 of 2" in item.value for item in app.caption)
    csv = downloads["Download shortlist CSV"].decode("utf-8-sig")
    from io import StringIO

    exported = pd.read_csv(StringIO(csv), dtype={"organisation_number": str}).set_index("organisation_number")
    assert len(exported) == 2
    assert exported.loc["123456789", "financial_revenue"] == response.revenue
    assert exported.loc["123456789", "financial_account_type"] == "SELSKAP"
    assert exported.loc["999999999", "financial_coverage"] == "Not cached"
    assert pd.isna(exported.loc["999999999", "financial_revenue"])
    assert "registry_screening_score" in exported

    # Legacy/partial caches can have known amounts but no reported currency.
    unknown_currency = {**response.to_database_row(), "org_number": "999999999", "currency": None}
    upsert_financials([unknown_currency], database_path)
    app.query_params.clear()
    app.query_params["company"] = "999999999"
    checked(app)
    assert {item.label: item.value for item in app.metric}["Revenue"].startswith("Currency unknown")
    assert not app.get("vega_lite_chart")
    assert any("currency is unknown" in item.value for item in app.info)

    # A genuinely newer stub is the latest card, never an annual growth proxy.
    stub = {**response.to_database_row(), "period_start": "2026-01-01",
            "period_end": "2026-06-30", "accounting_year": 2026}
    upsert_financials([stub], database_path)
    app.query_params["company"] = "123456789"
    checked(app)
    assert any("stub or extended period" in item.value for item in app.warning)
    metrics = {item.label: item.value for item in app.metric}
    assert metrics["Revenue YoY"] == metrics["Revenue CAGR"] == "Unknown"
    assert len(get_financials("123456789", database_path)) == 7
    assert count_companies(db_path=database_path) == 2
    assert get_shortlist_entry("123456789", database_path)["notes"] == "Preserve smoke note"
    assert not network_calls

    # Phase 2C: seed additional local peers, never request or invent live history.
    peer_rows = []
    for index, peer_org in enumerate(("111111111", "222222222", "333333333", "444444444", "555555555")):
        industry = "62.010" if index < 3 else ("62.020" if index == 3 else "70.220")
        companies.append({**companies[0], "org_number": peer_org, "name": f"PEER {index} AS", "nace_code": industry})
        for year in (2024, 2025):
            peer_rows.append({**response.to_database_row(), "org_number": peer_org,
                              "period_start": f"{year}-01-01", "period_end": f"{year}-12-31", "accounting_year": year,
                              "currency": "EUR" if index == 3 else "NOK", "revenue": (index + 1) * 5_000_000,
                              "operating_profit": 1_000_000, "annual_result": 500_000})
        if index < 3:
            peer_rows.append({**peer_rows[-1], "account_type": "KONSERN", "currency": "EUR", "revenue": (index + 1) * 20_000_000})
    replace_companies([pd.DataFrame(companies)], timestamp, database_path)
    upsert_financials(peer_rows, database_path)
    add_to_shortlist("111111111", db_path=database_path)
    checked(app)
    app.checkbox(key="peers_enabled_123456789").check()
    checked(app)

    def peer_summary():
        return next(item.value for item in app.dataframe if "Peer median" in item.value.columns).set_index("Metric")

    summary = peer_summary()
    assert summary.loc["Revenue", "Valid peers"] == 3
    assert summary.loc["Revenue", "Percentile"] == "66.7%"
    assert any("period-end calendar year 2025" in item.value for item in app.caption)
    assert len(app.get("vega_lite_chart")) == 3
    assert any("not the Norwegian market" in item.value for item in app.caption)
    assert any("not necessarily better" in item.value for item in app.caption)
    app.selectbox(key="peers_industry_123456789").select("division")
    checked(app)
    assert peer_summary().loc["Revenue", "Valid peers"] == 3  # EUR excluded only for money.
    assert peer_summary().loc["EBIT margin", "Valid peers"] == 5
    app.selectbox(key="peers_population_123456789").select("shortlist")
    checked(app)
    assert peer_summary().loc["Revenue", "Valid peers"] == 1
    assert peer_summary().loc["Revenue", "Percentile"] == "Unknown"
    assert any("Insufficient sample" in item.value for item in app.warning)
    app.selectbox(key="peers_population_123456789").select("cached")
    app.selectbox(key="peers_scope_123456789").select("KONSERN")
    checked(app)
    assert peer_summary().loc["Revenue", "Valid peers"] == 3
    assert peer_summary().loc["Revenue", "Target"] == "EUR 40.00 million"
    assert peer_summary().loc["Revenue", "Percentile"] == "50.0%"
    app.selectbox(key="peers_metric_123456789").select("debt_equity")
    checked(app)
    assert "multiple" in app.get("vega_lite_chart")[-1].proto.spec
    app.selectbox(key="peers_scope_123456789").select("SELSKAP")
    checked(app)
    app.selectbox(key="peers_year_123456789_SELSKAP").select(2023)
    checked(app)
    assert peer_summary()["Valid peers"].tolist() == [0] * 6
    assert peer_summary()["Percentile"].tolist() == ["Unknown"] * 6
    assert mock_calls == ["123456789"]  # Only the explicit Phase 2A mocked refresh above.
    assert not network_calls
    print("PASS: screener, profile charts, scope/scale controls, mocked refresh, empty coverage, shortlist CSV; isolated DB only")
    print("PASS: cached peers, exact/division, shortlist, scope/year, currency, ties and insufficient populations; no automatic API calls")
    app.query_params["company"] = "111111111"
    checked(app)
    scope_control = app.selectbox(key="financial_score_scope_111111111")
    assert scope_control.options == ["Standalone (SELSKAP)", "Consolidated (KONSERN)"]
    assert scope_control.value == "SELSKAP"
    scope_control.select("KONSERN")
    checked(app)
    assert any(item.value.startswith("KONSERN ·") for item in app.caption)
    app.selectbox(key="financial_score_scope_111111111").select("SELSKAP")
    checked(app)
    assert any(item.label == "Financial score" for item in app.metric)
    assert any("Raw weighted total:" in item.value for item in app.caption)
    assert any("Weighted coverage: 100%" in item.value for item in app.caption)
    current_score = next(item.value for item in app.metric if item.label == "Financial score")
    assert not any(item.label == "Financial score (historical)" for item in app.metric)
    assert any("Assessed 2026-09-15" in item.value for item in app.caption)
    assert not any("Historical assessment:" in item.value for item in app.warning)

    scoring_clock.now.return_value = datetime(2028, 1, 1, tzinfo=timezone.utc)
    checked(app)
    assert not any(item.label == "Financial score" for item in app.metric)
    assert next(item.value for item in app.metric if item.label == "Financial score (historical)") == current_score
    assert any("Assessed 2028-01-01" in item.value and "Historical" in item.value for item in app.caption)
    assert any("Historical assessment:" in item.value for item in app.warning)
    assert any("Weighted coverage: 100%" in item.value for item in app.caption)
    assert mock_calls == ["123456789"]
    assert not network_calls
    print("PASS: canonical financial score, complete/incomplete coverage, fixed-date current/historical displays; no automatic API calls")


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve())
