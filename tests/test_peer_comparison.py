"""Peer policy, statistics and read-only SQLite integration regression tests."""

import sqlite3

import pandas as pd
import pytest

from src.database import COMPANY_COLUMNS, add_to_shortlist, replace_companies, upsert_financials
from src.financial_metrics import Metric
from src.peer_comparison import PeerCohort, annual_periods, compare_peers, summarize_metric
import src.peer_data as peer_data
from src.peer_data import CANDIDATE_SQL, PeerCapacityError, load_peer_comparison
from src.peer_views import distribution_frame, peer_table_frame, summary_frame


TARGET = "100000000"
STAMP = "2026-09-07T10:00:00+00:00"


def financial(org=TARGET, year=2025, **values):
    return {"org_number": org, "period_start": f"{year}-01-01", "period_end": f"{year}-12-31",
            "accounting_year": year, "account_type": "SELSKAP", "currency": "NOK",
            "revenue": 200., "operating_profit": 40., "annual_result": 20.,
            "equity": 80., "total_assets": 200., "total_debt": 120.,
            "source": "Synthetic peer fixture", "retrieved_at": STAMP, **values}


def company(org=TARGET, **values):
    return {"org_number": org, "registry_org": org, "name": f"TEST {org} AS",
            "nace_code": "62.010", "shortlisted": False, **values}


def cohort(**values):
    return PeerCohort(TARGET, "62.010", 2025, **values)


def comparison(companies, rows, policy=None, target_rows=None):
    return compare_peers(policy or cohort(), target_rows or [financial()], companies, rows)


@pytest.mark.parametrize("level,expected", [("exact", ["100000001"]), ("division", ["100000001", "100000002"])])
def test_industry_cohort_target_exclusion_and_registry_metadata(level, expected):
    companies = [company(), company("100000001"), company("100000002", nace_code="62.020"),
                 company("100000003", nace_code="63.010"), company("100000004", nace_code=None),
                 company("100000005", registry_org=None)]
    result = comparison(companies, [financial(item["org_number"]) for item in companies], cohort(industry_level=level))
    assert [row["org_number"] for row in result.peers] == expected
    assert result.excluded_companies["Target company"] == 1
    assert result.excluded_companies["Missing/invalid primary NACE"] == 1
    assert result.excluded_companies["No current registry row"] == 1
    assert sum(result.excluded_companies.values()) + len(result.peers) == len(companies)


def test_shortlist_only_includes_target_for_display_even_if_not_shortlisted():
    companies = [company(), company("100000001", shortlisted=True), company("100000002")]
    result = comparison(companies, [financial(item["org_number"]) for item in companies], cohort(population="shortlist"))
    assert [row["org_number"] for row in result.peers] == ["100000001"]
    assert result.target["org_number"] == TARGET
    assert result.excluded_companies == {"Target company": 1, "Not shortlisted": 1}


def test_scope_year_stub_extended_and_invalid_exclusions():
    companies = [company(str(100000001 + i)) for i in range(6)]
    rows = [financial("100000001", account_type="KONSERN"), financial("100000002", year=2024),
            financial("100000003", period_start="2025-07-01"),
            financial("100000004", period_start="2024-07-01"),
            financial("100000005", period_start="2026-01-01"), financial("100000006", accounting_year=1999)]
    result = comparison(companies, rows)
    assert [row["org_number"] for row in result.peers] == ["100000006"]  # End date, not accounting_year.
    assert result.excluded_companies == {"No selected account scope": 1, "No period ending in selected year": 1,
                                         "No full-year period (stub/extended present)": 2,
                                         "No eligible period; dates invalid": 1}
    assert result.excluded_periods == {"Stub period": 1, "Extended period": 1, "Invalid period": 1}
    group = comparison(companies, rows, cohort(account_type="KONSERN"), [financial(account_type="KONSERN")])
    assert [row["org_number"] for row in group.peers] == ["100000001"]


