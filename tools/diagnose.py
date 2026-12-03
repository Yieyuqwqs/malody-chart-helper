#!/usr/bin/env python3
"""检测器诊断：打印得分曲线，用于定位 BPM/Offset 精度问题（CI 里也会跑，非阻塞）。"""
from __future__ import annotations

import sys

import numpy as np

from malody_helper.analysis import (
    EPS, HOP, detect, grid_score, onset_envelope, phase_histogram, refine_period,
)
from malody_helper.cli import make_click_track


def scan(env, lo, hi, step):
    rows = []
    for p in np.arange(lo, hi + 1e-9, step):
        phase, score, _ = phase_histogram(env, float(p))
        rows.append((float(p), score, grid_score(env, float(p), phase), phase))
    return rows


def main() -> int:
    for bpm, offset in ((128.0, 1.234), (100.0, 0.75)):
        y = make_click_track(bpm, offset, 30.0)
        env = onset_envelope(y, 44100, hop=HOP)
        p_true = 60.0 / bpm / (HOP / 44100.0)
        print(f"\n=== {bpm}BPM  p_true={p_true:.4f} frames  env_frames={env.size} "
              f"nonzero={(env > 0.05).sum()}")
        rows = scan(env, p_true - 2.0, p_true + 2.0, 0.02)
        best = max(rows, key=lambda r: r[1])
        print(f"  scan best p={best[0]:.3f} hist_score={best[1]:.3f} "
              f"grid_score={best[2]:.3f} bpm={60.0 / (best[0] * HOP / 44100):.3f}")
        at_true = min(rows, key=lambda r: abs(r[0] - p_true))
        print(f"  at p_true: hist_score={at_true[1]:.3f} grid_score={at_true[2]:.3f}")
        for r in sorted(rows, key=lambda r: -r[1])[:5]:
            print(f"    p={r[0]:7.3f} hist={r[1]:7.3f} grid={r[2]:7.3f} "
                  f"bpm={60.0 / (r[0] * HOP / 44100):8.3f} phase={r[3]:.3f}")
        refined = refine_period(env, best[0])
        print(f"  refine -> p={refined[0]:.4f} score={refined[1]:.3f} "
              f"bpm={60.0 / (refined[0] * HOP / 44100):.4f}")
        res = detect(y, 44100)
        for i, h in enumerate(res.candidates):
            print(f"  cand{i}: bpm={h.bpm:.4f} conf={h.confidence:.3f} score={h.score:.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
