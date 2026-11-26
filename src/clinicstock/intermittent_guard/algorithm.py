from __future__ import annotations

from .contracts import GuardDemand

from collections import defaultdict
from math import ceil
from statistics import median


# 同一领用事件内，相邻两个正领用日最多间隔一天（事件内为连续或隔日的集中领用）。
EPISODE_GAP_DAYS = 2
# 至少观察到三个领用事件，且事件起点间隔全部落在中位数 ±1 天内，才认定节奏清晰。
MIN_EPISODES = 3
CADENCE_TOLERANCE_DAYS = 1


def _episodes(points):
    """把正领用日按间隔归并成领用事件；缺失日（闭店/断供）不在序列里，不会被当成零需求。"""
    positive = [(day, units) for day, units in points if units > 0]
    episodes = []
    current = [positive[0]]
    for earlier, later in zip(positive, positive[1:]):
        if later[0] - earlier[0] <= EPISODE_GAP_DAYS:
            current.append(later)
        else:
            episodes.append(current)
            current = [later]
    episodes.append(current)
    return episodes


def _cadence(starts):
    gaps = [later - earlier for earlier, later in zip(starts, starts[1:])]
    center = median(gaps)
    regular = len(gaps) >= 2 and all(abs(gap - center) <= CADENCE_TOLERANCE_DAYS for gap in gaps)
    return gaps, center, regular


def evaluate_group(points, *, today, horizon=7):
    """points 为已过可售修复、按日结算的 (day, adjusted_units) 序列，只含可观测日。"""
    episodes = _episodes(points)
    starts = [episode[0][0] for episode in episodes]
    totals = [sum(units for _, units in episode) for episode in episodes]
    typical_units = ceil(median(totals))
    evidence = {
        'observed_episodes': len(episodes),
        'episode_starts': starts,
        'episode_totals': totals,
        'typical_issue_units': typical_units,
        'cadence_gap_days': None,
        'next_issue_day': None,
        'days_until_next_issue': None,
        'within_cycle': False,
    }
    if len(episodes) < MIN_EPISODES:
        return False, evidence, 'INSUFFICIENT_EPISODE_HISTORY'
    gaps, center, regular = _cadence(starts)
    evidence['cadence_gap_days'] = center
    if not regular:
        return False, evidence, 'IRREGULAR_EPISODE_CADENCE'
    next_issue = starts[-1] + center
    evidence['next_issue_day'] = next_issue
    evidence['days_until_next_issue'] = next_issue - today
    evidence['within_cycle'] = today <= next_issue <= today + horizon - 1
    if not evidence['within_cycle']:
        return False, evidence, 'NEXT_ISSUE_OUTSIDE_CYCLE'
    return True, evidence, 'NEXT_ISSUE_EXPECTED'


def calculate(records, *, today, horizon=7):
    if not 1 <= horizon <= 45 or today < 0:
        raise ValueError('INVALID_GUARD_PARAMS')
    groups = defaultdict(list)
    for row in records:
        if row.day < today:
            groups[row.store, row.sku].append((row.day, row.adjusted_units))
    result = []
    for (store, sku), points in sorted(groups.items()):
        ordered = sorted(points)
        engaged, evidence, reason = evaluate_group(ordered, today=today, horizon=horizon)
        result.append({
            'store': store,
            'sku': sku,
            'next_issue_expected': engaged,
            'typical_issue_units': evidence['typical_issue_units'],
            'next_issue_day': evidence['next_issue_day'],
            'reason': reason,
            'evidence': evidence,
        })
    return result
