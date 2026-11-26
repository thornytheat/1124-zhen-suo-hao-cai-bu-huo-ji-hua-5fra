from dataclasses import replace
import math

import pytest

from clinicstock.carton_budget.contracts import PurchaseRequest, InvalidRow, parse
from clinicstock.carton_budget.service import evaluate, validate
from clinicstock.carton_budget import algorithm

def request(sku='W1',**changes):
    return dict(sku=sku,store='门诊',pack=10,case_cost=850,on_hand=14,inbound=0,forecast=65,buffer=9,
                validated=True,critical=False,cold_capacity=100,min_term_days=4)|changes


def test_reorder_rounds_exact_shortage_without_overbuy():
    row=evaluate([request()],money=10000)['records'][0]
    assert row['shortage']==60 and row['allocated_cases']==6


def test_inbound_stock_removes_shortage_before_case_rounding():
    row=evaluate([request(inbound=18)],money=10000)['records'][0]
    assert row['shortage']==42 and row['allocated_cases']==5


def test_hard_cold_space_limit_cannot_round_up():
    row=evaluate([request(cold_capacity=30)],money=10000)['records'][0]
    assert row['allocated_cases']==1 and row['reason']=='COLD_OR_TURNOVER_LIMIT'


def test_critical_supply_receives_tie_break_even_if_later_identifier():  # TRAP-19
    items=[request(),request('W9',critical=True)]
    one=evaluate(items,money=850)['records']
    assert [row['allocated_cases'] for row in one]==[0,1]
    assert evaluate(reversed(items),money=850)['records']==one


def test_integer_budget_conservation_for_mixed_costs():
    rows=evaluate([request(),request('W2',case_cost=2200),request('W3',case_cost=1320)],money=6850)['records']
    assert sum(row['spent'] for row in rows)+rows[0]['budget_remaining']==6850
    assert all(row['budget_remaining']==rows[0]['budget_remaining'] for row in rows)


def test_untrusted_forecast_is_not_assigned_spend():
    row=evaluate([request(validated=False)],money=75000)['records'][0]
    assert row['spent']==0 and row['shortage'] is None
    assert row['state']=='待人工'


def test_separate_stockrooms_can_buy_the_same_sku():
    rows=evaluate([request(),request(store='化验')],money=10200)['records']
    assert [row['allocated_cases'] for row in rows]==[6,6]


def test_conflicting_warehouse_snapshot_cannot_be_resolved_by_processing_order():
    with pytest.raises(ValueError,match='STOCK_POSITION_CONFLICT'):
        evaluate([request(),request(on_hand=2)])


def intermittent(sku='W8',**changes):
    base=dict(sku=sku,store='门诊',pack=10,case_cost=900,on_hand=10,inbound=0,forecast=0,buffer=40,
              validated=True,critical=False,cold_capacity=100,min_term_days=4,
              guard_next_issue=True,guard_typical_units=30)
    return base|changes


def test_guard_covers_one_typical_issue_with_a_single_case():
    row=evaluate([intermittent()],money=10000)['records'][0]
    assert row['allocated_cases']==1 and row['requested_cases']==1
    assert row['shortage']==20 and row['reason']=='INTERMITTENT_NEXT_ISSUE_COVER'


def test_guard_never_buys_more_than_one_case_even_if_gap_is_large():
    row=evaluate([intermittent(guard_typical_units=95,on_hand=0,cold_capacity=500,min_term_days=60)],
                 money=100000)['records'][0]
    assert row['allocated_cases']==1 and row['requested_cases']==1
    assert row['shortage']==95


def test_guard_stays_idle_when_on_hand_covers_the_typical_issue():
    row=evaluate([intermittent(on_hand=25,inbound=5)],money=10000)['records'][0]
    assert row['allocated_cases']==0 and row['requested_cases']==0
    assert row['reason']=='NO_REPLENISHMENT'


def test_guard_respects_cold_capacity_as_a_hard_limit():
    # 剩余冷位恰好一箱：需求在但物理上放不进整箱时，一箱都不能采。
    row=evaluate([intermittent(cold_capacity=19,on_hand=10)],money=10000)['records'][0]
    assert row['allocated_cases']==0 and row['reason']=='COLD_OR_TURNOVER_LIMIT'
    # 剩余冷位刚好容纳一箱时可以采，但仍然只有一箱。
    fit=evaluate([intermittent(cold_capacity=20,on_hand=10)],money=10000)['records'][0]
    assert fit['allocated_cases']==1 and fit['requested_cases']==1
    assert fit['reason']=='INTERMITTENT_NEXT_ISSUE_COVER'


def test_zero_forecast_without_guard_evidence_remains_unpurchased():
    row=evaluate([request(forecast=0,guard_next_issue=False)],money=75000)['records'][0]
    assert row['allocated_cases']==0 and row['reason']=='NO_REPLENISHMENT'


def test_unvalidated_forecast_ignores_guard_and_keeps_manual_review():
    row=evaluate([intermittent(validated=False)],money=75000)['records'][0]
    assert row['state']=='待人工' and row['allocated_cases']==0 and row['shortage'] is None


def test_critical_guard_line_outranks_standard_line_under_the_same_budget():
    standard=intermittent('W1')
    critical=intermittent('W2',critical=True)
    outcome=evaluate([standard,critical],money=900)['records']
    assert [line['allocated_cases'] for line in outcome]==[0,1]
    assert evaluate(list(reversed([standard,critical])),money=900)['records']==outcome


def test_guard_defaults_are_absent_for_legacy_payloads():
    parsed=parse(request())
    assert parsed.guard_next_issue is False and parsed.guard_typical_units==0


def test_guard_flag_does_not_cap_positive_forecast_replenishment():
    row=evaluate([request(guard_next_issue=True,guard_typical_units=30)],money=100000)['records'][0]
    assert row['allocated_cases']==6 and row['reason']=='REQUESTED'
