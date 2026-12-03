import json

from malody_helper.format_malody import (
    beat_to_tick, chart_from_obj, export_obj, load_obj, roundtrip,
    save_obj, tick_to_beat,
)
from malody_helper.generator import generate
from malody_helper.ir import BeatGrid

TEMPLATE = {
    "meta": {"mode": "Key", "version": "0.1", "song": "t", "creator": "unit-test"},
    "time": [{"beat": [0, 0, 0, 480], "bpm": 120.0}],
    "note": [{"beat": [0, 0, 0, 480], "column": 0}],
}


def test_beat_roundtrip():
    for tick in (0, 1, 479, 480, 1919, 1920, 123456, -480):
        assert beat_to_tick(tick_to_beat(tick)) == tick


def test_roundtrip_is_identity(tmp_path):
    p = tmp_path / "a.mc"
    p.write_text(json.dumps(TEMPLATE), encoding="utf-8")
    ok, diffs = roundtrip(p)
    assert ok, diffs


def test_export_matches_chart_size(tmp_path):
    chart = generate(BeatGrid.constant(150.0, 0.0, 44100), 20.0, None, "easy", seed=1)
    obj = export_obj(TEMPLATE, chart, meta={"creator": "x"})
    assert len(obj["note"]) == len(chart.notes)
    assert obj["meta"]["creator"] == "x"
    assert obj["meta"]["mode"] == "Key"   # 模板字段必须保留
    p = tmp_path / "b.mc"
    save_obj(obj, p)
    assert load_obj(p)["note"][0]["column"] == chart.notes[0].lane


def test_chart_from_obj_parses():
    chart, warnings = chart_from_obj(TEMPLATE)
    assert len(chart.notes) == 1
    assert chart.notes[0].lane == 0
    assert chart.grid.segments[0].bpm == 120.0
    assert isinstance(warnings, list)
