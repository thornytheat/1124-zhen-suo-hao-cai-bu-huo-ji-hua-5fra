import pytest

from clinicstock.pipeline import run, SNAPSHOT, daily_accounting
from clinicstock import intermittent_guard, outage_today, usage_receipts
from clinicstock.pipeline import read_warehouse


NORTH = '北区处置室'
INTERMITTENT = {'DRESS-08', 'GLOVE-02'}


def guard_stage(plan):
    stage = next(item for item in plan['stages'] if item['title'] == '间歇领用守护')
    return {(row['store'], row['sku']): row for row in stage['records']}


def carton_stage(plan):
    stage = next(item for item in plan['stages'] if item['title'] == '整箱分配')
    return {(row['store'], row['sku']): row for row in stage['records']}


def test_north_intermittent_items_are_flagged_for_next_issue_within_cycle():
    plan = run()
    guard = guard_stage(plan)
    for sku in INTERMITTENT:
        line = guard[(NORTH, sku)]
        assert line['next_issue_expected'] is True
        assert line['reason'] == 'NEXT_ISSUE_EXPECTED'
        assert SNAPSHOT <= line['next_issue_day'] <= SNAPSHOT + 6
        assert line['evidence']['observed_episodes'] >= 3


def test_closed_and_supply_outage_days_are_not_treated_as_zero_demand():
    data = read_warehouse()
    tickets = usage_receipts.evaluate(data['receipts'], as_of=SNAPSHOT)
    periods = outage_today.evaluate(daily_accounting(tickets['records'], data['daily']), today=SNAPSHOT)
    eligible = [
        row for row in periods['records']
        if row['store'] == NORTH and row['sku'] in INTERMITTENT
    ]
    closed = [row for row in eligible if row['reason'] in {'CLOSED_SESSION', 'SEVERE_CENSORING'}]
    assert closed and all(not row['eligible'] for row in closed)
    # 守护模块只接收可观测日，闭店/断供日不会以零用量进入节奏判断。
    known = [row for row in eligible if row['eligible']]
    view = intermittent_guard.evaluate(known, today=SNAPSHOT)['records']
    by_sku = {row['sku']: row for row in view if row['store'] == NORTH}
    for sku in INTERMITTENT:
        evidence_days = [
            day for episode in by_sku[sku]['evidence']['episode_starts'] for day in [episode]
        ]
        assert not any(day in {row['day'] for row in closed} for day in evidence_days)


def test_sparse_history_item_remains_manual_instead_of_auto_buying():
    plan = run()
    guard = guard_stage(plan)
    cartons = carton_stage(plan)
    gauze = guard[(NORTH, 'GAUZE-14')]
    assert gauze['next_issue_expected'] is False
    assert gauze['reason'] == 'INSUFFICIENT_EPISODE_HISTORY'
    assert cartons[(NORTH, 'GAUZE-14')]['state'] == '待人工'


def test_guard_items_buy_at_most_one_case_when_budget_allows():
    plan = run(100)
    cartons = carton_stage(plan)
    for sku in INTERMITTENT:
        line = cartons[(NORTH, sku)]
        assert line['requested_cases'] == 1 and line['allocated_cases'] == 1
        assert line['reason'] == 'INTERMITTENT_NEXT_ISSUE_COVER'
        assert line['on_hand'] + line['inbound'] + line['allocated_cases'] * line['pack'] <= line['cold_capacity']


def test_recalculation_with_same_capacity_is_identical():
    first = run(48)
    second = run(48)
    assert first == second


def test_guard_judgment_changes_when_a_late_issue_receipt_arrives():
    data = read_warehouse()
    key = (NORTH, 'GLOVE-02')
    tickets = usage_receipts.evaluate(data['receipts'], as_of=SNAPSHOT)
    periods = outage_today.evaluate(daily_accounting(tickets['records'], data['daily']), today=SNAPSHOT)
    known = [row for row in periods['records'] if row['eligible']]
    before = {
        (row['store'], row['sku']): row
        for row in intermittent_guard.evaluate(known, today=SNAPSHOT)['records']
    }[key]
    # 晚到一条最近一次领用事件（业务日 80，当天原本无凭证）的补记凭证，记账日 84 才入账，
    # 重算时改变这次事件的总量与一次典型领用规模。
    late = dict(data['receipts'][0])
    late.update({'sku': 'GLOVE-02', 'store': NORTH, 'ticket': 'RC-LATE-01',
                 'movement': 'issue', 'day': 80, 'posted': SNAPSHOT - 1,
                 'units': 18, 'unit': 'piece', 'pack': 16, 'revision': 1})
    revised_tickets = usage_receipts.evaluate(data['receipts'] + [late], as_of=SNAPSHOT)
    # 第 80 天的营业会话已存在于样例中，晚到凭证经日结算并入当天的净领用。
    revised_periods = outage_today.evaluate(
        daily_accounting(revised_tickets['records'], data['daily']), today=SNAPSHOT,
    )
    revised_known = [row for row in revised_periods['records'] if row['eligible']]
    after = {
        (row['store'], row['sku']): row
        for row in intermittent_guard.evaluate(revised_known, today=SNAPSHOT)['records']
    }[key]
    # 晚到记录补进最近一次事件：事件数与下次领用日不变，但一次典型领用的规模被修正。
    assert after['evidence']['observed_episodes'] == before['evidence']['observed_episodes']
    assert after['next_issue_day'] == before['next_issue_day']
    assert after['typical_issue_units'] != before['typical_issue_units']
    assert after['evidence']['episode_totals'][-1] != before['evidence']['episode_totals'][-1]


def test_critical_lines_keep_priority_over_guard_lines_under_tight_budget():
    plan = run(3)
    cartons = carton_stage(plan)
    critical_bought = [
        line for line in cartons.values()
        if line['critical'] and line['allocated_cases'] > 0
    ]
    guard_bought = [
        line for line in cartons.values()
        if line['forecast'] == 0 and line['guard_next_issue'] and line['allocated_cases'] > 0
    ]
    # 紧张额度下先满足关键耗材；守护行即使未中标也只能是预算受限而非被静默判零。
    assert critical_bought
    assert not guard_bought
    for sku in INTERMITTENT:
        line = cartons[(NORTH, sku)]
        assert line['requested_cases'] == 1 and line['reason'] == 'BUDGET_LIMIT'
