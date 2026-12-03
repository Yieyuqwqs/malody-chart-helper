import json

from malody_helper.format_malody import (
    beat_to_tick, chart_from_obj, export_obj, is_audio_note, load_obj,
    roundtrip, save_obj, tick_to_beat,
)
from malody_helper.generator import generate
from malody_helper.ir import BeatGrid

# 结构与官方导出样例一致（内容为合成数据，不含任何真实谱面素材）
TEMPLATE = {
    "meta": {
        "$ver": 0, "creator": "unit-test", "background": "b.jpg",
        "version": "test", "preview": 0, "id": 0, "mode": 0, "time": 0,
        "song": {"title": "t", "artist": "a", "id": 0,
                 "titleorg": "t", "artistorg": "a"},
        "mode_ext": {"column": 4, "bar_begin": 0},
    },
    "time": [{"beat": [0, 0, 1], "bpm": 199}],
    "effect": [],
    "note": [
        {"beat": [0, 0, 1], "sound": "a.mp3", "vol": 100, "offset": 251, "type": 1},
        {"beat": [5, 0, 4], "column": 2},
        {"beat": [11, 3, 6], "column": 1},
        {"beat": [12, 0, 4], "endbeat": [13, 0, 4], "column": 3},
    ],
    "extra": {"test": {"divide": 4}},
}


def test_beat_encoding_matches_official_style():
    assert tick_to_beat(0) == [0, 0, 1]
    assert tick_to_beat(120) == [0, 1, 4]
    assert tick_to_beat(160) == [0, 1, 3]
    assert tick_to_beat(480) == [1, 0, 1]
    assert beat_to_tick([11, 3, 6]) == 5520       # 11.5 拍
    for tick in (0, 120, 160, 480, 960, 5520, 12345):
        assert beat_to_tick(tick_to_beat(tick)) == tick


def test_roundtrip_is_identity(tmp_path):
    p = tmp_path / "a.mc"
    p.write_text(json.dumps(TEMPLATE), encoding="utf-8")
    ok, diffs = roundtrip(p)
    assert ok, diffs


def test_audio_note_detected():
    assert is_audio_note(TEMPLATE["note"][0])
    assert not is_audio_note(TEMPLATE["note"][1])


def test_chart_from_obj_reads_offset_and_notes():
    chart, warnings = chart_from_obj(TEMPLATE, sr=44100)
    assert len(chart.notes) == 3
    assert chart.notes[0].lane == 2
    assert chart.notes[1].tick == 5520
    assert chart.notes[2].type == "hold"
    assert abs(chart.grid.offset_samples - 251 / 1000 * 44100) < 1e-6
    assert chart.grid.segments[0].bpm == 199.0
    assert warnings == [] or isinstance(warnings, list)




def test_export_keeps_audio_note_and_writes_offset(tmp_path):
    chart = generate(BeatGrid.constant(150.0, 0.25 * 44100, 44100), 20.0, None, "easy", seed=1)
    obj = export_obj(TEMPLATE, chart, meta={"creator": "x", "version": "v1"})
    audio = obj["note"][0]
    assert audio["type"] == 1
    assert audio["offset"] == 250          # 0.25s
    assert audio["sound"] == "a.mp3"       # 模板音频条目被保留
    assert len(obj["note"]) == len(chart.notes) + 1
    assert obj["meta"]["creator"] == "x"
    assert obj["meta"]["mode"] == 0
    assert obj["meta"]["mode_ext"]["column"] == 4
    assert obj["extra"] == {"test": {"divide": 4}}
    p = tmp_path / "b.mc"
    save_obj(obj, p)
    assert load_obj(p)["note"][1]["column"] == chart.notes[0].lane


def test_sub_288_grid_is_lossy():
    # 1 tick = 1/480 拍，超出 Malody 的 1/288 网格，会就近取整（最大误差 1/576 拍）
    assert tick_to_beat(1) == [0, 1, 288]      # 就近取整到 1/288 拍
    from malody_helper.format_malody import is_exact
    assert is_exact(120) and is_exact(160)
    assert not is_exact(1)        # 1/480 拍：分母 480 > 288，无法无损表达
    assert is_exact(2)            # 2/480 = 1/240 拍：分母 240 <= 288，可以无损表达
    assert is_exact(3) and is_exact(5) and is_exact(30)
