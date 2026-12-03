"""Malody .mc / .mcz 读写适配器。

字段语义已于 2025-12 用一份官方导出的 .mcz 实测确认（4K Key）：
  * 顶层：meta / time / effect / note / extra
  * beat 编码：[拍, 分子, 分母]，位置 = 拍 + 分子/分母（**不是小节**）
  * 音符：{beat, column}，长条加 endbeat；column 0..N-1
  * **音频是 note 数组的第一条**：{beat:[0,0,1], sound, vol, offset, type:1}
    offset 单位毫秒 —— 这就是谱面的整体 Offset
  * meta.mode=0 表示 Key；meta.mode_ext={"column":4,"bar_begin":0}
  * extra 保存编辑器状态，导出时应原样保留

仍未验证（需实机加载确认）：
  * column 0 是最左还是最右
  * offset 的正负方向（本模块按"网格 0 点距音频起点的毫秒数"处理）
"""
from __future__ import annotations

import copy
import json
import zipfile
from datetime import datetime, timezone
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .ir import BeatGrid, BpmSegment, Chart, Note

FIELD_TIME = "time"
FIELD_NOTE = "note"
FIELD_META = "meta"
FIELD_EFFECT = "effect"
FIELD_EXTRA = "extra"

KEY_BEAT = "beat"
KEY_COLUMN = "column"
KEY_ENDBEAT = "endbeat"
KEY_SOUND = "sound"
KEY_VOL = "vol"
KEY_OFFSET = "offset"
KEY_TYPE = "type"

MODE_KEY = 0
AUDIO_NOTE_TYPE = 1

# Malody 实测最细分母为 288（1/288 拍）。超过它就无法无损表达，导出会就近取整。
MAX_DENOMINATOR = 288


class FormatError(RuntimeError):
    pass


# ---------------------------------------------------------------- beat 编码

def tick_to_beat(tick: int, ppq: int = 480) -> List[int]:
    """tick -> [拍, 分子, 分母]，位置 = 拍 + 分子/分母。"""
    beat, rem = divmod(int(tick), ppq)
    frac = Fraction(rem, ppq).limit_denominator(MAX_DENOMINATOR)
    return [int(beat), int(frac.numerator), int(frac.denominator)]


def beat_to_tick(beat: Any, ppq: int = 480) -> int:
    if isinstance(beat, (int, float)):
        return int(round(float(beat) * ppq))
    if not isinstance(beat, (list, tuple)) or len(beat) < 1:
        raise FormatError(f"无法解析 beat: {beat!r}")
    whole = int(beat[0])
    num = int(beat[1]) if len(beat) > 1 else 0
    den = int(beat[2]) if len(beat) > 2 else 1
    if len(beat) > 3:                     # 兼容 [小节, 拍, 分子, 分母] 的四元素写法
        den = int(beat[3])
    if den == 0:
        raise FormatError(f"beat 分母为 0: {beat!r}")
    return int(round((whole + num / den) * ppq))


def is_audio_note(note: dict) -> bool:
    return note.get(KEY_TYPE) == AUDIO_NOTE_TYPE or KEY_SOUND in note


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
    p.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return p


def probe(path: str | Path) -> dict:
    obj = load_obj(path)
    notes = obj.get(FIELD_NOTE) or []
    playable = [n for n in notes if not is_audio_note(n)]
    audio = next((n for n in notes if is_audio_note(n)), None)
    keys: Dict[str, int] = {}
    for n in notes:
        for k in n:
            keys[k] = keys.get(k, 0) + 1
    return {
        "top_level_keys": sorted(obj.keys()),
        "meta_keys": sorted((obj.get(FIELD_META) or {}).keys()),
        "mode": (obj.get(FIELD_META) or {}).get("mode"),
        "mode_ext": (obj.get(FIELD_META) or {}).get("mode_ext"),
        "time_segments": obj.get(FIELD_TIME),
        "audio_note": audio,
        "note_count": len(playable),
        "hold_count": sum(1 for n in playable if KEY_ENDBEAT in n),
        "note_keys": keys,
        "columns": sorted({n.get(KEY_COLUMN) for n in playable if isinstance(n.get(KEY_COLUMN), int)}),
        "denominators": sorted({n[KEY_BEAT][2] for n in playable
                                if isinstance(n.get(KEY_BEAT), list) and len(n[KEY_BEAT]) == 3}),
        "extra": obj.get(FIELD_EXTRA),
    }


# ---------------------------------------------------------------- 导出

def _note_to_obj(note: Note, ppq: int) -> dict:
    obj: Dict[str, Any] = {KEY_BEAT: tick_to_beat(note.tick, ppq), KEY_COLUMN: note.lane}
    if note.type == "hold" and note.end_tick is not None:
        obj[KEY_ENDBEAT] = tick_to_beat(note.end_tick, ppq)
    return obj


def _audio_note(template_audio: Optional[dict], audio: Optional[dict],
                offset_ms: float) -> dict:
    base = copy.deepcopy(template_audio) if template_audio else {}
    if audio:
        base.setdefault(KEY_SOUND, audio.get("sound", "audio.mp3"))
        if "vol" in audio:
            base[KEY_VOL] = audio["vol"]
    base.setdefault(KEY_SOUND, "audio.mp3")
    base.setdefault(KEY_VOL, 100)
    base[KEY_BEAT] = [0, 0, 1]
    base[KEY_OFFSET] = int(round(offset_ms))
    base[KEY_TYPE] = AUDIO_NOTE_TYPE
    return base


