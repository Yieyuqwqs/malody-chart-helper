"""命令行入口：先跑通算法与格式，GUI 后置。

    python -m malody_helper detect   song.mp3 --json
    python -m malody_helper gen      song.mp3 --preset hard --out chart.mc
    python -m malody_helper probe    official.mcz
    python -m malody_helper roundtrip official.mcz
    python -m malody_helper selftest
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from . import __version__
from .analyzer import features
from .analysis import detect, onset_envelope
from .audio_io import load_mono
from .difficulty import PRESETS, get_preset
from .format_malody import export_obj, load_obj, probe, roundtrip, save_obj
from .generator import generate, intensity_curve
from .ir import BeatGrid, BpmSegment


def _load(args):
    y, sr = load_mono(args.audio, sr=args.sr)
    return y, sr


def _grid_from_args(args, res=None) -> BeatGrid:
    if args.bpm:
        return BeatGrid.constant(args.bpm, (args.offset_ms or 0.0) / 1000.0 * args.sr, args.sr)
    if res is None or res.best is None:
        raise SystemExit("自动检测失败，请用 --bpm/--offset-ms 手动指定")
    return res.to_grid(0)


def cmd_detect(args) -> int:
    y, sr = _load(args)
    res = detect(y, sr, hop=args.hop)
    if args.json:
        print(json.dumps(res.as_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"sr={sr} hop={args.hop} duration={res.duration:.2f}s")
        for i, h in enumerate(res.candidates):
            mark = "倍速歧义" if h.ambiguous_with else ""
            print(f"  #{i} bpm={h.bpm:8.3f} offset={h.offset_seconds * 1000:8.2f}ms "
                  f"score={h.score:5.2f} conf={h.confidence:4.2f} {mark}")
        for note in res.notes:
            print(f"  ! {note}")
    return 0 if res.candidates else 2


def cmd_gen(args) -> int:
    y, sr = _load(args)
    res = detect(y, sr, hop=args.hop)
    grid = _grid_from_args(args, res)

    duration = len(y) / sr
    chart = generate(grid, duration, intensity=intensity_curve(y, sr),
                     preset=args.preset, seed=args.seed, lanes=args.lanes)

    template = load_obj(args.template) if args.template else None
    obj = export_obj(template, chart, audio={"sound": Path(args.audio).name}, meta={
        "creator": args.creator,
        "version": "malody-chart-helper " + __version__,
        "mode": "Key",
        "note_count": len(chart.notes),
    })
    out = Path(args.out)
    save_obj(obj, out)

    feat = features(chart)
    print(json.dumps({"out": str(out), "grid_bpm": [s.bpm for s in grid.segments],
                      "features": feat, "gen_log": chart.gen_log},
                     ensure_ascii=False, indent=2))
    return 0


def cmd_probe(args) -> int:
    print(json.dumps(probe(args.file), ensure_ascii=False, indent=2))
    return 0


def cmd_roundtrip(args) -> int:
    ok, diffs = roundtrip(args.file)
    print("ROUNDTRIP OK" if ok else "ROUNDTRIP DIFF")
    for d in diffs:
        print("  -", d)
    return 0 if ok else 1


def make_click_track(bpm: float, offset_s: float, duration_s: float, sr: int = 44100,
                     jitter: float = 0.0, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(duration_s * sr)
    y = rng.normal(0.0, 0.002, n).astype(np.float32)
    click_len = int(0.02 * sr)
    click = (np.exp(-np.arange(click_len) / (0.004 * sr)) * 0.8).astype(np.float32)
    period = 60.0 / bpm
    t = offset_s
    while t < duration_s - 0.05:
        jittered = t + (rng.normal(0, jitter) if jitter else 0.0)
        i = int(round(jittered * sr))
        if 0 <= i < n:
            seg = min(click_len, n - i)
            y[i:i + seg] += click[:seg]
        t += period
    return y


def cmd_selftest(args) -> int:
    failures = []
    for bpm, offset in ((128.0, 1.234), (87.5, 0.5), (174.0, 2.0)):
        y = make_click_track(bpm, offset, 30.0)
        res = detect(y, 44100)
        if not res.candidates:
            failures.append(f"{bpm}BPM: 无候选")
            continue
        best = res.best
        assert best is not None
        dbpm = abs(best.bpm - bpm)
        period = 60.0 / bpm
        doff = abs((best.offset_seconds - offset + period / 2) % period - period / 2) * 1000.0
        rank = 0
        for idx, cand in enumerate(res.candidates):
            if abs(cand.bpm - bpm) <= 0.2:
                rank = idx + 1
                break
        # 半倍速歧义是设计上允许的：真值只要出现在候选里即算通过，rank 用于观察排序质量
        ok = rank > 0 and doff <= 10.0
        tag = "OK" if ok else ("AMBIG" if rank > 0 else "FAIL")
        print(f"  synth {bpm:6.1f}BPM offset={offset:.3f}s -> {best.bpm:8.3f}BPM "
              f"({dbpm:+.3f}) offset {best.offset_seconds:.3f}s ({doff:+.1f}ms) "
              f"conf={best.confidence:.2f} rank={rank or '-'} {tag}")
        if not ok:
            failures.append(f"{bpm}BPM: dbpm={dbpm:.3f} doff={doff:.1f}ms rank={rank}")

    y = np.zeros(44100 * 5, np.float32)
    res = detect(y, 44100)
    if res.candidates:
        failures.append("静音音频不应产出候选")

    print("SELFTEST " + ("PASS" if not failures else "FAIL: " + "; ".join(failures)))
    return 0 if not failures else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="malody_helper", description="Malody 写谱辅助 CLI")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("detect", help="检测 BPM / Offset")
    d.add_argument("audio")
    d.add_argument("--sr", type=int, default=44100)
    d.add_argument("--hop", type=int, default=512)
    d.add_argument("--json", action="store_true")
    d.set_defaults(func=cmd_detect)

    g = sub.add_parser("gen", help="生成骨架谱面")
    g.add_argument("audio")
    g.add_argument("--out", default="chart.mc")
    g.add_argument("--preset", default="hard", choices=sorted(PRESETS))
    g.add_argument("--seed", type=int, default=1)
    g.add_argument("--lanes", type=int, default=4)
    g.add_argument("--bpm", type=float, default=None)
    g.add_argument("--offset-ms", type=float, default=None)
    g.add_argument("--template", default=None, help="官方导出的 .mc，用于保留其字段骨架")
    g.add_argument("--creator", default="malody-chart-helper")
    g.add_argument("--sr", type=int, default=44100)
    g.add_argument("--hop", type=int, default=512)
    g.set_defaults(func=cmd_gen)

    pr = sub.add_parser("probe", help="打印 .mc/.mcz 结构（格式探针）")
    pr.add_argument("file")
    pr.set_defaults(func=cmd_probe)

    rt = sub.add_parser("roundtrip", help="验证读入-原样写出是否无损")
    rt.add_argument("file")
    rt.set_defaults(func=cmd_roundtrip)

    st = sub.add_parser("selftest", help="合成轨自检（不依赖外部音频）")
    st.set_defaults(func=cmd_selftest)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
