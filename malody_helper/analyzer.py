"""特征分析器：生成器的闭环裁判，也是难度标定工具。

Generator 与 Analyzer 必须共用同一套特征定义，否则"按目标生成"无法验收。
"""
from __future__ import annotations

from collections import Counter
from typing import Dict, List

from .ir import Chart


def _groups(chart: Chart) -> List[List]:
    groups: Dict[int, List] = {}
    for n in chart.notes:
        groups.setdefault(n.tick, []).append(n)
    return [groups[t] for t in sorted(groups)]


def features(chart: Chart, window_s: float = 1.0) -> Dict[str, float]:
    notes = chart.notes
    total = len(notes)
    if total == 0:
        return {"notes": 0.0, "nps_avg": 0.0, "nps_peak": 0.0, "chord_ratio": 0.0,
                "triple_ratio": 0.0, "hold_ratio": 0.0, "jack_ratio": 0.0,
                "max_stream": 0.0, "hand_balance": 0.0}

    grid = chart.grid
    first = grid.seconds_at(notes[0].tick)
    last = grid.seconds_at(max(n.end for n in notes))
    span = max(1e-3, last - first)

    groups = _groups(chart)
    times = sorted(grid.seconds_at(g[0].tick) for g in groups)

    # 1 秒滑窗峰值 NPS（用组内音符总数）
    per_group_count = {grid.seconds_at(g[0].tick): len(g) for g in groups}
    peak = 0.0
    j = 0
    acc = 0.0
    for i, t in enumerate(times):
        acc += per_group_count[t]
        while times[i] - times[j] > window_s:
            acc -= per_group_count[times[j]]
            j += 1
        peak = max(peak, acc / window_s)

    chord = sum(1 for g in groups if len(g) >= 2) / len(groups)
    triple = sum(1 for g in groups if len(g) >= 3) / len(groups)
    holds = sum(1 for n in notes if n.type == "hold") / total

    # jack：同 lane 且间隔 <= 1/8 拍的连续对
    by_lane: Dict[int, List[int]] = {}
    for n in chart.notes:
        by_lane.setdefault(n.lane, []).append(n.tick)
    jack_pairs = 0
    candidates = 0
    gap = max(1, grid.ppq // 8)
    for ticks in by_lane.values():
        ticks.sort()
        for a, b in zip(ticks, ticks[1:]):
            candidates += 1
            if (b - a) <= gap:
                jack_pairs += 1
    jack = jack_pairs / candidates if candidates else 0.0

    # 连打串：连续的单音组
    max_stream = 0
    run = 0
    for g in groups:
        if len(g) == 1:
            run += 1
            max_stream = max(max_stream, run)
        else:
            run = 0

    left = sum(1 for n in notes if n.lane < chart.lanes / 2)
    hand_balance = abs(left - (total - left)) / total

    return {
        "notes": float(total),
        "duration_s": round(span, 3),
        "nps_avg": round(total / span, 3),
        "nps_peak": round(peak, 3),
        "chord_ratio": round(chord, 4),
        "triple_ratio": round(triple, 4),
        "hold_ratio": round(holds, 4),
        "jack_ratio": round(jack, 4),
        "max_stream": float(max_stream),
        "hand_balance": round(hand_balance, 4),
    }


def check(chart: Chart, target=None) -> List[str]:
    """返回与目标预设的偏差清单（空列表 = 达标）。"""
    f = features(chart)
    problems: List[str] = []
    if target is None:
        return problems
    lo, hi = target.nps_avg
    if not (lo * 0.6 <= f["nps_avg"] <= hi * 1.6):
        problems.append(f"nps_avg={f['nps_avg']} 偏离目标 {lo}-{hi} 过多")
    if f["nps_peak"] > target.nps_peak * 1.5:
        problems.append(f"nps_peak={f['nps_peak']} 超过上限 {target.nps_peak}")
    if f["max_stream"] > target.max_stream:
        problems.append(f"最长连打 {f['max_stream']} 超过 {target.max_stream}")
    return problems
