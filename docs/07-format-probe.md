# 07 · 格式探针（已实测确认）

用一份官方导出的 4K Key 谱（`.mcz`）实测，结论如下。
**仍标注 ⚠️ 的三项需要实机导入验证。**

## 包结构

`.mcz` 是 zip：`chart.mc` + 音频（mp3）+ 封面（jpg）。一个包里可以有多份 `.mc`
（原谱与改谱各一份），按文件名区分，谱名在 `meta.version` 里。

## .mc 顶层

`meta` / `time` / `effect` / `note` / `extra`

| 字段 | 实测内容 |
|---|---|
| `meta.$ver` | 0 |
| `meta.creator` / `version` / `background` | 作者 / 难度名 / 封面文件名 |
| `meta.preview` | 预览起始时间（ms），样例 70251 |
| `meta.mode` | **0 = Key** |
| `meta.mode_ext` | `{"column":4,"bar_begin":0}` —— 键数在这里 |
| `meta.song` | `{title, artist, id, titleorg, artistorg}` |
| `time[]` | `{"beat":[0,0,1],"bpm":199}`，支持多段 |
| `note[]` | 见下 |
| `extra` | 编辑器状态 `{"test":{"divide":4,"speed":100,...}}`，导出应原样保留 |
| `effect` | 空数组（样例中恒为空） |

## beat 编码（**关键**）

```
beat = [拍, 分子, 分母]      位置 = 拍 + 分子/分母   （单位是"拍"，不是小节）
```

- 样例里的分母：`1, 4, 6, 8, 12, 24, 288`；
- `[11,3,6]` = 11.5 拍，`[5,0,4]` = 5 拍；
- 验证方式：按"拍"解释，末音 142.6s，与 3.6MB 的 mp3 时长吻合；按"小节(4拍)"解释是 570s，不可能。

## 音符

```json
{"beat":[5,0,4],"column":2}                    // 普通
{"beat":[12,0,4],"endbeat":[13,0,4],"column":3} // 长条
```

- `column`：0..3（4K）；⚠️ **0 是最左还是最右未验证**（需实机看）；
- 长条就是带 `endbeat` 的音符，无 type 字段。

## 音频条目与 Offset（**最大发现**）

`note` 数组的**第一条**不是音符，是音频：

```json
{"beat":[0,0,1], "sound":"xxx.mp3", "vol":100, "offset":251, "type":1}
```

- `type: 1` 标记这是音频条目；
- **`offset`（毫秒）就是整谱的 Offset** —— `.mc` 没有独立的 offset 字段；
- `sound` 是音频文件名，必须与包内文件一致；
- ⚠️ 正负方向未验证：本仓库按"网格 0 点距音频起点 251ms"处理（导出即写回该值）。

## 对代码的影响

`format_malody.py` 据此重写：

- `tick_to_beat()` 输出 3 元素并按 `Fraction.limit_denominator(288)` 约分；
- `export_obj()` 会把音频条目放在 `note[0]`，offset 取自 `BeatGrid.offset_samples`；
- `chart_from_obj()` 从音频条目读回 offset，并跳过该条目不当作音符；
- round-trip（读入→原样写出）必须逐字段相等。

## 仍需实机确认的三件事

1. `column` 方向（0 最左/最右）；
2. `offset` 正负号；
3. 生成谱里的约分分母（如 1/3 vs 1/6）是否影响客户端显示。

验证方法：拿导出文件在 Malody 里加载，看①左右是否镜像②整体是否早/晚 251ms③网格显示是否正常。
