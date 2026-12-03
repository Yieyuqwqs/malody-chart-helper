"""BPM / Offset 自动检测。

流水线（docs/03-bpm-offset.md）：
    onset 包络 -> 周期扫描(折叠求和) -> 周期精修 -> 相位回归 -> offset -> 置信度

关键点：BPM 与相位是同一个搜索问题的两个维度。给定周期 p，把包络按
(i mod p) 折叠成直方图，直方图峰位即相位、峰高即"网格命中度"。因此不需要
先猜 offset 再调 BPM，也不依赖 librosa 的 tempo()（它半倍速误判率高）。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np

from .ir import BeatGrid, BpmSegment

HOP = 512
N_FFT = 2048
EPS = 1e-9


@dataclass
class Hypothesis:
    bpm: float
    offset_seconds: float
    offset_samples: float
    score: float              # 网格平均能量 / 全局平均能量，>=1 才有意义
    hit_ratio: float          # 命中阈值的网格点比例
    confidence: float         # 0..1，供 UI 决定"要不要让用户手动确认"
    period_frames: float = 0.0
    ambiguous_with: Optional[float] = None   # 与哪个候选构成倍速歧义

    def as_dict(self) -> dict:
        return {
            "bpm": round(self.bpm, 4),
            "offset_seconds": round(self.offset_seconds, 6),
            "offset_ms": round(self.offset_seconds * 1000.0, 3),
            "offset_samples": int(round(self.offset_samples)),
            "score": round(self.score, 4),
            "hit_ratio": round(self.hit_ratio, 4),
            "confidence": round(self.confidence, 4),
            "ambiguous_with": self.ambiguous_with,
        }


@dataclass
class DetectionResult:
    sr: int
    hop: int
    duration: float
    candidates: List[Hypothesis] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    @property
    def best(self) -> Optional[Hypothesis]:
        return self.candidates[0] if self.candidates else None

    def as_dict(self) -> dict:
        return {
            "sr": self.sr,
            "hop": self.hop,
            "duration": round(self.duration, 3),
            "candidates": [c.as_dict() for c in self.candidates],
            "notes": self.notes,
        }

    def to_grid(self, index: int = 0, ppq: int = 480) -> BeatGrid:
        h = self.candidates[index]
        return BeatGrid(sr=self.sr, offset_samples=h.offset_samples,
                        segments=[BpmSegment(0, h.bpm)], ppq=ppq)


# ---------------------------------------------------------------- onset

def onset_envelope(y: np.ndarray, sr: int, hop: int = HOP, n_fft: int = N_FFT) -> np.ndarray:
    """谱通量包络（分块计算，避免长曲一次性展开几十万帧）。"""
    y = np.asarray(y, dtype=np.float32)
    if y.ndim > 1:
        y = y.mean(axis=1)
    win = np.hanning(n_fft).astype(np.float32)
    pad = n_fft // 2
    yp = np.concatenate([np.zeros(pad, np.float32), y, np.zeros(pad, np.float32)])
    if len(yp) < n_fft:
        yp = np.concatenate([yp, np.zeros(n_fft - len(yp), np.float32)])

    n_frames = 1 + (len(yp) - n_fft) // hop
    env = np.zeros(n_frames, dtype=np.float32)
    prev = None
    block = 512
    for start in range(0, n_frames, block):
        stop = min(start + block, n_frames)
        idx = start * hop + np.arange(stop - start)[:, None] * hop + np.arange(n_fft)[None, :]
        frames = yp[idx] * win
        mag = np.abs(np.fft.rfft(frames, axis=1)).astype(np.float32)
        diff = np.empty_like(mag)
        if prev is None:
            diff[0] = 0.0
            diff[1:] = np.maximum(mag[1:] - mag[:-1], 0.0)
        else:
            diff[0] = np.maximum(mag[0] - prev, 0.0)
            diff[1:] = np.maximum(mag[1:] - mag[:-1], 0.0)
        env[start:stop] = diff.sum(axis=1)
        prev = mag[-1]

    if env.size == 0:
        return env
    env = env - env.min()
    peak = float(env.max())
    if peak <= EPS:
        return np.zeros_like(env)
    return (env / peak).astype(np.float32)


# ---------------------------------------------------------------- 折叠求和

def phase_histogram(env: np.ndarray, period_frames: float, oversample: int = 4):
    """把包络按 (i mod period) 折叠，返回各相位 bin 的均值与峰位。"""
    nbin = max(8, int(round(period_frames * oversample)))
    idx = ((np.arange(env.size, dtype=np.float64) % period_frames) / period_frames * nbin)
    idx = np.clip(idx.astype(np.int64), 0, nbin - 1)
    sums = np.bincount(idx, weights=env.astype(np.float64), minlength=nbin)
    counts = np.bincount(idx, minlength=nbin).astype(np.float64)
    counts[counts == 0] = 1.0
    means = sums / counts
    best = int(np.argmax(means))
    phase = (best + 0.5) / nbin * period_frames
    score = float(means[best] / (env.mean() + EPS))
    return phase, score, means


def grid_values(env: np.ndarray, period_frames: float, phase_frames: float) -> np.ndarray:
    if period_frames <= 0:
        return np.zeros(0, dtype=np.float64)
    n = int(np.ceil((env.size - phase_frames) / period_frames))
    if n <= 0:
        return np.zeros(0, dtype=np.float64)
    pos = phase_frames + np.arange(n, dtype=np.float64) * period_frames
    return np.interp(pos, np.arange(env.size, dtype=np.float64), env)


def hit_ratio(env: np.ndarray, period_frames: float, phase_frames: float, rel_threshold: float = 0.35) -> float:
    vals = grid_values(env, period_frames, phase_frames)
    if vals.size == 0:
        return 0.0
    return float((vals > rel_threshold * float(env.max())).mean())


def refine_period(env: np.ndarray, period0: float, span: float = 0.06, steps: int = 400):
    """在 period0 ±span 内做贪心扫描 + 抛物线插值。"""
    lo = max(8.0, period0 * (1.0 - span))
    hi = period0 * (1.0 + span)
    periods = np.linspace(lo, hi, steps)
    best_p, best_s, best_phase = period0, -1.0, 0.0
    for p in periods:
        phase, score, _ = phase_histogram(env, float(p))
        if score > best_s:
            best_p, best_s, best_phase = float(p), score, phase
    i = int(np.argmin(np.abs(periods - best_p)))
    if 0 < i < len(periods) - 1:
        y0, y1, y2 = (float(phase_histogram(env, float(p))[1]) for p in periods[i - 1:i + 2])
        denom = (y0 - 2 * y1 + y2)
        if abs(denom) > EPS:
            delta = 0.5 * (y0 - y2) / denom
            if -1.0 < delta < 1.0:
                best_p = float(periods[i] + delta * (periods[1] - periods[0]))
                best_phase, best_s, _ = phase_histogram(env, best_p)
    return best_p, best_s, best_phase


# ---------------------------------------------------------------- 相位回归精修

def grid_score(env: np.ndarray, period_frames: float, phase_frames: float) -> float:
    """给定 (周期, 相位) 的网格命中度：网格点平均能量 / 全局平均能量。"""
    vals = grid_values(env, period_frames, phase_frames)
    if vals.size == 0:
        return 0.0
    return float(vals.mean() / (env.mean() + EPS))


def snap_to_peaks(env: np.ndarray, period_frames: float, phase_frames: float,
                  search: float = 1.5) -> Tuple[float, float]:
    """把网格点吸附到各自局部包络峰，再用加权线性回归求周期与相位。

    折叠求和受直方图 bin 宽度限制；这一步用实际峰位回归，精度再提高一个量级。
    """
    if period_frames <= 0 or env.size < 16:
        return period_frames, phase_frames
    n = int((env.size - phase_frames) / period_frames)
    if n < 8:
        return period_frames, phase_frames
    pos = phase_frames + np.arange(n, dtype=np.float64) * period_frames
    pos = pos[(pos > 0) & (pos < env.size - 2)]
    if pos.size < 8:
        return period_frames, phase_frames

    radius = int(np.ceil(search))
    base = np.round(pos).astype(np.int64)
    offsets = np.arange(-radius, radius + 1)
    cand = np.clip(base[:, None] + offsets[None, :], 0, env.size - 1)
    vals = env[cand].astype(np.float64)
    best = np.argmax(vals, axis=1)
    peaks = cand[np.arange(pos.size), best].astype(np.float64)
    weights = vals[np.arange(pos.size), best] + 1e-6

    k = np.arange(pos.size, dtype=np.float64)
    sw = np.sqrt(weights)
    A = np.stack([sw, sw * k], axis=1)
    target = peaks * sw
    try:
        coeff, *_ = np.linalg.lstsq(A, target, rcond=None)
    except Exception:  # noqa: BLE001
        return period_frames, phase_frames
    phase_new, period_new = float(coeff[0]), float(coeff[1])
    if not np.isfinite(period_new) or period_new <= 0:
        return period_frames, phase_frames
    if abs(period_new - period_frames) > period_frames * 0.05:
        return period_frames, phase_frames
    return period_new, phase_new % period_new


# ---------------------------------------------------------------- 置信度

def _prior(bpm: float) -> float:
    if 80.0 <= bpm <= 200.0:
        return 1.0
    if 60.0 <= bpm < 80.0 or 200.0 < bpm <= 240.0:
        return 0.85
    if 40.0 <= bpm < 60.0:
        return 0.7
    return 0.6


def _confidence(score: float, bpm: float, ambiguous: bool) -> float:
    """单调映射：分数越高越可信。用 s/(s+6) 而不是线性截断，避免高分候选并列。"""
    base = float(score) / (float(score) + 6.0)
    conf = base * _prior(bpm)
    if ambiguous:
        conf *= 0.85
    return float(np.clip(conf, 0.0, 1.0))


# ---------------------------------------------------------------- 主入口

# 谱通量峰值相对真实击打点的系统性延迟（秒），由合成轨标定。
ENVELOPE_LAG_S = 0.004  # 谱通量峰相对真实击打点的残差（合成轨标定）；STFT 的 pad 在下方 frame0_s 处理


def _to_hypothesis(env: np.ndarray, hop: int, sr: int, period_frames: float,
                   score: float, phase_frames: float, frame0_s: float = 0.0) -> Hypothesis:
    period_s = period_frames * hop / sr
    bpm = 60.0 / period_s
    t_first = phase_frames * hop / sr + frame0_s - ENVELOPE_LAG_S
    offset = t_first - np.floor(t_first / period_s) * period_s
    return Hypothesis(
        bpm=float(bpm),
        offset_seconds=float(offset),
        offset_samples=float(offset * sr),
        score=float(score),
        hit_ratio=hit_ratio(env, period_frames, phase_frames),
        confidence=0.0,
    )


def hill_climb_period(env: np.ndarray, period0: float,
                      step: float = 0.3, min_step: float = 0.0008):
    """在 period0 附近爬山，找 (周期, 相位, 得分)。

    折叠求和的峰非常窄（30s 合成轨上宽度仅 ±0.05 帧），粗扫必然漏掉，
    所以必须在粗扫给出的每个区域里做连续优化。
    """
    phase, best_s, _ = phase_histogram(env, float(period0))
    best_p = float(period0)
    cur = step
    while cur > min_step:
        improved = False
        for cand in (best_p - cur, best_p + cur):
            if cand < 8.0:
                continue
            ph, sc, _ = phase_histogram(env, float(cand))
            if sc > best_s + 1e-12:
                best_p, best_s, phase = float(cand), sc, ph
                improved = True
        if not improved:
            cur *= 0.5
    return best_p, best_s, phase


def detect(y: np.ndarray, sr: int, hop: int = HOP, n_fft: int = N_FFT,
           bpm_min: float = 40.0, bpm_max: float = 240.0,
           top_k: int = 3) -> DetectionResult:
    """对一个音频信号做 BPM / Offset 检测。"""
    env = onset_envelope(y, sr, hop=hop, n_fft=n_fft)
    # 窗口覆盖音频 [i*hop-pad, i*hop-pad+n_fft)，击打点落在窗中心时 magnitudes 最大，
    # 即 flux 峰出现在 i*hop 处 -> frame0_s = 0（不是 -pad/sr）。
    frame0_s = 0.0
    duration = len(y) / float(sr)
    result = DetectionResult(sr=sr, hop=hop, duration=duration)
    if env.size < 16 or float(env.max()) <= EPS:
        result.notes.append("包络能量为零（静音或极短音频），无法自动检测")
        return result

    frame_s = hop / sr
    p_lo = max(8, int(np.floor(60.0 / bpm_max / frame_s)))
    p_hi = int(np.ceil(60.0 / bpm_min / frame_s))

    # 1) 粗扫：只用来定位候选区域，精度靠后面的连续优化
    periods = np.arange(p_lo, p_hi + 1, 0.5)
    scores = np.array([phase_histogram(env, float(p))[1] for p in periods])
    peaks = [i for i in range(1, len(periods) - 1)
             if scores[i] >= scores[i - 1] and scores[i] >= scores[i + 1]]
    if not peaks:
        peaks = [int(np.argmax(scores))]
    peaks.sort(key=lambda i: scores[i], reverse=True)

    hyps: List[Hypothesis] = []
    for i in peaks:
        p, _, phase = hill_climb_period(env, float(periods[i]))
        rp, rphase = snap_to_peaks(env, p, phase)
        if grid_score(env, rp, rphase) > grid_score(env, p, phase):
            p, phase = rp, rphase
        s = grid_score(env, p, phase)
        if any(abs(p - h.period_frames) < 0.05 for h in hyps):
            continue
        bpm = 60.0 / (p * frame_s)
        if not (bpm_min * 0.95 <= bpm <= bpm_max * 1.05):
            continue
        h = _to_hypothesis(env, hop, sr, p, s, phase, frame0_s)
        h.period_frames = p
        hyps.append(h)

    if not hyps:
        result.notes.append("未能找到稳定的节拍周期")
        return result

    # 2) 倍速/半速歧义标记
    for a in hyps:
        for b in hyps:
            if a is b:
                continue
            ratio = a.bpm / b.bpm
            if any(abs(ratio - r) < 0.03 for r in (0.5, 2.0, 1.5, 2.0 / 3.0)):
                if a.ambiguous_with is None:
                    a.ambiguous_with = round(b.bpm, 3)

    for h in hyps:
        h.confidence = _confidence(h.score, h.bpm, h.ambiguous_with is not None)

    hyps.sort(key=lambda h: (h.confidence, h.score), reverse=True)
    result.candidates = hyps[:top_k]

    if result.candidates and result.candidates[0].ambiguous_with is not None:
        result.notes.append(
            "存在倍速/半速歧义：请试听节拍器后用 ×2 / ÷2 切换，不要直接采纳"
        )
    if result.candidates and result.candidates[0].confidence < 0.5:
        result.notes.append("置信度低：建议手动校准或使用打拍校准")
    return result


def analyze_audio(path, sr: int = 44100, **kwargs) -> DetectionResult:
    from .audio_io import load_mono

    y, sr = load_mono(path, sr=sr)
    return detect(y, sr, **kwargs)


# ---------------------------------------------------------------- 手动校准辅助

def local_score(env: np.ndarray, hop: int, sr: int, bpm: float,
                offset_seconds: float, window: Optional[Tuple[float, float]] = None) -> float:
    """给定 BPM/Offset，返回该设置下网格对 onset 的命中率（供 UI 显示"对齐度"）。"""
    if window is not None:
        a = max(0, int(window[0] * sr / hop))
        b = min(env.size, int(window[1] * sr / hop))
        env = env[a:b]
    period = 60.0 / bpm / (hop / sr)
    phase = (offset_seconds * sr / hop) % period
    return hit_ratio(env, period, phase)
