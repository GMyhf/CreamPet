"""猫头顶的小气泡，显示一句话后自动消失。

气泡的字号、最大宽度、内边距、圆角、尾巴、边框都来自 core.reminder_style.BubbleStyle：
普通说话用 NORMAL_STYLE；提醒到期时按提醒强度换成更大更醒目的样式。
"""
from __future__ import annotations

from PyQt6.QtCore import QRect, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication, QWidget

from ..core.reminder_style import NORMAL_STYLE, BubbleStyle


class Bubble(QWidget):
    """注意：窗口对鼠标透明（WindowTransparentForInput），不会挡住点击。"""

    def __init__(self, pet: QWidget):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._pet = pet
        self._text = ""
        self._tail_x = 20
        self._style: BubbleStyle = NORMAL_STYLE
        self._font = self._make_font(NORMAL_STYLE)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    @staticmethod
    def _make_font(style: BubbleStyle) -> QFont:
        return QFont("Microsoft YaHei", style.font_pt)

    def say(self, text: str, ms: int = 2600, style: BubbleStyle | None = None) -> None:
        """显示一句话 ms 毫秒；style 缺省为普通样式（提醒强度通过它放大气泡）。"""
        self._style = style or NORMAL_STYLE
        self._font = self._make_font(self._style)
        st = self._style
        self._text = text
        fm = QFontMetrics(self._font)
        rc = fm.boundingRect(
            QRect(0, 0, st.max_w, 800), int(Qt.TextFlag.TextWordWrap), text
        )
        self.resize(
            rc.width() + 2 * st.pad_x,
            rc.height() + 2 * st.pad_y + st.tail_h,
        )
        self.follow()
        self.show()
        self.raise_()
        self._hide_timer.start(ms)

    def follow(self) -> None:
        pet = self._pet
        g = pet.frameGeometry()
        scr = pet.screen()
        avail = (
            scr.availableGeometry()
            if scr
            else QApplication.primaryScreen().availableGeometry()
        )
        x = g.center().x() - self.width() // 2
        x = max(avail.left() + 4, min(x, avail.right() - self.width() - 4))
        y = g.top() - self.height() + 6
        margin = self._style.tail_w + 8
        self._tail_x = max(
            margin, min(g.center().x() - x, self.width() - margin)
        )
        self.move(x, y)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        st = self._style
        m = st.border_px / 2.0
        body_bottom = h - st.tail_h - m   # 气泡主体下边（尾巴从这里往下伸）

        path = QPainterPath()
        path.addRoundedRect(
            QRectF(m, m, w - 2 * m, body_bottom - m), st.radius, st.radius
        )
        tail = QPainterPath()
        tx = self._tail_x
        tail.moveTo(tx - st.tail_w, body_bottom)
        tail.lineTo(tx + st.tail_w, body_bottom)
        tail.lineTo(tx, h - m)
        tail.closeSubpath()
        path = path.united(tail)

        p.setPen(QPen(QColor(232, 196, 160, 235), st.border_px))
        p.setBrush(QColor(255, 255, 255, 243))
        p.drawPath(path)

        p.setFont(self._font)
        p.setPen(QColor(90, 74, 66))
        p.drawText(
            QRectF(st.pad_x, st.pad_y, w - 2 * st.pad_x, h - 2 * st.pad_y - st.tail_h),
            int(Qt.TextFlag.TextWordWrap) | int(Qt.AlignmentFlag.AlignLeft),
            self._text,
        )
