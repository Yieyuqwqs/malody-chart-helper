from malody_helper.analyzer import features
from malody_helper.difficulty import get_preset
from malody_helper.generator import generate
from malody_helper.ir import BeatGrid


def _grid():
    return BeatGrid.constant(150.0, 0.0, 44100)


def test_generate_has_no_hard_conflicts():
    chart = generate(_grid(), 60.0, intensity=None, preset="hard", seed=7)
    assert chart.notes
    assert chart.conflicts() == []
    ticks = [n.tick for n in chart.notes]
    assert ticks == sorted(ticks)


def test_generate_is_deterministic():
    a = generate(_grid(), 40.0, None, "hard", seed=7)
    b = generate(_grid(), 40.0, None, "hard", seed=7)
    assert [(n.tick, n.lane) for n in a.notes] == [(n.tick, n.lane) for n in b.notes]


def test_different_seeds_differ():
    a = generate(_grid(), 40.0, None, "hard", seed=1)
    b = generate(_grid(), 40.0, None, "hard", seed=2)
    assert [(n.tick, n.lane) for n in a.notes] != [(n.tick, n.lane) for n in b.notes]


def test_difficulty_is_monotonic():
    easy = features(generate(_grid(), 60.0, None, "easy", seed=3))
    insane = features(generate(_grid(), 60.0, None, "insane", seed=3))
    assert insane["nps_avg"] > easy["nps_avg"]
    assert insane["nps_peak"] >= easy["nps_peak"]


def test_stream_limit_respected():
    preset = get_preset("easy")
    chart = generate(_grid(), 60.0, None, preset, seed=5)
    streams = []
    run = 0
    counts = {}
    for n in chart.notes:
        counts[n.tick] = counts.get(n.tick, 0) + 1
    for tick in sorted(counts):
        if counts[tick] == 1:
            run += 1
            streams.append(run)
        else:
            run = 0
    assert max(streams or [0]) <= preset.max_stream


def test_lanes_bounds():
    chart = generate(_grid(), 30.0, None, "insane", seed=11, lanes=4)
    assert all(0 <= n.lane < 4 for n in chart.notes)
