"""提醒强度：气泡样式 + 重复播报节奏（纯逻辑，不依赖 Qt，可单独测试）。

每条提醒带一个强度等级（1/2/3），决定它到期时"提醒得有多用力"：
- 1 普通：小气泡说 1 遍（和平时说话一样大，轻轻提一句）；
- 2 加强：气泡更大、字更大、停留更久，连说 2 遍（第二遍多一个感叹号），飘 4 颗爱心；
- 3 强烈：最大气泡、连说 3 遍（感叹号一遍比一遍多）、飘 6 颗爱心。

BubbleStyle 同时被 ui.bubble（画气泡的几何/字体）和 ui.pet_window（排播报队列、
飘爱心）使用；scheduler 只存等级数字，不认识具体样式。
"""
from __future__ import annotations

from dataclasses import dataclass

INTENSITY_LEVELS = (1, 2, 3)
DEFAULT_INTENSITY = 1
INTENSITY_NAMES = {1: "普通", 2: "加强", 3: "强烈"}


@dataclass(frozen=True)
class BubbleStyle:
    """一种强度的气泡样式与播报节奏。长度单位都是逻辑像素，时长单位毫秒。"""

    level: int
    font_pt: int        # 字号（磅）
    max_w: int          # 文本折行的最大宽度
    pad_x: int          # 文本左右内边距
    pad_y: int          # 文本上下内边距
    radius: int         # 气泡圆角半径
    tail_h: int         # 气泡下方小尾巴的高度
    tail_w: int         # 小尾巴半宽
    border_px: float    # 气泡边框粗细
    hold_ms: int        # 每一遍气泡的停留时长
    repeats: int        # 连说几遍
    gap_ms: int         # 两遍之间的间隔
    hearts: int         # 每次提醒飘几颗爱心


NORMAL_STYLE = BubbleStyle(
    level=1, font_pt=10, max_w=260, pad_x=13, pad_y=9, radius=13,
    tail_h=11, tail_w=8, border_px=1.5,
    hold_ms=4500, repeats=1, gap_ms=0, hearts=2,
)
STRONG_STYLE = BubbleStyle(
    level=2, font_pt=13, max_w=340, pad_x=18, pad_y=13, radius=17,
    tail_h=15, tail_w=11, border_px=2.0,
    hold_ms=5200, repeats=2, gap_ms=500, hearts=4,
)
INTENSE_STYLE = BubbleStyle(
    level=3, font_pt=16, max_w=420, pad_x=24, pad_y=17, radius=21,
    tail_h=19, tail_w=14, border_px=2.5,
    hold_ms=6000, repeats=3, gap_ms=500, hearts=6,
)

STYLES = {1: NORMAL_STYLE, 2: STRONG_STYLE, 3: INTENSE_STYLE}


def style_for(level: int) -> BubbleStyle:
    """按强度等级取样式；未知等级退回普通样式（不让坏数据把界面弄崩）。"""
    try:
        level = int(level)
    except (TypeError, ValueError):
        return NORMAL_STYLE
    return STYLES.get(level, NORMAL_STYLE)


def intensity_choices() -> list[tuple[str, int]]:
    """给下拉框用的 (显示文字, 等级) 列表，从轻到重排列。"""
    return [
        (f"普通（小气泡说 {STYLES[1].repeats} 遍）", 1),
        (f"加强（大气泡连说 {STYLES[2].repeats} 遍）", 2),
        (f"强烈（最大气泡连说 {STYLES[3].repeats} 遍）", 3),
    ]


def reminder_lines(names: str, repeats: int) -> list[str]:
    """把提醒内容套成连说几遍的句子：感叹号一遍比一遍多（！ → ！！ → ！！！）。"""
    n = max(1, min(3, int(repeats)))
    return [f"叮咚，{names}{'！' * (k + 1)}" for k in range(n)]
