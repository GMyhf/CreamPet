"""提醒强度样式测试：三档样式随等级单调变强、未知等级回退、连播句子感叹号递增。"""
import pytest

from cream_pet.core.reminder_style import (
    DEFAULT_INTENSITY,
    INTENSITY_LEVELS,
    INTENSITY_NAMES,
    NORMAL_STYLE,
    STYLES,
    intensity_choices,
    reminder_lines,
    style_for,
)


def test_three_levels_defined():
    assert INTENSITY_LEVELS == (1, 2, 3)
    assert DEFAULT_INTENSITY == 1
    assert set(INTENSITY_NAMES) == set(INTENSITY_LEVELS)
    assert [lv for _, lv in intensity_choices()] == [1, 2, 3]


def test_styles_grow_with_level():
    a, b, c = STYLES[1], STYLES[2], STYLES[3]
    # 气泡尺寸、字号、停留时长、遍数、爱心全部随等级单调变大
    for attr in (
        "font_pt", "max_w", "pad_x", "pad_y", "radius", "tail_h", "tail_w",
        "border_px", "hold_ms", "repeats", "hearts",
    ):
        assert getattr(a, attr) < getattr(b, attr) < getattr(c, attr), attr
    assert a.gap_ms == 0 and b.gap_ms > 0 and c.gap_ms > 0


def test_level_1_matches_normal_style():
    assert style_for(1) is NORMAL_STYLE
    assert NORMAL_STYLE.level == 1
    assert NORMAL_STYLE.repeats == 1


@pytest.mark.parametrize("bad", [0, 4, -1, None, "abc"])
def test_unknown_level_falls_back_to_normal(bad):
    assert style_for(bad) is NORMAL_STYLE


@pytest.mark.parametrize("level, n", [(1, 1), (2, 2), (3, 3)])
def test_reminder_lines_count_and_punctuation(level, n):
    lines = reminder_lines("喝水、起身", STYLES[level].repeats)
    assert len(lines) == n
    assert all("喝水、起身" in s and s.startswith("叮咚，") for s in lines)
    assert [s.count("！") for s in lines] == [1, 2, 3][:n]


def test_reminder_lines_clamps_repeats():
    assert len(reminder_lines("喝水", 0)) == 1
    assert len(reminder_lines("喝水", 9)) == 3