def test_one_company_one_record_alternatives_do_not_inflate_population():
    org = "100000001"
    current = financial(org, revenue=240)
    rows = [financial(org, 2024, revenue=200), current, current.copy(),
            financial(org, period_start="2025-07-01", revenue=999),
            financial(org, period_start="2024-07-01", period_end="2025-06-30", revenue=999)]
    for ordered in (rows, list(reversed(rows))):
        result = comparison([company(org), company(org)], ordered)
        assert len(result.peers) == 1
        assert result.peers[0]["revenue"] == 240
        assert result.peers[0]["metrics"]["revenue_yoy"].value == pytest.approx(.2)
        assert result.excluded_periods["Alternative full-year records"] == 2
        assert result.statistics["revenue"].valid_peers == 1


def test_currency_rules_ratios_cross_currency_but_yoy_requires_own_matching_currency():
    companies = [company(str(100000001 + i)) for i in range(4)]
    rows = [financial("100000001"), financial("100000002", currency="EUR"),
            financial("100000003", currency=None), financial("100000004", currency="EUR"),
            financial("100000001", 2024, revenue=100), financial("100000002", 2024, currency="EUR", revenue=100),
            financial("100000003", 2024, currency=None, revenue=100), financial("100000004", 2024, currency="NOK", revenue=100)]
    result = comparison(companies, rows, target_rows=[financial(), financial(year=2024, revenue=100)])
    assert result.statistics["revenue"].valid_peers == 1
    assert result.statistics["ebit_margin"].valid_peers == 4
    assert result.statistics["revenue_yoy"].valid_peers == 2
    assert result.statistics["revenue_yoy"].median == 1
    assert result.statistics["revenue"].exclusions == {"Revenue currency differs or is unknown.": 3}
    assert len(distribution_frame(result, "revenue", "Units")) == 2  # Target + same-currency peer only.
    unknown = comparison(companies, rows, target_rows=[financial(currency=None)])
    assert unknown.statistics["revenue"].valid_peers == 0
    assert unknown.statistics["revenue"].percentile is None
    assert unknown.statistics["ebit_margin"].valid_peers == 4


def test_metrics_unknowns_nonpositive_denominators_and_zero_numerators():
    companies = [company(str(100000001 + i)) for i in range(3)]
    rows = [financial("100000001", revenue=0, equity=-1, total_assets=0),
            financial("100000002", revenue=None, operating_profit=None, total_debt=None),
            financial("100000003", operating_profit=0, annual_result=-20, total_debt=0)]
    result = comparison(companies, rows)
    assert result.statistics["revenue"].valid_peers == 2
    assert result.statistics["ebit_margin"].median == 0
    assert result.statistics["ebit_margin"].valid_peers == 1
    assert result.statistics["net_margin"].median == -.1
    assert result.statistics["debt_equity"].median == 0
    assert result.statistics["debt_equity"].valid_peers == 1
    assert result.statistics["revenue_yoy"].valid_peers == 0
    assert result.statistics["revenue_yoy"].median is None


@pytest.mark.parametrize("target,values,expected", [(20, [10, 20, 20, 30], 50), (20, [20, 20, 20], 50),
                                                       (0, [1, 2, 3], 0), (4, [1, 2, 3], 100),
                                                       (2, [1, 2, 3], 50)])
def test_percentile_midrank_ties(target, values, expected):
    summary = summarize_metric(Metric(target), [Metric(value) for value in values])
    assert summary.percentile == expected


def test_quartiles_and_insufficient_metric_specific_counts():
    summary = summarize_metric(Metric(25), [Metric(value) for value in (10, 20, 30, 40)])
    assert (summary.lower_quartile, summary.median, summary.upper_quartile) == (17.5, 25, 32.5)
    for values in ([], [0], [0, 10], [0, 10, None, float("nan"), float("inf")]):
        result = summarize_metric(Metric(5), [Metric(value) for value in values])
        assert result.percentile is None
        assert result.valid_peers <= 2
    unknown_target = summarize_metric(Metric(None), [Metric(1), Metric(2), Metric(3)])
    assert unknown_target.percentile is None
    assert unknown_target.median == 2