def export_obj(template: Optional[dict], chart: Optional[Chart],
               meta: Optional[dict] = None,
               audio: Optional[dict] = None) -> dict:
    """把 Chart 写成 .mc 结构。

    chart=None 时返回模板深拷贝（round-trip 校验：必须与原件完全相等）。
    """
    if chart is None:
        if template is None:
            raise FormatError("template 与 chart 不能同时为空")
        return copy.deepcopy(template)

    out = copy.deepcopy(template) if template else {}
    ppq = chart.grid.ppq

    merged_meta: Dict[str, Any] = dict(out.get(FIELD_META) or {})
    merged_meta.setdefault("$ver", 0)
    merged_meta.setdefault("mode", MODE_KEY)
    merged_meta.setdefault("id", 0)
    merged_meta.setdefault("preview", 0)
    ext = merged_meta.get("mode_ext") or {}
    merged_meta["mode_ext"] = {"column": chart.lanes,
                               "bar_begin": ext.get("bar_begin", 0)}
    merged_meta["time"] = int(datetime.now(timezone.utc).timestamp())
    if meta:
        for key, val in meta.items():
            merged_meta[key] = val
    out[FIELD_META] = merged_meta

    out[FIELD_TIME] = [{KEY_BEAT: tick_to_beat(seg.tick, ppq),
                        "bpm": round(seg.bpm, 6)} for seg in chart.grid.segments]
    out.setdefault(FIELD_EFFECT, [])

    template_audio = None
    if template:
        template_audio = next((n for n in template.get(FIELD_NOTE) or []
                               if is_audio_note(n)), None)
    offset_ms = chart.grid.offset_samples / chart.grid.sr * 1000.0
    out[FIELD_NOTE] = [_audio_note(template_audio, audio, offset_ms)]
    out[FIELD_NOTE] += [_note_to_obj(n, ppq) for n in chart.notes]
    out.setdefault(FIELD_EXTRA, {})
    return out


def roundtrip(path: str | Path) -> Tuple[bool, List[str]]:
    """读入官方样例并原样导出，逐字段比较。"""
    obj = load_obj(path)
    again = export_obj(obj, None)
    if obj == again:
        return True, []
    diffs: List[str] = []
    for key in sorted(set(obj) | set(again)):
        if obj.get(key) != again.get(key):
            diffs.append(f"字段 {key} 不一致")
    return False, diffs


def chart_from_obj(obj: dict, sr: int = 44100) -> Tuple[Chart, List[str]]:
    """把 .mc 解析成 IR。失败项写入 warnings。"""
    warnings: List[str] = []
    meta = obj.get(FIELD_META) or {}
    lanes = int((meta.get("mode_ext") or {}).get("column", 4))
    times = obj.get(FIELD_TIME) or []

    segments: List[BpmSegment] = []
    for item in times:
        try:
            segments.append(BpmSegment(tick=max(0, beat_to_tick(item.get(KEY_BEAT))),
                                       bpm=float(item.get("bpm", 120.0))))
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"BPM 段解析失败: {item} ({exc})")
    if not segments:
        segments = [BpmSegment(0, 120.0)]
        warnings.append("BPM 段缺失，已回退 120 BPM")
    if segments[0].tick != 0:
        segments.insert(0, BpmSegment(0, segments[0].bpm))
        warnings.append("首个 BPM 段不在拍 0，已复制一段到 0")

    offset_ms = 0.0
    audio_note = None
    for n in obj.get(FIELD_NOTE) or []:
        if is_audio_note(n):
            audio_note = n
            try:
                offset_ms = float(n.get(KEY_OFFSET, 0))
            except (TypeError, ValueError):
                warnings.append(f"offset 解析失败: {n.get(KEY_OFFSET)}")
            break

    grid = BeatGrid(sr=sr, offset_samples=offset_ms / 1000.0 * sr, segments=segments)
    chart = Chart(grid=grid, lanes=lanes)
    for item in obj.get(FIELD_NOTE) or []:
        if is_audio_note(item):
            continue
        try:
            tick = beat_to_tick(item.get(KEY_BEAT))
            lane = int(item.get(KEY_COLUMN, 0))
            end = item.get(KEY_ENDBEAT)
            if end is not None:
                chart.notes.append(Note(tick=tick, lane=lane, type="hold",
                                        end_tick=beat_to_tick(end), src="user"))
            else:
                chart.notes.append(Note(tick=tick, lane=lane, src="user"))
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"音符解析失败: {item} ({exc})")
    chart.sort()
    chart.meta = dict(meta)
    chart.meta["audio"] = audio_note
    if audio_note is None:
        warnings.append("未找到音频条目（type:1）——该谱面可能无声")
    return chart, warnings


# ---------------------------------------------------------------- 精度检查

def is_exact(tick: int, ppq: int = 480, max_den: int = MAX_DENOMINATOR) -> bool:
    """该 tick 能否在 Malody 的 1/288 网格上无损表达。"""
    rem = int(tick) % ppq
    frac = Fraction(rem, ppq)
    return frac.denominator <= max_den


def lossy_ticks(chart: Chart, max_den: int = MAX_DENOMINATOR) -> List[int]:
    """返回无法无损表达的 tick 列表（导出前应提示用户）。"""
    ppq = chart.grid.ppq
    bad = set()
    for note in chart.notes:
        if not is_exact(note.tick, ppq, max_den):
            bad.add(note.tick)
        if note.type == "hold" and note.end_tick is not None:
            if not is_exact(note.end_tick, ppq, max_den):
                bad.add(note.end_tick)
    return sorted(bad)
