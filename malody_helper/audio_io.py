"""音频导入：统一解成单声道 float32 + 目标采样率。

优先级：soundfile（wav/flac/ogg）-> ffmpeg 子进程（mp3/m4a 等）-> 标准库 wave。
重采样用线性插值：分析只需毫秒级包络，不追求出声质量（见 docs/03-bpm-offset.md）。
"""
from __future__ import annotations

import shutil
import subprocess
import wave
from pathlib import Path
from typing import Tuple

import numpy as np

DEFAULT_SR = 44100


class AudioLoadError(RuntimeError):
    pass


def _load_soundfile(path: Path) -> Tuple[np.ndarray, int]:
    import soundfile as sf  # 可选依赖

    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return data.mean(axis=1), int(sr)


def _load_ffmpeg(path: Path, sr: int) -> Tuple[np.ndarray, int]:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise AudioLoadError("ffmpeg 不可用")
    proc = subprocess.run(
        [exe, "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise AudioLoadError(f"ffmpeg 解码失败: {proc.stderr.decode('utf-8', 'ignore')[:200]}")
    return np.frombuffer(proc.stdout, dtype="<f4").copy(), sr


def _load_wave(path: Path) -> Tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as w:
        sr = w.getframerate()
        n = w.getnframes()
        ch = w.getnchannels()
        width = w.getsampwidth()
        raw = w.readframes(n)
    if width == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 4:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    elif width == 1:
        data = (np.frombuffer(raw, dtype="u1").astype(np.float32) - 128.0) / 128.0
    else:
        raise AudioLoadError(f"不支持的位深: {width}")
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data, int(sr)


def resample_linear(y: np.ndarray, sr_from: int, sr_to: int) -> np.ndarray:
    if sr_from == sr_to or len(y) == 0:
        return y
    n_out = int(round(len(y) * sr_to / sr_from))
    x_old = np.arange(len(y), dtype=np.float64)
    x_new = np.linspace(0.0, len(y) - 1.0, n_out, dtype=np.float64)
    return np.interp(x_new, x_old, y).astype(np.float32)


def load_mono(path: str | Path, sr: int = DEFAULT_SR) -> Tuple[np.ndarray, int]:
    """返回 (单声道 float32, 采样率)。失败抛 AudioLoadError。"""
    p = Path(path)
    if not p.exists():
        raise AudioLoadError(f"文件不存在: {p}")
    if p.stat().st_size == 0:
        raise AudioLoadError("空文件")

    data = None
    src_sr = sr
    errors = []
    for loader in (_load_soundfile, lambda q: _load_wave(q)):
        try:
            data, src_sr = loader(p)  # type: ignore[misc]
            break
        except Exception as exc:  # noqa: BLE001 - 逐个降级
            errors.append(str(exc))
    if data is None:
        try:
            data, src_sr = _load_ffmpeg(p, sr)
            return data, sr
        except Exception as exc:  # noqa: BLE001
            errors.append(str(exc))
            raise AudioLoadError("无法解码: " + " | ".join(errors[-2:])) from exc

    if data.size == 0:
        raise AudioLoadError("解码结果为空")
    if len(data) < sr // 2:
        raise AudioLoadError(f"音频过短({len(data) / src_sr:.2f}s)，至少需要 0.5s")
    return resample_linear(data, src_sr, sr), sr
