import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from src.financial_metrics import (
    analyse_financials, record_metrics, revenue_growth, revenue_cagr, record_coverage,
)
from src.financial_policy import account_order_key, period_kind
from src.financial_formatters import (
    append_shortlist_financials, format_amount, financial_statement_frame, trend_chart_frame,
)


def history_fixture():
    return json.loads((Path(__file__).parent / "fixtures/financial_history.json").read_text())


def record(year=2025, **values):
    return {
        "org_number": "123456789", "period_start": f"{year}-01-01",
        "period_end": f"{year}-12-31", "accounting_year": year,
        "account_type": "SELSKAP", "currency": "NOK", "revenue": 100,
        "operating_profit": 20, "annual_result": 10,
        "total_assets": 200, "equity": 80, "total_debt": 120,
        **values,
    }


def test_history_prefers_annual_period_and_keeps_scopes_separate():
    result = analyse_financials(list(reversed(history_fixture())), "SELSKAP")
    assert len(result.history) == 4
    assert result.excluded_periods == 1
    assert result.history[-1]["revenue"] == 17_280_000
    assert result.history[-1]["period_start"] == "2025-01-01"
    assert result.history[1]["metrics"]["revenue_yoy"].value == pytest.approx(.2)
    assert result.history[1]["metrics"]["ebit_margin"].value == pytest.approx(-.05)
    assert result.history[2]["metrics"]["equity_ratio"].value == pytest.approx(-1/14)
    assert result.history[2]["metrics"]["debt_equity"].value is None
    assert result.history[-1]["metrics"]["revenue_yoy"].value is None
    assert result.cagr.value == pytest.approx(.2)
    assert "3 years" in result.cagr.reason
    consolidated = analyse_financials(history_fixture(), "KONSERN")
    assert len(consolidated.history) == 1
    assert consolidated.history[0]["currency"] == "EUR"
    assert consolidated.cagr.value is None


@pytest.mark.parametrize("denominator", [None, 0, -100, float("nan"), float("inf"), pd.NA])
def test_nonpositive_missing_or_nonfinite_denominators_are_unknown(denominator):
    metrics = record_metrics(record(revenue=denominator, total_assets=denominator, equity=denominator))
    assert all(metric.value is None and metric.reason for metric in metrics.values())


def test_zero_and_negative_numerators_have_meaningful_ratios():
    values = record_metrics(record(operating_profit=0, annual_result=-10, equity=-20, total_debt=0))
    assert values["ebit_margin"].value == 0
    assert values["net_margin"].value == -.1
    assert values["equity_ratio"].value == -.1
    assert values["debt_equity"].value is None
    assert record_metrics(record(total_debt=0))["debt_equity"].value == 0


@pytest.mark.parametrize("changes", [
    {"currency": "EUR"}, {"currency": None}, {"account_type": "KONSERN"},
    {"period_start": "2025-07-01"}, {"period_end": "2026-06-30"},
    {"revenue": None}, {"revenue": -1},
])
def test_growth_rejects_incomparable_or_missing_values(changes):
    previous, current = record(2024), record(**changes)
    assert revenue_growth(previous, current).value is None
    assert revenue_cagr([previous, current]).value is None


def test_yoy_requires_adjacent_years_but_cagr_uses_actual_span():
    first, last = record(2022), record(2025, revenue=172.8)
    assert revenue_growth(first, last).value is None
    assert revenue_cagr([first, last]).value == pytest.approx(.2)
    assert revenue_growth(record(2024), record(revenue=0)).value == -1
    assert revenue_cagr([first, record(2025, revenue=0)]).value == -1
    for base in (0, -100, None):
        assert revenue_growth(record(2024, revenue=base), record()).value is None
        assert revenue_cagr([record(2024, revenue=base), record()]).value is None


def test_period_classification_leap_year_and_latest_stub():
    assert period_kind(record(2024)) == "Full year"
    assert period_kind(record(period_start="2025-07-01")) == "Stub period"
    assert period_kind(record(period_start="2024-07-01")) == "Extended period"
    assert period_kind(record(period_start="invalid")) == "Invalid period"
    assert period_kind(record(period_start="2026-01-01")) == "Invalid period"
    latest_stub = record(2026, period_start="2026-07-01")
    rows = [record(), latest_stub]
    assert sorted(rows, key=account_order_key)[0] == latest_stub
    result = analyse_financials(rows, "SELSKAP")
    assert result.history[-1]["period_kind"] == "Stub period"
    assert result.cagr.value is None


def test_empty_invalid_and_mixed_company_history():
    assert analyse_financials([], "SELSKAP").cagr.value is None
    assert not analyse_financials([record(period_start=None)], "SELSKAP").history
    with pytest.raises(ValueError, match="one company"):
        analyse_financials([record(), record(org_number="999999999")], "SELSKAP")


