# 02 · 技术架构

## 端的选择：桌面（Python + PySide6）

| | 桌面 Python/Qt | Web/TS |
|---|---|---|
| 音频精度 | 高，可控 | 浏览器解码不可控 |
| 算法生态 | librosa/numpy 原生 | 需 WASM 移植 |
| 文件系统（.mcz 打包） | 直接读写 | 受限 |
| 分发 | 体积大 | 开链即用 |

成败在**亚 10ms 对音精度**与**算法迭代速度**，不在分发便利 → 选桌面。
`core` 为纯 Python 包，将来换壳（Tauri/Web）时原样保留。

## 模块划分（本仓库已实现 core 部分）

```
UI (PySide6)  ── 未实现
  ↓ 只调 core API
core（纯 Python，可无头测试）
  audio_io      解码 / 单声道化 / 重采样        ✅
  analysis      onset → 周期 → 相位 → 置信度    ✅
  ir            PPQ 整数 tick / 谱面模型        ✅
  generator     骨架生成 + 修复器               ✅
  analyzer      特征向量（闭环裁判）            ✅
  difficulty    四档预设                        ✅
  format_malody .mc/.mcz 适配器（未验证）        ⚠️
  project       .mproj 存盘 / autosave          ⬜
```

## 数据流

```
音频 → decoder → PCM ─┬→ 波形缓存
                      └→ analysis → Hypothesis[]
                                    ↓（人工确认）
Project{audio_sha, offset_samples, bpm_map[], ppq}
        ↓
generator + difficulty preset → Chart(notes in ticks) + genLog
        ↓  ⇄ 编辑器编辑（undo stack）
analyzer → 特征向量 / 难度评分
        ↓
format_malody.export → validator → .mc → zip → .mcz
```

## 技术风险

| # | 风险 | 缓解 |
|---|---|---|
| 1 | 谱面格式无官方文档 | 探针先行；适配器隔离；golden round-trip |
| 2 | BPM 半/倍速误判 | 多候选 + 试听 + ×2/÷2 |
| 3 | 时钟漂移 | 帧计数时钟 + 采样点定位 |
| 4 | 生成谱不可玩 | DP 约束 + 修复器 + 日志 + 盲测 |
| 5 | 分析库许可（AGPL/GPL） | 分发前重估，core 边界可替换 |
| 6 | 长曲渲染卡顿 | 峰值金字塔 + 视口裁剪 |
| 7 | 浮点时间累积误差 | 全链路整数 tick |

## 实现路径

| 阶段 | 交付 | 通过条件 |
|---|---|---|
| S0 | 格式探针 + round-trip 测试 | 字段 diff = 0 |
| S1 | core/ir + audio_io + analysis（CLI） | 20 首 top-2 ≥95% |
| S2 | generator + 预设 + 导出（CLI） | 客户端 100% 加载 |
| S3 | Qt：导入页 + 分析确认页 + 对音台 | offset ≤10ms 占 ≥90% |
| S4 | 轨道编辑器 + 导出页 + autosave | 全流程可跑通 |

S0/S1 全部走 CLI：最贵的不确定性（格式、检测精度）都不在 UI 上。
