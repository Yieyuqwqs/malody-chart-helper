#!/usr/bin/env python3
"""生成合成点击轨（已知 BPM/Offset 的真值），用于 CI 回归与人工验收。

    python tools/make_clicktrack.py --bpm 128 --offset 1.234 --dur 30 --out click128.wav
"""
from __future__ import annotations

import argparse
import wave
from pathlib import Path

import numpy as np


def make(bpm: float, offset_s: float, duration_s: float, sr: int = 44100,
         jitter: float = 0.0, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(duration_s * sr)
    y = rng.normal(0.0, 0.002, n).astype(np.float32)
    click = (np.exp(-np.arange(int(0.02 * sr)) / (0.004 * sr)) * 0.8).astype(np.float32)
    t = offset_s
    while t < duration_s - 0.05:
        at = t + (rng.normal(0, jitter) if jitter else 0.0)
        i = int(round(at * sr))
        if 0 <= i < n:
            seg = min(len(click), n - i)
            y[i:i + seg] += click[:seg]
        t += 60.0 / bpm
    return y


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bpm", type=float, default=128.0)
    ap.add_argument("--offset", type=float, default=1.234, help="秒")
    ap.add_argument("--dur", type=float, default=30.0)
    ap.add_argument("--sr", type=int, default=44100)
    ap.add_argument("--jitter", type=float, default=0.0, help="秒，模拟演奏抖动")
    ap.add_argument("--out", default="click.wav")
    args = ap.parse_args()

    y = make(args.bpm, args.offset, args.dur, args.sr, args.jitter)
    pcm = np.clip(y, -1.0, 1.0)
    pcm = (pcm * 32767).astype("<i2")
    out = Path(args.out)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(args.sr)
        w.writeframes(pcm.tobytes())
    print(f"{out}  bpm={args.bpm} offset={args.offset}s dur={args.dur}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
