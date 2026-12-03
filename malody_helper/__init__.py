"""Malody 写谱辅助 —— 核心库（不含 GUI）。

模块：
    ir              整数 tick 时间基座 / 谱面模型
    audio_io        音频导入与单声道化
    analysis        BPM / Offset 检测（折叠求和）
    difficulty      四档难度预设
    generator       基础谱面骨架生成
    analyzer        特征分析（生成器闭环裁判 / 难度标定）
    format_malody   .mc/.mcz 适配器（⚠️ 字段未验证）
"""

__version__ = "0.1.0"