def test_shifted_fiscal_ends_can_be_peers_but_gaps_and_shifts_invalidate_own_yoy():
    org = "100000001"
    result = comparison([company(org)], [financial(org, period_start="2024-07-01", period_end="2025-06-30"),
                                        financial(org, 2024)])
    assert len(result.peers) == 1
    assert result.statistics["revenue_yoy"].valid_peers == 0
    gap = comparison([company(org)], [financial(org), financial(org, 2023)])
    assert gap.statistics["revenue_yoy"].valid_peers == 0


def test_target_requires_full_year_and_valid_cohort_options():
    for invalid in ({"industry_level": "invalid"}, {"population": "all"}, {"account_type": "legacy"}):
        with pytest.raises(ValueError):
            cohort(**invalid)
    with pytest.raises(ValueError, match="NACE"):
        PeerCohort(TARGET, "62%' OR 1=1 --", 2025)
    with pytest.raises(ValueError, match="target"):
        comparison([], [], target_rows=[financial(period_start="2025-07-01")])
    with pytest.raises(ValueError, match="one company"):
        annual_periods([financial(), financial("100000001")], "SELSKAP")


@pytest.fixture
def peer_database(tmp_path):
    database = tmp_path / "peers.sqlite3"
    companies = [company(str(100000000 + i)) for i in range(6)]
    companies[2]["nace_code"] = "62.020"
    companies[3]["nace_code"] = "70.220"
    companies[4]["nace_code"] = None
    registry = []
    for row in companies:
        item = dict.fromkeys(COMPANY_COLUMNS)
        item.update({key: value for key, value in row.items() if key in COMPANY_COLUMNS})
        item["last_updated_at"] = STAMP
        registry.append(item)
    # Large registry-only inventory must never become cached candidates.
    for index in range(2_000):
        item = {**registry[0], "org_number": str(500000000 + index)}
        registry.append(item)
    replace_companies([pd.DataFrame(registry)], STAMP, database)
    rows = [financial(str(100000000 + i), year) for i in range(7) for year in (2024, 2025)]
    upsert_financials(rows, database)  # Includes one orphan cached organisation.
    add_to_shortlist("100000001", db_path=database)
    return database


def test_database_cohorts_are_read_only_and_consistent(peer_database):
    before = peer_database.read_bytes()
    with sqlite3.connect(peer_database) as connection:
        schema = connection.execute("SELECT sql FROM sqlite_master").fetchall()
    result = load_peer_comparison(cohort(), peer_database)
    assert [row["org_number"] for row in result.peers] == ["100000001", "100000005"]
    assert sum(result.excluded_companies.values()) + len(result.peers) == 7
    assert result.excluded_companies["No current registry row"] == 1
    assert result.excluded_companies["Missing/invalid primary NACE"] == 1
    assert len(load_peer_comparison(cohort(industry_level="division"), peer_database).peers) == 3
    assert len(load_peer_comparison(cohort(population="shortlist"), peer_database).peers) == 1
    assert peer_database.read_bytes() == before
    with sqlite3.connect(peer_database) as connection:
        assert connection.execute("SELECT sql FROM sqlite_master").fetchall() == schema
    assert len(peer_table_frame(result, "Target", "Millions")) == 3
    assert "Insufficient sample" in summary_frame(result, "Millions").iloc[0]["Notes"]


def test_database_bounds_no_silent_truncation(peer_database, monkeypatch):
    monkeypatch.setattr(peer_data, "MAX_PEER_CANDIDATES", 1)
    with pytest.raises(PeerCapacityError, match="sampled benchmark"):
        load_peer_comparison(cohort(), peer_database)
    monkeypatch.setattr(peer_data, "MAX_PEER_CANDIDATES", 5_000)
    monkeypatch.setattr(peer_data, "MAX_PEER_FINANCIAL_ROWS", 3)
    with pytest.raises(PeerCapacityError, match="truncated benchmark"):
        load_peer_comparison(cohort(), peer_database)


