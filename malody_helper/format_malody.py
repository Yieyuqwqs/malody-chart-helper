"""Malody .mc / .mcz 读写适配器（⚠️ 字段语义未经官方验证）。

官方没有公开的谱面格式规范，本模块的字段名与 beat 编码来自社区逆向实践。
在 docs/06-qa-checklist.md 的 **H1（官方样例 round-trip 字段 diff = 0）** 通过前，
不得把这些字段当作事实。所有猜测都集中在下面三个常量里，探针定论后只改这里。

用法建议：
  1) 先用 `probe` 打印官方样例结构；
  2) 用 `roundtrip` 验证"读入 -> 原样写出"是否无损；
  3) 再用 `export_obj` 把生成的谱面塞进官方模板的骨架里。
"""
from __future__ import annotations

import copy
import json
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .ir import BeatGrid, BpmSegment, Chart, Note

UNVERIFIED = True

# ---- 待验证的字段映射（探针定论后替换） ----
FIELD_TIME = "time"          # BPM 段数组
FIELD_NOTE = "note"          # 音符数组
FIELD_META = "meta"
GUIDE_KEYS = ("beat", "column")   # 音符对象内：位置 / 轨道
HOLD_KEYS = ("endbeat",)          # 长条结尾（若启用）
BEAT_BASE = 0                      # beat 数组 [小节, 拍, 分子, 分母] 是否为 0 基
MEASURE_BEATS = 4


class FormatError(RuntimeError):
    pass


# ---------------------------------------------------------------- tick <-> beat

def tick_to_beat(tick: int, ppq: int = 480, measure_beats: int = MEASURE_BEATS) -> List[int]:
    per_measure = ppq * measure_beats
    measure, rest = divmod(int(tick), per_measure)
    beat, frac = divmod(rest, ppq)
    return [measure + BEAT_BASE, beat + BEAT_BASE, frac, ppq]


def beat_to_tick(beat: Any, ppq: int = 480, measure_beats: int = MEASURE_BEATS) -> int:
    if isinstance(beat, (int, float)):
        return int(round(float(beat) * ppq))
    if not isinstance(beat, (list, tuple)) or len(beat) < 2:
        raise FormatError(f"无法解析 beat 字段: {beat!r}")
    measure = int(beat[0]) - BEAT_BASE
    b = int(beat[1]) - BEAT_BASE
    frac = int(beat[2]) if len(beat) > 2 else 0
    den = int(beat[3]) if len(beat) > 3 else ppq
    if den <= 0:
        raise FormatError(f"beat 分母非法: {beat!r}")
    return (measure * measure_beats + b) * ppq + int(round(frac * ppq / den))


# ---------------------------------------------------------------- 读写

def _read_mc_member(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(".mc")]
        if not names:
            raise FormatError(f"压缩包内未找到 .mc: {path.name}")
        names.sort(key=len)
        return zf.read(names[0]).decode("utf-8")


def load_obj(path: str | Path) -> dict:
    p = Path(path)
    if p.suffix.lower() == ".mcz":
        return json.loads(_read_mc_member(p))
    return json.loads(p.read_text(encoding="utf-8"))


def save_obj(obj: dict, path: str | Path) -> Path:
    p = Path(path)
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def probe(path: str | Path) -> dict:
    obj = load_obj(path)
    notes = obj.get(FIELD_NOTE) or []
    times = obj.get(FIELD_TIME) or []
    report = {
        "top_level_keys": sorted(obj.keys()),
        "meta_keys": sorted((obj.get(FIELD_META) or {}).keys()),
        "time_count": len(times),
        "note_count": len(notes),
        "time_sample": times[:3],
        "note_sample": notes[:5],
        "note_key_sets": sorted({tuple(sorted(n.keys())) for n in notes[:200]}) if notes else [],
        "unverified_field_mapping": {
            "time": FIELD_TIME, "note": FIELD_NOTE, "guide_keys": GUIDE_KEYS,
        },
    }
    return report


# ---------------------------------------------------------------- 导出

def _note_to_obj(note: Note, ppq: int) -> dict:
    obj: Dict[str, Any] = {GUIDE_KEYS[0]: tick_to_beat(note.tick, ppq), GUIDE_KEYS[1]: note.lane}
    if note.type == "hold" and note.end_tick is not None:
        obj[HOLD_KEYS[0]] = tick_to_beat(note.end_tick, ppq)
    return obj


def export_obj(template: Optional[dict], chart: Optional[Chart],
               meta: Optional[dict] = None) -> dict:
    """把 Chart 写进 .mc 结构。

    chart=None 时返回模板的深拷贝（用于 round-trip 校验：必须与原件逐字段相等）。
    """
    if chart is None:
        if template is None:
            raise FormatError("template 与 chart 不能同时为空")
        return copy.deepcopy(template)

    out = copy.deepcopy(template) if template else {}
    ppq = chart.grid.ppq

    if meta:
        merged = dict(out.get(FIELD_META) or {})
        merged.update(meta)
        out[FIELD_META] = merged

    out[FIELD_TIME] = [
        {GUIDE_KEYS[0]: tick_to_beat(seg.tick, ppq), "bpm": round(seg.bpm, 6)}
        for seg in chart.grid.segments
    ]
    out[FIELD_NOTE] = [_note_to_obj(n, ppq) for n in chart.notes]
    return out


def roundtrip(path: str | Path) -> Tuple[bool, List[str]]:
    """读入官方样例并原样导出，逐字段比较。返回 (是否一致, 差异列表)。"""
    obj = load_obj(path)
    again = export_obj(obj, None)
    if obj == again:
        return True, []
    diffs: List[str] = []
    for key in sorted(set(obj) | set(again)):
        if obj.get(key) != again.get(key):
            diffs.append(f"字段 {key} 不一致")
    return False, diffs


def chart_from_obj(obj: dict) -> Tuple[Chart, List[str]]:
    """尽力把 .mc 解析成 IR（用于"导入官方谱 -> 编辑"）。失败项写进 warnings。"""
    warnings: List[str] = []
    times = obj.get(FIELD_TIME) or [{"beat": [0, 0, 0, 480], "bpm": 120.0}]
    segments: List[BpmSegment] = []
    for item in times:
        try:
            segments.append(BpmSegment(tick=beat_to_tick(item.get(GUIDE_KEYS[0])),
                                       bpm=float(item.get("bpm", 120.0))))
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"BPM 段解析失败: {item} ({exc})")
    if not segments:
        segments = [BpmSegment(0, 120.0)]
        warnings.append("BPM 段缺失，已回退到 120 BPM")
    if segments[0].tick != 0:
        warnings.append("首个 BPM 段不在 tick=0，可能与前导偏移有关，需人工确认")

    grid = BeatGrid(sr=44100, offset_samples=0.0, segments=segments)
    chart = Chart(grid=grid, lanes=4)
    for item in obj.get(FIELD_NOTE) or []:
        try:
            tick = beat_to_tick(item.get(GUIDE_KEYS[0]))
            lane = int(item.get(GUIDE_KEYS[1], 0))
            end = item.get(HOLD_KEYS[0])
            if end is not None:
                chart.notes.append(Note(tick=tick, lane=lane, type="hold",
                                        end_tick=beat_to_tick(end), src="user"))
            else:
                chart.notes.append(Note(tick=tick, lane=lane, src="user"))
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"音符解析失败: {item} ({exc})")
    chart.sort()
    chart.meta = dict(obj.get(FIELD_META) or {})
    return chart, warnings
