from dataclasses import asdict, replace
from datetime import date, timedelta
import hashlib
import json

import pytest

from src.financial_scoring import assess_financials, anchor_score
from src.financial_score_policy import CANONICAL_FINANCIAL_V1 as POLICY


COMPANY = {"org_number": "123456789", "name": "Synthetic operating AS", "nace_code": "62.010"}
AS_OF = date(2026, 9, 15)


def test_financial_v1_matches_independently_pinned_approved_policy():
    """Lock every parameter to the Approach B approval in Questions (2026-09-15)."""
    # Independent expected digest, not generated from the policy under test.
    # Intentional policy changes require a reviewed new version, not blindly
    # updating this financial-v1 snapshot to make a changed configuration pass.
    expected_fingerprint = "b414fd5c441ce7f0011149f80c825899c80ed8f97bbcabb7df843554ab3ddaba"
    assert POLICY.version == "financial-v1"
    assert POLICY.kind == "canonical"
    serialized = json.dumps(asdict(POLICY), sort_keys=True, separators=(",", ":"))
    assert hashlib.sha256(serialized.encode()).hexdigest() == expected_fingerprint
    assert POLICY.fingerprint == expected_fingerprint


def records(growth=.10, margin=.15, equity=.40):
    current = dict(org_number=COMPANY["org_number"], period_start="2025-01-01", period_end="2025-12-31",
                   account_type="SELSKAP", currency="NOK", revenue=110., operating_profit=110*margin,
                   equity=equity*100, total_assets=100., annual_result=5., retrieved_at="2026-09-01T00:00:00+00:00",
                   source="Synthetic fixture")
    previous = {**current, "period_start": "2024-01-01", "period_end": "2024-12-31", "revenue": 110/(1+growth)}
    return [current, previous]


@pytest.mark.parametrize("growth,margin,equity,raw,final", [
    (.10,.15,.40,85,85), (-.15,-.02,.10,14.4,14.4), (.20,.20,.05,68.5,59),
    (0,.10,.40,74.375,74.375), (.10,.15,-.05,54.375,25),
])
def test_approved_examples(growth,margin,equity,raw,final):
    result = assess_financials(COMPANY, records(growth,margin,equity), as_of=AS_OF)
    assert result.raw_score == pytest.approx(raw)
    assert result.score == pytest.approx(final)
    assert result.coverage_weight == 100
    assert result.eligible_for_current_ranking


@pytest.mark.parametrize("component", POLICY.components)
def test_anchors_boundaries_midpoints_and_saturation(component):
    for x,y in component.anchors:
        assert anchor_score(x,component.anchors) == pytest.approx(y)
    for (x1,y1),(x2,y2) in zip(component.anchors,component.anchors[1:]):
        assert anchor_score((x1+x2)/2,component.anchors) == pytest.approx((y1+y2)/2)
    assert anchor_score(-100,component.anchors) == 0
    assert anchor_score(100,component.anchors) == 100


@pytest.mark.parametrize("equity,cap", [(0,25),(-.01,25),(.00001,59),(.09999,59),(.10,None)])
def test_cap_boundaries(equity,cap):
    result = assess_financials(COMPANY,records(.20,.20,equity),as_of=AS_OF)
    assert result.score == pytest.approx(min(result.raw_score,cap) if cap else result.raw_score)


def test_loss_caps_combine_and_zero_ebit_is_not_loss():
    result = assess_financials(COMPANY,records(.20,-.001,-.01),as_of=AS_OF)
    assert {c['maximum'] for c in result.caps} == {25,49}
    assert result.score <= 25
    assert not assess_financials(COMPANY,records(.20,0,.40),as_of=AS_OF).caps


