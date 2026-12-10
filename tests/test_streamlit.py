"""Mocked display regressions and subprocess-isolated UI smoke checks."""

import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path

import pandas as pd
import pytest


@pytest.mark.parametrize("index", [[10, 30], [1, 0], [5, 5]])
def test_shortlist_display_inserts_company_identifiers_positionally(monkeypatch, index):
    import app

    entries = pd.DataFrame({
        "org_number": ["123456789", "987654321"],
        "name": ["ALPHA AS", "BETA AS"],
    })
    cached = pd.DataFrame({
        "org_number": ["987654321", "123456789"],
        "revenue": [200, 100],
        "currency": ["NOK", "NOK"],
    }, index=index)
    original = cached.copy(deep=True)
    displayed = []
    monkeypatch.setattr(app, "get_latest_financials_for_org_numbers", lambda orgs: cached)
    monkeypatch.setattr(app.st, "button", lambda *args, **kwargs: False)
    for name in ("subheader", "caption"):
        monkeypatch.setattr(app.st, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(app.st, "dataframe", lambda frame, **kwargs: displayed.append(frame))

    result = app.render_shortlist_financials(entries)

    assert result is cached
    pd.testing.assert_frame_equal(cached, original)
    assert len(displayed) == 1
    assert displayed[0][["Organisation number", "Company", "Revenue"]].to_dict("records") == [
        {"Organisation number": "987654321", "Company": "BETA AS", "Revenue": 200},
        {"Organisation number": "123456789", "Company": "ALPHA AS", "Revenue": 100},
    ]


@pytest.mark.parametrize("company, expected_key", [
    ({"org_number": "123456789"}, "financial_score_scope_123456789"),
    ({}, "financial_score_scope_"),
])
def test_financial_score_scope_labels_and_defensive_key(monkeypatch, company, expected_key):
    from src import financial_score_views as views

    cached = pd.DataFrame([
        {"org_number": "123456789", "period_start": "2025-01-01",
         "period_end": "2025-12-31", "account_type": scope}
        for scope in ("SELSKAP", "KONSERN")
    ])
    calls = []

    def select_scope(label, options, *, format_func, key):
        calls.append((options, [format_func(option) for option in options], key))
        return options[0]

    monkeypatch.setattr(views.st, "selectbox", select_scope)
    for name in ("subheader", "caption", "info", "json"):
        monkeypatch.setattr(views.st, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(views.st, "expander", lambda *args, **kwargs: nullcontext())
    # Missing NACE follows the real scorer's unavailable path, not a fake score.
    views.render_financial_score(company, cached)
    assert calls == [(["SELSKAP", "KONSERN"],
                      ["Standalone (SELSKAP)", "Consolidated (KONSERN)"], expected_key)]


def test_streamlit_profiles_and_shortlist_use_only_isolated_database(tmp_path):
    root = Path(__file__).resolve().parents[1]
    # runpy preserves the repository import path without changing production config.
    result = subprocess.run(
        [sys.executable, "-X", "utf8", "-c",
         "import runpy; runpy.run_path('tests/streamlit_smoke.py', run_name='__main__')",
         str(tmp_path / "smoke.sqlite3")],
        cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS:" in result.stdout
