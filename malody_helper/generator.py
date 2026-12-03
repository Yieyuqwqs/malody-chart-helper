"""基础谱面骨架生成器。

产出定位：**可编辑的运动量骨架**，不是成品谱（docs/04-generator-difficulty.md）。
保证：落在网格上、密度受控、难度可分档、无硬伤；不保证好听、不保证照顾旋律。
"""
from __future__ import annotations

import itertools
import random
from typing import Callable, List, Optional, Sequence

import numpy as np

from .difficulty import DifficultyTarget, get_preset
from .ir import BeatGrid, Chart, Note


# ---------------------------------------------------------------- 强度曲线

def intensity_curve(y: np.ndarray, sr: int, win: float = 1.0, smooth: int = 2) -> Callable[[float], float]:
    """从 RMS 能量构造 0..1 的段落强度曲线。"""
    if y.size == 0:
        return lambda t: 0.5
    step = max(1, int(sr * win))
    n = max(1, y.size // step)
    rms = np.array([float(np.sqrt(np.mean(y[i * step:(i + 1) * step] ** 2) + 1e-12)) for i in range(n)])
    ref = float(np.percentile(rms, 90)) or 1.0
    curve = np.clip(rms / ref, 0.0, 1.0)
    if smooth > 1:
        kernel = np.ones(smooth) / smooth
        curve = np.convolve(curve, kernel, mode="same")

    def fn(t: float) -> float:
        idx = int(t / win)
        idx = min(max(idx, 0), len(curve) - 1)
        return float(curve[idx])

    return fn


# ---------------------------------------------------------------- 车道分配

def _lane_cost(combo: Sequence[int], prev: Sequence[int], lanes: int) -> float:
    if not prev:
        return 0.0
    cost = 0.0
    for lane in combo:
        if lane in prev:
            cost += 4.0
        cost += 0.6 * min(abs(lane - p) for p in prev) / max(1, lanes - 1)
    half = lanes / 2.0
    if all(l < half for l in combo) and all(p < half for p in prev):
        cost += 1.5
    if all(l >= half for l in combo) and all(p >= half for p in prev):
        cost += 1.5
    return cost


def _choose_lanes(rng: random.Random, prev: Sequence[int], size: int, lanes: int) -> List[int]:
    size = max(1, min(size, lanes))
    combos = list(itertools.combinations(range(lanes), size))
    if not prev:
        return list(rng.choice(combos))
    scored = [(_lane_cost(c, prev, lanes) + rng.random() * 0.8, c) for c in combos]
    scored.sort(key=lambda x: x[0])
    return list(scored[0][1])


# ---------------------------------------------------------------- 主流程

def generate(grid: BeatGrid, duration_s: float,
             intensity: Optional[Callable[[float], float]] = None,
             preset: str | DifficultyTarget = "hard",
             seed: int = 0, lanes: int = 4) -> Chart:
    target = get_preset(preset) if isinstance(preset, str) else preset
    rng = random.Random(seed)
    chart = Chart(grid=grid, lanes=lanes, meta={"seed": seed, "preset": target.name})
    total_tick = int(grid.tick_at_seconds(duration_s))
    beat = grid.ppq

    # 休息段排布
    rests: List[tuple] = []
    t = target.rest_interval
    while t + target.rest_len < duration_s - 1.0:
        rests.append((int(grid.tick_at_seconds(t)), int(grid.tick_at_seconds(t + target.rest_len))))
        t += target.rest_interval + target.rest_len

    def in_rest(tick: int) -> bool:
        return any(a <= tick < b for a, b in rests)

    lo, hi = target.nps_avg
    tick = 0
    prev_lanes: List[int] = []
    placed = 0
    skipped_rest = 0

    while tick < total_tick:
        if in_rest(tick):
            skipped_rest += 1
            tick += beat
            continue

        inten = intensity(grid.seconds_at(tick)) if intensity else 0.5
        sec_per_beat = 60.0 / grid._bpm_at(tick)  # noqa: SLF001 - 同包内部换算
        nps = lo + (hi - lo) * inten
        per_beat = nps * sec_per_beat
        slots = min(target.max_subdiv, max(1, int(round(per_beat))))
        step = max(1, beat // slots)

        cand = list(range(0, beat, step))
        k = max(1, min(len(cand), int(round(per_beat))))
        picks = [0]
        pool = cand[1:]
        rng.shuffle(pool)
        picks += sorted(pool[:k - 1])

        for off in picks:
            pos = tick + off
            if pos >= total_tick:
                break
            chord = 1
            if off == 0 and rng.random() < target.triple_ratio:
                chord = 3
            elif rng.random() < target.chord_ratio:
                chord = 2
            lanes_sel = _choose_lanes(rng, prev_lanes, chord, lanes)
            for lane in lanes_sel:
                chart.notes.append(Note(tick=pos, lane=lane, gid=f"{seed}"))
                placed += 1
            prev_lanes = lanes_sel
        tick += beat

    _inject_holds(chart, rng, target, beat)
    _repair(chart, target, beat)
    chart.sort()

    chart.gen_log.append(f"preset={target.name} seed={seed} notes={len(chart.notes)} "
                         f"rests={len(rests)} skipped_beats={skipped_rest}")
    if not chart.notes:
        chart.gen_log.append("警告：未生成任何音符（音频可能静音或过短）")
    return chart


def _inject_holds(chart: Chart, rng: random.Random, target: DifficultyTarget, beat: int) -> None:
    by_lane: dict = {}
    for n in chart.notes:
        by_lane.setdefault(n.lane, []).append(n.tick)
    for ticks in by_lane.values():
        ticks.sort()

    count = 0
    for n in chart.notes:
        if n.type != "tap":
            continue
        if rng.random() >= target.hold_ratio * 0.6:
            continue
        dur = beat * rng.choice([1, 1, 2])
        nxt = [t for t in by_lane.get(n.lane, []) if t > n.tick]
        if nxt and nxt[0] <= n.tick + dur + beat // 4:
            continue
        try:
            n.type = "hold"
            n.end_tick = n.tick + dur
            count += 1
        except ValueError:
            continue
    if count:
        chart.gen_log.append(f"长条注入 {count} 个")


def _repair(chart: Chart, target: DifficultyTarget, beat: int) -> None:
    seen = set()
    deduped = []
    for n in chart.notes:
        key = (n.tick, n.lane)
        if key in seen:
            continue
        seen.add(key)
        deduped.append(n)
    if len(deduped) != len(chart.notes):
        chart.gen_log.append(f"修复：去除同 tick 同 lane 重复 {len(chart.notes) - len(deduped)} 个")
    chart.notes = deduped

    # hold 与后续同 lane 音符冲突则降级为 tap
    by_lane: dict = {}
    for n in chart.notes:
        by_lane.setdefault(n.lane, []).append(n)
    fixed = 0
    for notes in by_lane.values():
        notes.sort(key=lambda x: x.tick)
        for a, b in zip(notes, notes[1:]):
            if a.type == "hold" and a.end_tick is not None and b.tick < a.end_tick:
                a.type = "tap"
                a.end_tick = None
                fixed += 1
    if fixed:
        chart.gen_log.append(f"修复：{fixed} 个长条与后续音符冲突，已降级为 tap")

    # 连打串长度限制：超过 max_stream 的整组丢弃
    chart.sort()
    groups: List[List[Note]] = []
    for note in chart.notes:
        if groups and groups[-1][0].tick == note.tick:
            groups[-1].append(note)
        else:
            groups.append([note])

    kept: List[Note] = []
    run = 0
    dropped = 0
    for group in groups:
        if len(group) == 1:
            run += 1
            if run > target.max_stream:
                dropped += 1
                continue
        else:
            run = 0
        kept.extend(group)
    if dropped:
        chart.gen_log.append(f"修复：{dropped} 个连续单押超出上限 {target.max_stream}，已丢弃")
    chart.notes = kept
