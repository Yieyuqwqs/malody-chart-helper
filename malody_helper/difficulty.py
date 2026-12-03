"""难度参数与四档预设。

⚠️ 表中数值是**初始假设**，必须用真实 ranked 谱跑 analyzer 标定后才可视为事实。
见 docs/04-generator-difficulty.md 第 2.2 节与验收项 G4/E1。
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import Dict, Tuple


@dataclass(frozen=True)
class DifficultyTarget:
    name: str
    nps_avg: Tuple[float, float]
    nps_peak: float
    max_subdiv: int          # 1=四分, 2=八分, 4=十六分
    hold_ratio: float
    chord_ratio: float
    triple_ratio: float
    jack_ratio: float
    max_stream: int
    rest_interval: float     # 秒
    rest_len: float          # 秒
    hand_alt_min: float

    def as_dict(self) -> dict:
        d = asdict(self)
        d["nps_avg"] = list(self.nps_avg)
        return d

    @property
    def max_notes_per_beat(self) -> int:
        return max(1, self.max_subdiv)


PRESETS: Dict[str, DifficultyTarget] = {
    "easy": DifficultyTarget(
        name="easy", nps_avg=(1.5, 2.0), nps_peak=4.0, max_subdiv=1,
        hold_ratio=0.12, chord_ratio=0.02, triple_ratio=0.0, jack_ratio=0.05,
        max_stream=4, rest_interval=40.0, rest_len=4.0, hand_alt_min=0.90,
    ),
    "normal": DifficultyTarget(
        name="normal", nps_avg=(2.5, 3.5), nps_peak=7.0, max_subdiv=2,
        hold_ratio=0.15, chord_ratio=0.06, triple_ratio=0.0, jack_ratio=0.12,
        max_stream=8, rest_interval=60.0, rest_len=3.0, hand_alt_min=0.85,
    ),
    "hard": DifficultyTarget(
        name="hard", nps_avg=(4.0, 5.5), nps_peak=11.0, max_subdiv=4,
        hold_ratio=0.12, chord_ratio=0.12, triple_ratio=0.02, jack_ratio=0.20,
        max_stream=16, rest_interval=90.0, rest_len=2.0, hand_alt_min=0.80,
    ),
    "insane": DifficultyTarget(
        name="insane", nps_avg=(6.5, 9.0), nps_peak=16.0, max_subdiv=4,
        hold_ratio=0.08, chord_ratio=0.20, triple_ratio=0.05, jack_ratio=0.25,
        max_stream=24, rest_interval=120.0, rest_len=2.0, hand_alt_min=0.75,
    ),
}


def get_preset(name: str) -> DifficultyTarget:
    key = name.strip().lower()
    if key not in PRESETS:
        raise KeyError(f"未知难度预设: {name}，可选 {sorted(PRESETS)}")
    return PRESETS[key]


def override(target: DifficultyTarget, **kwargs) -> DifficultyTarget:
    """全局微调：只允许改标量字段，nps_avg 用元组覆盖。"""
    data = {f: getattr(target, f) for f in target.__dataclass_fields__}
    for k, v in kwargs.items():
        if k not in data:
            raise KeyError(f"未知参数: {k}")
        if k == "nps_avg" and not isinstance(v, tuple):
            v = tuple(v)
        data[k] = v
    return DifficultyTarget(**data)