def test_currency_scale_and_chart_gaps_are_explicit():
    result = analyse_financials(history_fixture(), "SELSKAP")
    chart = trend_chart_frame(result.history, "NOK", "Millions")
    revenue = chart.loc[chart["Metric"] == "Revenue"]
    assert revenue["Amount"].tolist() == [10, 12, 17.28]
    assert revenue["Segment"].iloc[0] == revenue["Segment"].iloc[1]
    assert revenue["Segment"].iloc[-1] != revenue["Segment"].iloc[1]
    assert format_amount(1_000_000, "NOK") == "NOK 1.00 million"
    assert format_amount(0, "EUR", "Thousands") == "EUR 0.00 thousand"
    assert "Currency unknown" in format_amount(100, None)
    assert format_amount(None, "NOK") == "Unknown"
    table = financial_statement_frame(pd.DataFrame([record(revenue=None)]), "Millions")
    assert table.iloc[0]["Currency"] == "NOK"
    assert table.iloc[0]["Amount scale"] == "millions"
    assert pd.isna(table.iloc[0]["Revenue"])


def test_coverage_and_export_preserve_uncached_entries_and_unknowns():
    latest = record(revenue=None, retrieved_at="2026-09-01T10:00:00+00:00", source="Brreg")
    coverage = record_coverage(latest, as_of=date(2026, 9, 5))
    assert coverage["retrieval_age_days"] == 4
    assert coverage["missing_fields"] == "revenue"
    assert coverage["period_kind"] == "Full year"
    registry = pd.DataFrame({"organisation_number": ["999999999", "123456789"], "notes": ["Keep me", "Contact"]})
    output = append_shortlist_financials(registry, pd.DataFrame([latest]), as_of=date(2026, 9, 5))
    assert output["organisation_number"].tolist() == ["999999999", "123456789"]
    assert output["notes"].tolist() == ["Keep me", "Contact"]
    assert output.iloc[0]["financial_coverage"] == "Not cached"
    assert pd.isna(output.iloc[1]["financial_revenue"])
    assert output.iloc[1]["financial_operating_profit"] == 20
    assert output.iloc[1]["financial_amount_scale"] == "units"
    assert output.iloc[1]["financial_equity_ratio"] == .4
    assert output.iloc[1]["financial_debt_equity"] == 1.5
    empty = append_shortlist_financials(registry, pd.DataFrame())
    assert empty["financial_coverage"].tolist() == ["Not cached", "Not cached"]
    assert "financial_currency" in empty


def test_csv_roundtrip_preserves_blank_figures_and_fractional_ratios():
    from io import StringIO

    registry = pd.DataFrame({"organisation_number": ["123456789"]})
    output = append_shortlist_financials(registry, pd.DataFrame([record(revenue=None, annual_result=0)]))
    loaded = pd.read_csv(StringIO(output.to_csv(index=False)), dtype={"organisation_number": str})
    assert pd.isna(loaded.iloc[0]["financial_revenue"])
    assert loaded.iloc[0]["financial_annual_result"] == 0
    assert pd.isna(loaded.iloc[0]["financial_net_margin"])
    assert loaded.iloc[0]["financial_equity_ratio"] == .4
    assert "raw_json" not in loaded.columns


@pytest.mark.parametrize("currency", [None, "EUR"])
def test_currency_changes_break_chart_lines_and_growth(currency):
    rows = [record(2023), record(2024, currency=currency), record(2025)]
    history = analyse_financials(rows, "SELSKAP")
    assert history.cagr.value is None
    chart = trend_chart_frame(history.history, "NOK", "Units")
    revenue = chart.loc[chart["Metric"] == "Revenue"]
    assert len(revenue) == 2
    assert revenue["Segment"].nunique() == 2


def test_fiscal_year_end_changes_and_leap_february():
    before = record(2024, period_start="2023-03-01", period_end="2024-02-29")
    after = record(2025, period_start="2024-03-01", period_end="2025-02-28", revenue=120)
    assert revenue_growth(before, after).value == pytest.approx(.2)
    shifted = record(2025, period_start="2024-07-01", period_end="2025-06-30")
    assert "year-ends differ" in revenue_growth(before, shifted).reason


def test_coverage_invalid_timestamps_missing_zero_and_partial_interest():
    for timestamp in (None, "invalid", "2026-09-01T00:00:00", "2027-01-01T00:00:00+00:00"):
        assert record_coverage(record(retrieved_at=timestamp), as_of=date(2026, 9, 5))["retrieval_age_days"] is None
    costs = {"annenRentekostnad": 0}
    row = record(revenue=0, raw_json=json.dumps({
        "resultatregnskapResultat": {"finansresultat": {"finanskostnad": costs}}
    }))
    coverage = record_coverage(row)
    assert coverage["coverage"] == "Complete core figures"
    assert coverage["interest_completeness"] == "Partial subtotal"
