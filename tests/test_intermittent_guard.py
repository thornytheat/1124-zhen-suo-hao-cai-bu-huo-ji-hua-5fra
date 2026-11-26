import pytest

from clinicstock.intermittent_guard.service import evaluate, validate
from clinicstock.intermittent_guard import algorithm


def row(day, units, sku='W1', store='北区处置室'):
    return dict(sku=sku, store=store, day=day, adjusted_units=units)


def burst_series(*, first=1, gap=11, width=3, units=20, zero_days=0):
    """每 gap 天开启一次、连续 width 天有领用的间歇序列。"""
    points = []
    for burst in range(6):
        start = first + burst * gap
        for offset in range(width):
            points.append(row(start + offset, units))
        for offset in range(width, gap):
            points.append(row(start + offset, 0))
    return points


def test_regular_episode_cadence_predicts_next_issue_inside_cycle():
    records = burst_series()
    result = evaluate(records, today=67, horizon=7)['records'][0]
    assert result['next_issue_expected'] is True
    assert result['reason'] == 'NEXT_ISSUE_EXPECTED'
    assert result['next_issue_day'] == 67
    assert result['evidence']['cadence_gap_days'] == 11
    assert result['evidence']['observed_episodes'] == 6


def test_next_issue_beyond_horizon_is_not_actionable():
    result = evaluate(burst_series(), today=60, horizon=7)['records'][0]
    assert result['next_issue_expected'] is False
    assert result['reason'] == 'NEXT_ISSUE_OUTSIDE_CYCLE'
    assert result['evidence']['within_cycle'] is False


def test_two_episodes_are_not_enough_evidence_and_stay_manual():
    points = [row(1, 20), row(2, 20), row(12, 20), row(13, 20)]
    result = evaluate(points, today=20)['records'][0]
    assert result['next_issue_expected'] is False
    assert result['reason'] == 'INSUFFICIENT_EPISODE_HISTORY'


def test_irregular_cadence_does_not_commit_a_purchase():
    starts = [1, 12, 19, 33, 42]
    points = []
    for start in starts:
        points.extend([row(start, 20), row(start + 1, 20)])
    result = evaluate(points, today=48)['records'][0]
    assert result['next_issue_expected'] is False
    assert result['reason'] == 'IRREGULAR_EPISODE_CADENCE'


def test_missing_days_never_count_as_zero_demand():
    # 第 5、6 天整段缺失（闭店/断供），序列里没有这两天，节奏判断与它们无关。
    points = [row(1, 20), row(2, 20), row(3, 20), row(4, 20),
              row(7, 20), row(8, 20), row(9, 20)]
    episodes = algorithm._episodes(sorted((r['day'], r['adjusted_units']) for r in points))
    assert [[d for d, _ in episode] for episode in episodes] == [[1, 2, 3, 4], [7, 8, 9]]


def test_closed_day_inside_a_burst_keeps_one_episode_when_absent():
    # 第 11 天闭店（缺失、不进序列），第 10、12 天的领用仍属同一次集中领用事件。
    episodes = algorithm._episodes([(10, 20), (12, 20)])
    assert [[d for d, _ in episode] for episode in episodes] == [[10, 12]]
    # 观测零需求把两个正领用日隔开三天时，才会拆成两个事件。
    split = algorithm._episodes([(10, 20), (11, 0), (13, 20)])
    assert [[d for d, _ in episode] for episode in split] == [[10], [13]]


def test_late_arriving_issue_can_bring_next_issue_into_the_cycle():
    base = burst_series(first=1, gap=11, width=2)
    before = evaluate(base, today=60, horizon=7)['records'][0]
    # 晚到的领用记录（第 67 天，记账日不早于业务日）把最近一次事件补全，
    # 下一次领用的判断随之改变并落入本周期。
    updated = base + [row(67, 20)]
    after = evaluate(updated, today=67, horizon=7)['records'][0]
    assert before['next_issue_expected'] is False
    assert before['reason'] == 'NEXT_ISSUE_OUTSIDE_CYCLE'
    assert after['next_issue_expected'] is True
    assert after['next_issue_day'] == 67
    # 晚到记录改变了下一次领用的判断：基准里第 67 天还是预测中的未来事件。
    assert before['next_issue_day'] == 67 and before['evidence']['within_cycle'] is False


def test_typical_issue_uses_whole_episode_median_not_single_day():
    points = burst_series(units=10, width=3)
    result = evaluate(points, today=67)['records'][0]
    assert result['typical_issue_units'] == 30


def test_future_rows_at_watermark_are_ignored():
    base = evaluate(burst_series(), today=67)['records']
    tampered = evaluate(burst_series() + [row(90, 999)], today=67)['records']
    assert base == tampered


def test_evaluation_is_order_independent_and_deterministic():
    records = burst_series()
    first = evaluate(records, today=67)
    second = evaluate(list(reversed(records)), today=67)
    assert first == second
    assert evaluate(records, today=67) == first


def test_separate_stores_keep_independent_judgments():
    records = burst_series() + [r | {'store': '东区诊室'} for r in burst_series(units=5)]
    rows = evaluate(records, today=67)['records']
    assert {(r['store'], r['typical_issue_units']) for r in rows} == {
        ('北区处置室', 60), ('东区诊室', 15),
    }


def test_invalid_rows_are_rejected_with_line_numbers():
    outcome = evaluate([{'sku': 'W1', 'store': '北区', 'day': 1, 'adjusted_units': -1}], today=10)
    assert outcome['accepted_count'] == 0 and outcome['rejected_count'] == 1
    assert outcome['errors'][0]['code'] == 'OUT_OF_RANGE'
    assert validate([]) == ([], [])


def test_bad_horizon_and_watermark_are_rejected():
    with pytest.raises(ValueError, match='INVALID_GUARD_PARAMS'):
        evaluate([row(1, 1)], today=10, horizon=0)
    with pytest.raises(ValueError, match='INVALID_GUARD_PARAMS'):
        evaluate([row(1, 1)], today=-1)
