import numpy as np
import pytest


def _make_click_track(bpm: float, offset_s: float, duration_s: float,
                      sr: int = 44100, jitter: float = 0.0, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(duration_s * sr)
    y = rng.normal(0.0, 0.002, n).astype(np.float32)
    click_len = int(0.02 * sr)
    click = (np.exp(-np.arange(click_len) / (0.004 * sr)) * 0.8).astype(np.float32)
    period = 60.0 / bpm
    t = offset_s
    while t < duration_s - 0.05:
        at = t + (rng.normal(0, jitter) if jitter else 0.0)
        i = int(round(at * sr))
        if 0 <= i < n:
            seg = min(click_len, n - i)
            y[i:i + seg] += click[:seg]
        t += period
    return y


@pytest.fixture(scope="session")
def click_track():
    return _make_click_track


def circular_error(a: float, b: float, period: float) -> float:
    """offset 以 period 为周期归一化到 [0, period)，比较时要用环形距离。"""
    return abs((a - b + period / 2.0) % period - period / 2.0)
