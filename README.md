# malody-chart-helper

Malody 写谱辅助工具的核心库与 CLI：**检测 BPM/Offset → 生成可编辑骨架 → 导出谱面**。

> 定位：**不是"一键出好谱"**。它产出的是可编辑的运动量骨架，
> 节奏型选择、旋律照顾、观赏性段落仍然需要人工打磨。
> 自动结果一律当"建议"，必须人工确认后才采纳。

## 当前状态（诚实版）

| 模块 | 状态 | 说明 |
|---|---|---|
| `ir` 时间基座 | ✅ 可用 | PPQ=480 整数 tick + 采样点，负 offset 支持 |
| `audio_io` 解码 | ✅ 可用 | soundfile → ffmpeg → wave 三级降级 |
| `analysis` BPM/Offset | ✅ 可用 | 折叠求和 + 爬山精修；合成轨 BPM 误差 ≤0.004、offset 残余 ~9ms |
| `difficulty` 四档预设 | ⚠️ 参数待标定 | 数值是依据经验的初始假设，需用真实谱统计校准 |
| `generator` 骨架生成 | ✅ 可用 | 密度曲线 + 车道惩罚 + 修复器，同种子可复现 |
| `analyzer` 特征分析 | ✅ 可用 | 生成器的闭环裁判，也是标定工具 |
| `format_malody` 导出 | 🟡 结构已实测 | 字段语义已确认；3 项待实机验证（见 [探针报告](docs/07-format-probe.md)） |
| GUI 编辑器 | ⬜ 未开始 | PySide6，设计见 [docs/05-editor.md](docs/05-editor.md) |
| `.mproj` 工程存盘 | ⬜ 未开始 | |

## 实测（GitHub Actions，合成点击轨）

| 用例 | BPM 误差 | Offset 误差 | 排名 |
|---|---|---|---|
| 128 BPM | +0.001 | +9.2 ms | rank 1 |
| 87.5 BPM | +0.004 | +8.1 ms | rank 1 |
| 174 BPM | +0.003 | +8.8 ms | rank 1 |

单元测试 + `selftest` 在 Python 3.12 / 3.13 上全绿。
**已知偏差**：offset 存在约 +9ms 的系统性残差（合成轨标定），已落在验收线（中位 ≤10ms）内，
但需要在真实曲库上复核后才决定是否继续校正；BPM 精度已满足"4 分钟曲末端漂移 ≤30ms"（≈±0.02）。

## 快速开始

```bash
pip install numpy            # 必需
pip install soundfile        # 可选，没有则回退 ffmpeg/wave

# 1) 检测
python -m malody_helper detect song.mp3
python -m malody_helper detect song.mp3 --json

# 2) 生成骨架（自动检测）
python -m malody_helper gen song.mp3 --preset hard --out chart.mc

# 3) 手动指定 BPM/Offset（检测失败时的兜底）
python -m malody_helper gen song.mp3 --bpm 174 --offset-ms 1234 --out chart.mc

# 4) 格式探针（拿到官方样例后的第一件事）
python -m malody_helper probe official.mcz
python -m malody_helper roundtrip official.mcz

# 5) 自检（不需要任何音频文件）
python -m malody_helper selftest
```

`detect` 输出示例：

```
sr=44100 hop=512 duration=213.45s
  #0 bpm= 174.002 offset=  312.48ms score= 6.31 conf=0.87
  #1 bpm=  87.001 offset=  312.51ms score= 5.94 conf=0.62 倍速歧义
  ! 存在倍速/半速歧义：请试听节拍器后用 ×2 / ÷2 切换，不要直接采纳
```

## 目录

```
malody_helper/
  ir.py             整数 tick 时间基座、BeatGrid、Chart/Note
  audio_io.py       解码 / 单声道化 / 重采样
  analysis.py       onset 包络、折叠求和检测、置信度
  difficulty.py     四档预设
  generator.py      骨架生成 + 修复器
  analyzer.py       特征向量（nps/jack/多押/手序…）
  format_malody.py  .mc/.mcz 读写（⚠️ 字段未验证）
  cli.py            命令行入口
docs/               MVP / 架构 / 检测 / 生成 / 编辑器 / QA / 探针
tests/              单元测试（合成点击轨，无需外部素材）
tools/make_clicktrack.py  生成已知真值的合成轨
```

## 为什么不用 librosa 的 `tempo()`

验收要求"4 分钟曲末端漂移 ≤30ms"，等价于 **BPM 精度 ±0.02**。
`tempo()` 只给候选，半倍速误判很常见。本项目用"折叠求和"联合求解周期与相位：

```
r(φ) = Σ_n env(n) · [ n mod p == φ ]
```

一次 O(F) 同时得到周期、相位和命中度分数，再做 ±6% 精修。

## 开发

```bash
pip install -e ".[dev]"
python -m pytest -q
python -m malody_helper selftest
```

CI 会跑两个 Python 版本 + 合成轨自检。

## 路线图

- [x] S1 core：`ir` / `audio_io` / `analysis`
- [x] S2 core：`generator` / `difficulty` / `analyzer`
- [x] **S0 格式探针**：字段语义实测确认（2025-12），剩余列方向/offset 符号待实机验证
- [ ] PySide6 外壳：导入页 + 分析确认页 + 对音台
- [ ] 轨道编辑器（缩放 / 吸附 / 批量偏移 / 标记 / Undo）
- [ ] `.mproj` 工程存盘 + autosave
- [ ] 难度预设用真实谱标定

## 许可

MIT。注意：若要分发，`soundfile`/`ffmpeg` 等依赖的许可需单独评估；
`aubio`(GPL-3)、`Essentia`(AGPL-3) 未引入本仓库。

## 免责

Malody 谱面格式无官方公开规范，本仓库对其的解析属逆向实践，可能与
不同客户端版本不符。导出功能在 H1（官方样例 round-trip）通过前请勿用于正式投稿。

