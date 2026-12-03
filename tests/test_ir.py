import pytest

from malody_helper.ir import BeatGrid, BpmSegment, Chart, Note


def test_constant_grid():
    g = BeatGrid.constant(120.0, 0.0, 44100)
    assert g.sample_of(0) == 0.0
    assert g.sample_of(480) == pytest.approx(22050.0)
    assert g.tick_of(22050) == 480


def test_negative_offset():
    g = BeatGrid.constant(120.0, -5000.0, 44100)
    assert g.sample_of(0) == -5000.0
    assert g.tick_of(0) > 0
    assert g.tick_of(-5000.0) == 0


def test_negative_tick_before_origin():
    g = BeatGrid.constant(120.0, 1000.0, 44100)
    assert g.seconds_at(-480) == pytest.approx(-0.5)
    assert g.sample_of(-480) == pytest.approx(1000.0 - 22050.0)


def test_two_segments():
    g = BeatGrid(sr=44100, offset_samples=0.0,
                 segments=[BpmSegment(0, 120.0), BpmSegment(1920, 240.0)])
    assert g.seconds_at(1920) == pytest.approx(2.0)
    assert g.seconds_at(2400) == pytest.approx(2.25)
    assert g.tick_at_seconds(2.25) == pytest.approx(2400.0)
    assert g.tick_of(g.sample_of(1920)) == 1920


def test_validate_and_bad_segments():
    g = BeatGrid.constant(128.0, 0.0, 44100)
    assert g.validate() == []
    with pytest.raises(ValueError):
        BeatGrid(sr=44100, offset_samples=0.0, segments=[BpmSegment(480, 120.0)])
    with pytest.raises(ValueError):
        BpmSegment(0, 0.0)


def test_beat_ticks():
    g = BeatGrid.constant(120.0, 0.0, 44100)
    assert g.beat_ticks(0, 1920, subdiv=2) == [0, 240, 480, 720, 960, 1200, 1440, 1680]


def test_note_validation():
    with pytest.raises(ValueError):
        Note(0, 0, type="hold")
    with pytest.raises(ValueError):
        Note(0, 0, type="hold", end_tick=0)
    with pytest.raises(ValueError):
        Note(0, -1)


def test_chart_conflicts_detects_overlap():
    g = BeatGrid.constant(120.0, 0.0, 44100)
    chart = Chart(grid=g, lanes=4, notes=[
        Note(0, 0, type="hold", end_tick=960),
        Note(480, 0),
    ])
    assert chart.conflicts()