def test_missing_history_is_not_normalized_and_missing_equity_has_no_subtotal():
    rows = records()
    result = assess_financials(COMPANY,rows[:1],as_of=AS_OF)
    assert (result.status,result.partial_points,result.partial_maximum) == ("partial",70,80)
    assert result.raw_score is result.score is None
    assert not result.eligible_for_current_ranking
    rows[0]['equity'] = None
    result = assess_financials(COMPANY,rows,as_of=AS_OF)
    assert result.partial_points is result.score is None
    assert result.coverage_weight == 65


@pytest.mark.parametrize("field,value", [("revenue",0),("revenue",-1),("total_assets",0),("operating_profit",None),("equity",float('nan'))])
def test_invalid_required_inputs(field,value):
    rows = records()
    rows[0][field] = value
    assert assess_financials(COMPANY,rows,as_of=AS_OF).score is None


@pytest.mark.parametrize("change", [dict(currency="EUR"),dict(revenue=0),dict(period_end="2024-06-30",period_start="2023-07-01"),dict(period_start="2023-01-01",period_end="2023-12-31")])
def test_growth_requires_comparable_preceding_year(change):
    rows = records()
    rows[1].update(change)
    assert assess_financials(COMPANY,rows,as_of=AS_OF).status == "partial"


def test_scope_period_selection_and_future_withholding():
    rows = records()
    group = [{**r,"account_type":"KONSERN"} for r in rows]
    result = assess_financials(COMPANY,group+rows,as_of=AS_OF)
    assert result.account_type == "SELSKAP"
    assert assess_financials(COMPANY,group,as_of=AS_OF).account_type == "KONSERN"
    stub = {**rows[0],"period_start":"2026-01-01","period_end":"2026-06-30"}
    with_stub = assess_financials(COMPANY,[stub]+rows,as_of=AS_OF)
    assert with_stub.score == result.score
    assert any('Newer non-annual' in w for w in with_stub.warnings)
    assert assess_financials(COMPANY,rows,as_of=date(2025,6,1)).score is None


def test_freshness_boundary_and_refresh_does_not_change_points():
    rows = records()
    end = date(2025,12,31)
    at = assess_financials(COMPANY,rows,as_of=end+timedelta(days=730))
    after = assess_financials(COMPANY,rows,as_of=end+timedelta(days=731))
    assert not at.historical and after.historical
    assert at.score == after.score
    assert not after.eligible_for_current_ranking
    for age, expected in [(90,False),(91,True)]:
        rows[0]['retrieved_at'] = (AS_OF-timedelta(days=age)).isoformat()+'T00:00:00+00:00'
        result = assess_financials(COMPANY,rows,as_of=AS_OF)
        assert any('Refresh advised' in w for w in result.warnings) == expected
        assert result.score == 85


def test_canonical_identity_custom_configuration_and_evidence_snapshot():
    changed = replace(POLICY, historical_after_days=1)
    with pytest.raises(ValueError,match='distinct custom'):
        assess_financials(COMPANY,records(),policy=changed,as_of=AS_OF)
    custom = replace(changed,kind='custom',version='custom-example-v1')
    result = assess_financials(COMPANY,records(),policy=custom,as_of=AS_OF)
    assert result.policy_fingerprint != POLICY.fingerprint
    assert result.historical
    assert not result.eligible_for_current_ranking
    rows = records()
    canonical = assess_financials(COMPANY,rows,as_of=AS_OF)
    rows[0]['revenue'] = 999
    assert canonical.evidence[0]['revenue'] == 110
    assert canonical.policy_parameters['components'][0]['weight'] == 45


def test_applicability_and_no_peer_inputs():
    for code in ('64.200','65.110','66.190'):
        assert assess_financials({**COMPANY,'nace_code':code},records(),as_of=AS_OF).status == 'not_applicable'
    assert assess_financials({**COMPANY,'nace_code':None},records(),as_of=AS_OF).score is None
    assert assess_financials(COMPANY,[],as_of=AS_OF).score is None
    with pytest.raises(ValueError,match='belong'):
        assess_financials({**COMPANY,'org_number':'987654321'},records(),as_of=AS_OF)
