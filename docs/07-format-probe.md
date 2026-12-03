# 07 · 格式探针（S0，唯一的硬前置）

Malody 没有公开的 `.mc` 谱面规范。本仓库 `format_malody.py` 里的字段名
（`time` / `note` / `beat` / `column` / `endbeat`）全部来自社区逆向，**未经验证**。
在 H1 通过前，导出功能只能算"可能能用"。

## 任务

1. 用你本机的 Malody 导出 2–3 个谱面 `.mcz`（不同 mode / 不同版本更佳）；
2. `python -m malody_helper probe song.mcz` 看结构；
3. `python -m malody_helper roundtrip song.mcz` 验证读入-原样写回是否无损；
4. 逐字段做"改一个值 → 重新导入客户端 → 观察变化"实验，填下表。

## 字段登记表（填完即成为白名单）

| 字段 | 层级 | 类型 | 实验（改成什么） | 客户端表现 | 结论 |
|---|---|---|---|---|---|
| `meta.mode` | meta | str | Key → Taiko | ? | ? |
| `meta.version` | meta | str | 改大/改小 | ? | ? |
| `time[].beat` | time | int[4] | 加 1 拍 | 网格整体后移？ | ? |
| `time[].bpm` | time | num | 120 → 240 | ? | ? |
| `note[].beat` | note | int[4] | 前移 1/4 拍 | ? | ? |
| `note[].column` | note | int | 0 ↔ 3 | 左右镜像还是同侧？ | ? |
| hold 相关字段 | note | ? | 加/删 | 长条是否被识别？ | ? |

## 已知必须回答的三个问题

1. `beat` 是 `[小节, 拍, 分子, 分母]` 还是别的编码？**0 基还是 1 基**？
   （对应 `format_malody.BEAT_BASE`）
2. **Offset 在文件里怎么表达**：是 `time[0].beat` 非零，还是 meta 里有独立字段？
   （对应"负 offset"能否表达）
3. `column` 的方向：0 是最左还是最右？（H4 验收项）

## 结论落点

探针结论只改三个地方：
- `format_malody.BEAT_BASE / MEASURE_BEATS`
- `GUIDE_KEYS / HOLD_KEYS`
- `BeatGrid` 的 offset 写入方式

改完把 H1（round-trip diff = 0）跑绿，导出功能才可对外声称"可用"。