def test_database_chunking_parameterization_and_query_plan(peer_database, monkeypatch):
    original_connect = peer_data.connect
    statements, plans = [], []

    def traced_connect(path, *, read_only):
        assert read_only is True
        connection = original_connect(path, read_only=True)
        connection.create_function("peer_candidate_reason", 4, cohort().candidate_reason)
        plans.extend(row[3] for row in connection.execute("EXPLAIN QUERY PLAN " + CANDIDATE_SQL + "SELECT * FROM candidates"))
        plans.extend(row[3] for row in connection.execute(
            f"EXPLAIN QUERY PLAN SELECT {', '.join(peer_data.PEER_FINANCIAL_COLUMNS)} "
            "FROM financials WHERE org_number IN (?, ?) ORDER BY org_number, period_end, period_start, account_type LIMIT ?",
            (TARGET, "100000001", 50_001),
        ))
        connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 3)
        connection.set_trace_callback(statements.append)
        return connection

    monkeypatch.setattr(peer_data, "connect", traced_connect)
    result = load_peer_comparison(cohort(industry_level="division"), peer_database)
    assert len(result.peers) == 3
    financial_queries = [query for query in statements if "WHERE org_number IN" in query]
    assert len(financial_queries) == 2  # Target + 3 peers, two bound orgs + LIMIT.
    assert all(" LIMIT " in query and "raw_json" not in query for query in financial_queries)
    assert not any("SCAN c" in plan or "SCAN companies" in plan for plan in plans)
    assert any("SEARCH c USING INDEX" in plan for plan in plans)
    assert any("SEARCH s USING COVERING INDEX" in plan for plan in plans)
    assert any("SEARCH financials USING INDEX" in plan for plan in plans)
    assert not any(query.lstrip().startswith(("INSERT", "UPDATE", "CREATE", "ALTER", "DELETE")) for query in statements)
    print("Peer candidate query plan:", plans)


def test_database_uses_amended_snapshot_once_and_retains_alternatives(peer_database):
    newer = {**financial("100000001"), "revenue": 300, "retrieved_at": "2026-09-08T10:00:00+00:00"}
    upsert_financials([newer, financial("100000001", period_start="2025-07-01", revenue=999)], peer_database)
    result = load_peer_comparison(cohort(), peer_database)
    assert result.peers[0]["revenue"] == 300
    assert result.peers[0]["metrics"]["revenue_yoy"].value == .5
    assert result.excluded_periods["Stub period"] == 1
    assert len(result.peers) == 2


def test_peer_table_pagination_does_not_change_benchmark():
    companies = [company(str(100000001 + i)) for i in range(30)]
    result = comparison(companies, [financial(item["org_number"], revenue=index) for index, item in enumerate(companies)])
    assert result.statistics["revenue"].valid_peers == 30
    assert len(peer_table_frame(result, "Target", "Units", 1)) == 26
    assert len(peer_table_frame(result, "Target", "Units", 2)) == 6
    assert len(distribution_frame(result, "revenue", "Units")) == 31


@pytest.mark.parametrize("target_company,records,expected", [
    (company(), [], "cached full-year"),
    (company(nace_code=None), [financial()], "no valid primary NACE"),
    (company(), [financial(period_start="2025-07-01")], "valid full-year target period"),
])
def test_peer_panel_gates_unavailable_target_without_querying(monkeypatch, target_company, records, expected):
    import src.peer_views as views

    messages = []
    for method in ("subheader", "caption"):
        monkeypatch.setattr(views.st, method, lambda *args, **kwargs: None)
    monkeypatch.setattr(views.st, "info", messages.append)

    def forbidden_query(*args, **kwargs):
        pytest.fail("Unavailable target must not trigger a peer query")

    monkeypatch.setattr(views, "load_peer_comparison", forbidden_query)
    views.render_peer_comparison(target_company, pd.DataFrame(records))
    assert any(expected in message for message in messages)


def test_full_year_start_tie_and_missing_value_do_not_select_an_alternative():
    org = "100000001"
    longer = financial(org, period_start="2024-12-31", revenue=None)  # 366 inclusive days.
    shorter = financial(org, revenue=999)  # 365 days; same end, different identity.
    result = comparison([company(org)], [shorter, longer])
    assert len(result.peers) == 1
    assert result.peers[0]["period_start"] == "2024-12-31"
    assert result.statistics["revenue"].valid_peers == 0  # Never fill from the alternative.
    assert result.excluded_periods["Alternative full-year records"] == 1
