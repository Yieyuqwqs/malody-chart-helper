"""整数 tick 时间基座。

设计约束（见 docs/02-architecture.md）：
  * 谱面时间一律用整数 tick（PPQ=480），不用浮点秒；
  * 音频位置一律用采样点，偏移量允许为负（前导静音 / 音频被裁剪）；
  * BeatGrid 是谱面与音频之间的唯一换算层，UI 与生成器都不得自行换算。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterator, List, Optional, Tuple

PPQ = 480


@dataclass(frozen=True)
class BpmSegment:
    """从 tick 开始生效的 BPM 段。"""

    tick: int
    bpm: float

    def __post_init__(self) -> None:
        if not (0.0 < self.bpm <= 1000.0):
            raise ValueError(f"bpm 越界: {self.bpm}")
        if self.tick < 0:
            raise ValueError(f"段起点不能为负 tick: {self.tick}")


@dataclass
class BeatGrid:
    """采样点 <-> tick 的双向换算。"""

    sr: int
    offset_samples: float          # beat 0 所在的采样点，可为负
    segments: List[BpmSegment]
    ppq: int = PPQ

    def __post_init__(self) -> None:
        if self.sr <= 0:
            raise ValueError("sr 必须为正")
        self.segments = sorted(self.segments, key=lambda s: s.tick)
        if not self.segments or self.segments[0].tick != 0:
            raise ValueError("第一个 BPM 段必须从 tick=0 开始")
        ticks = [s.tick for s in self.segments]
        if len(set(ticks)) != len(ticks):
            raise ValueError("BPM 段起点重复")

    # ---- 构造 ----
    @classmethod
    def constant(cls, bpm: float, offset_samples: float, sr: int, ppq: int = PPQ) -> "BeatGrid":
        return cls(sr=sr, offset_samples=float(offset_samples),
                   segments=[BpmSegment(0, float(bpm))], ppq=ppq)

    # ---- 换算 ----
    def seconds_per_tick(self, tick: int = 0) -> float:
        return 60.0 / self._bpm_at(tick) / self.ppq

    def _bpm_at(self, tick: int) -> float:
        bpm = self.segments[0].bpm
        for seg in self.segments:
            if tick >= seg.tick:
                bpm = seg.bpm
            else:
                break
        return bpm

    def seconds_at(self, tick: float) -> float:
        """tick -> 相对音频起点（offset 之前）的秒数。"""
        seconds = 0.0
        base_tick = 0
        bpm = self.segments[0].bpm
        for i, seg in enumerate(self.segments):
            if tick <= seg.tick and i > 0:
                break
            if i > 0:
                seconds += (seg.tick - base_tick) / self.ppq * 60.0 / bpm
                base_tick = seg.tick
            bpm = seg.bpm
        return seconds + (tick - base_tick) / self.ppq * 60.0 / bpm

    def sample_of(self, tick: float) -> float:
        return self.offset_samples + self.seconds_at(tick) * self.sr

    def tick_at_seconds(self, seconds: float) -> float:
        """秒 -> tick（浮点，调用方自行取整）。"""
        acc = 0.0
        base_tick = 0
        bpm = self.segments[0].bpm
        for i, seg in enumerate(self.segments):
            if i > 0:
                span = (seg.tick - base_tick) / self.ppq * 60.0 / bpm
                if seconds < acc + span:
                    return base_tick + (seconds - acc) / span * (seg.tick - base_tick)
                acc += span
                base_tick = seg.tick
            bpm = seg.bpm
        return base_tick + (seconds - acc) / (60.0 / bpm) * self.ppq

    def tick_of(self, sample: float) -> int:
        return int(round(self.tick_at_seconds((sample - self.offset_samples) / self.sr)))

    def duration_seconds(self) -> float:
        return self.seconds_at(self.tick_at_seconds(1e9))

    # ---- 网格 ----
    def beat_ticks(self, tick_from: int, tick_to: int, subdiv: int = 1) -> List[int]:
        """[tick_from, tick_to) 内的网格点，subdiv=4 表示 1/4 拍。"""
        if subdiv < 1:
            raise ValueError("subdiv 必须 >= 1")
        step = max(1, self.ppq // subdiv)
        start = (tick_from // step) * step
        if start < tick_from:
            start += step
        return list(range(start, tick_to, step))

    def validate(self) -> List[str]:
        problems: List[str] = []
        prev = -1
        for seg in self.segments:
            if seg.tick <= prev:
                problems.append(f"BPM 段未按 tick 严格升序: {seg}")
            prev = seg.tick
        if self.segments[0].tick != 0:
            problems.append("首个 BPM 段不在 tick=0")
        return problems


@dataclass
class Note:
    tick: int
    lane: int
    type: str = "tap"            # tap | hold
    end_tick: Optional[int] = None
    src: str = "gen"             # gen | user
    gid: Optional[str] = None

    def __post_init__(self) -> None:
        if self.lane < 0:
            raise ValueError("lane 不能为负")
        if self.type == "hold":
            if self.end_tick is None or self.end_tick <= self.tick:
                raise ValueError("hold 必须 end_tick > tick")
        elif self.type == "tap":
            self.end_tick = None
        else:
            raise ValueError(f"未知 note 类型: {self.type}")

    @property
    def end(self) -> int:
        return self.end_tick if self.end_tick is not None else self.tick


@dataclass
class Chart:
    grid: BeatGrid
    lanes: int = 4
    notes: List[Note] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    gen_log: List[str] = field(default_factory=list)

    def sort(self) -> None:
        self.notes.sort(key=lambda n: (n.tick, n.lane))

    def conflicts(self) -> List[str]:
        """返回硬性错误列表：越界 / 同 lane 重叠 / 同 lane 重复 tick。"""
        problems: List[str] = []
        occupied: dict = {}
        for n in self.notes:
            if not (0 <= n.lane < self.lanes):
                problems.append(f"lane 越界 tick={n.tick} lane={n.lane}")
                continue
            key = n.lane
            for other_tick, other_end in occupied.get(key, []):
                if n.tick < other_end and n.end > other_tick:
                    problems.append(
                        f"lane {n.lane} 重叠: [{n.tick},{n.end}] vs [{other_tick},{other_end}]"
                    )
            occupied.setdefault(key, []).append((n.tick, n.end))
        return problems
