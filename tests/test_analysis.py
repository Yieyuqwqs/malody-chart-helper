import numpy as np

from malody_helper.analysis import detect, onset_envelope

def circular_error(a, b, period):
    return abs((a - b + period / 2.0) % period - period / 2.0)


def test_silence_returns_no_candidates():
    res = detect(np.zeros(44100 * 5, dtype=np.float32), 44100)
    assert res.candidates == []
    assert res.notes


def test_detect_constant_bpm_with_offset(click_track):
    for bpm, offset in ((128.0, 1.234), (100.0, 0.75)):
        y = click_track(bpm, offset, 30.0)
        res = detect(y, 44100)
        assert res.candidates, f"{bpm}BPM 未产出候选"
        best = res.best
        period = 60.0 / bpm
        assert abs(best.bpm - bpm) < 0.2, best.bpm
        assert circular_error(best.offset_seconds, offset, period) < 0.02


def test_half_double_ambiguity_is_exposed(click_track):
    y = click_track(175.0, 0.4, 30.0)
    res = detect(y, 44100)
    bpms = [c.bpm for c in res.candidates]
    assert any(abs(b - 87.5) < 0.5 or abs(b - 175.0) < 0.5 for b in bpms), bpms


def test_confidence_low_on_noise():
    rng = np.random.default_rng(3)
    y = rng.normal(0, 0.3, 44100 * 20).astype(np.float32)
    res = detect(y, 44100)
    if res.candidates:
        assert res.candidates[0].confidence < 0.9


def test_envelope_shape():
    env = onset_envelope(np.zeros(44100, dtype=np.float32), 44100)
    assert env.ndim == 1
    assert float(env.max()) <= 1.0
