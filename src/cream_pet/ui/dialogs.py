"""添加提醒 / 管理提醒 的小对话框。

- 添加提醒：内容、时间、重复方式（一次 / 每天 / 每隔 N 分钟）、强度（普通 / 加强 / 强烈）；
- 管理提醒：列出现有提醒（含强度标签），支持删除和修改强度。

强度只决定提醒到期时的"表现"（气泡大小、连说几遍、爱心数量），
具体档位来自 core.reminder_style，数据层（scheduler）只存 1/2/3。
"""
from __future__ import annotations

from datetime import datetime, timedelta

from PyQt6.QtCore import QTime, Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTimeEdit,
    QVBoxLayout,
)

from ..core.reminder_style import INTENSITY_LEVELS, INTENSITY_NAMES, intensity_choices
from ..core.scheduler import (
    DEFAULT_INTERVAL_MIN,
    DEFAULT_INTENSITY,
    MAX_INTERVAL_MIN,
    MAX_TEXT_LEN,
    MIN_INTERVAL_MIN,
    REPEAT_DAILY,
    REPEAT_INTERVAL,
    parse_due_today,
)


def kind_text(rem) -> str:
    """提醒类型的中文描述（列表展示用）。"""
    if rem.repeat == REPEAT_DAILY:
        return "每天"
    if rem.repeat == REPEAT_INTERVAL:
        return f"每{rem.interval_min}分钟"
    return "一次"


def intensity_text(level: int) -> str:
    return INTENSITY_NAMES.get(level, INTENSITY_NAMES[DEFAULT_INTENSITY])


class AddReminderDialog(QDialog):
    """输入内容 + 触发方式 + 强度；点确定后通过 values() 取结果。

    values() 返回 (text, due, repeat, interval_min, intensity)：
    - repeat 为 "none"/"daily" 时 interval_min 为 0，due 由时间控件决定；
    - repeat 为 "interval" 时 due = 现在 + N 分钟，之后每 N 分钟提醒一次；
    - intensity 为 1（普通）/ 2（加强）/ 3（强烈）。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("添加提醒")
        self.setMinimumWidth(400)

        self.text_edit = QLineEdit(self)
        self.text_edit.setPlaceholderText("提醒内容，例如：喝一杯水")
        self.text_edit.setMaxLength(MAX_TEXT_LEN)

        self.time_edit = QTimeEdit(self)
        self.time_edit.setDisplayFormat("HH:mm")
        self.time_edit.setTime(QTime.currentTime().addSecs(30 * 60))

        self.repeat_box = QComboBox(self)
        self.repeat_box.addItem("只提醒一次", "none")
        self.repeat_box.addItem("每天", REPEAT_DAILY)
        self.repeat_box.addItem("每隔 N 分钟", REPEAT_INTERVAL)

        self.minutes_spin = QSpinBox(self)
        self.minutes_spin.setRange(MIN_INTERVAL_MIN, MAX_INTERVAL_MIN)
        self.minutes_spin.setValue(DEFAULT_INTERVAL_MIN)
        self.minutes_spin.setSuffix(" 分钟/次")

        self.intensity_box = QComboBox(self)
        for label, level in intensity_choices():
            self.intensity_box.addItem(label, level)
        self.intensity_box.setCurrentIndex(
            self.intensity_box.findData(DEFAULT_INTENSITY)
        )

        self.hint = QLabel(self)
        self.hint.setStyleSheet("color: #888;")

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("确定")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("提醒我：", self))
        layout.addWidget(self.text_edit)
        row = QHBoxLayout()
        row.addWidget(QLabel("时间：", self))
        row.addWidget(self.time_edit)
        row.addSpacing(12)
        row.addWidget(QLabel("方式：", self))
        row.addWidget(self.repeat_box)
        layout.addLayout(row)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("间隔：", self))
        row2.addWidget(self.minutes_spin)
        row2.addStretch(1)
        layout.addLayout(row2)
        row3 = QHBoxLayout()
        row3.addWidget(QLabel("强度：", self))
        row3.addWidget(self.intensity_box)
        row3.addStretch(1)
        layout.addLayout(row3)
        layout.addWidget(self.hint)
        layout.addWidget(buttons)

        self.repeat_box.currentIndexChanged.connect(self._sync_controls)
        self._sync_controls()

        self._values: tuple[str, datetime, str, int, int] | None = None

    def _sync_controls(self) -> None:
        interval = self.repeat_box.currentData() == REPEAT_INTERVAL
        self.minutes_spin.setEnabled(interval)
        self.time_edit.setEnabled(not interval)
        if interval:
            self.hint.setText(
                "确定后开始计时，每隔设定的分钟数提醒一次。"
                "强度越高，提醒气泡越大、连说的遍数越多。"
            )
        else:
            self.hint.setText(
                "若今天的这个时间已过，会自动安排到明天。"
                "强度越高，提醒气泡越大、连说的遍数越多。"
            )

    def _on_ok(self) -> None:
        text = self.text_edit.text().strip()
        if not text:
            QMessageBox.warning(self, "还差一点", "提醒内容不能为空哦。")
            return
        repeat = str(self.repeat_box.currentData())
        intensity = int(self.intensity_box.currentData() or DEFAULT_INTENSITY)
        if repeat == REPEAT_INTERVAL:
            minutes = self.minutes_spin.value()
            due = datetime.now().replace(microsecond=0) + timedelta(minutes=minutes)
            self._values = (text, due, repeat, minutes, intensity)
        else:
            due = parse_due_today(
                self.time_edit.time().toString("HH:mm"), datetime.now()
            )
            self._values = (text, due, repeat, 0, intensity)
        self.accept()

    def values(self) -> tuple[str, datetime, str, int, int] | None:
        return self._values


class ManageRemindersDialog(QDialog):
    """列出现有提醒（按时间排序），支持删除和修改强度。数据直接改在 scheduler 上。"""

    def __init__(self, scheduler, parent=None):
        super().__init__(parent)
        self.setWindowTitle("我的提醒")
        self.setMinimumSize(480, 320)
        self.scheduler = scheduler

        self.list_widget = QListWidget(self)
        self.list_widget.currentItemChanged.connect(self._sync_intensity)

        self.intensity_box = QComboBox(self)
        for lv in INTENSITY_LEVELS:
            self.intensity_box.addItem(intensity_text(lv), lv)
        self.apply_btn = QPushButton("改强度", self)
        self.apply_btn.clicked.connect(self._apply_intensity)

        delete_btn = QPushButton("删除选中", self)
        delete_btn.clicked.connect(self._delete_selected)
        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.accept)

        row = QHBoxLayout()
        row.addWidget(QLabel("强度：", self))
        row.addWidget(self.intensity_box)
        row.addWidget(self.apply_btn)
        row.addStretch(1)
        row.addWidget(delete_btn)
        row.addWidget(close_btn)

        layout = QVBoxLayout(self)
        layout.addWidget(self.list_widget)
        layout.addLayout(row)
        self._refresh()

    def _selected_id(self) -> str | None:
        item = self.list_widget.currentItem()
        if item is None:
            return None
        return item.data(Qt.ItemDataRole.UserRole)

    def _refresh(self, select_id: str | None = None) -> None:
        keep = select_id or self._selected_id()
        self.list_widget.blockSignals(True)
        self.list_widget.clear()
        items = self.scheduler.items()
        if not items:
            self.list_widget.addItem(QListWidgetItem("还没有提醒，右键宠物添加一个吧"))
            self.list_widget.blockSignals(False)
            self._sync_intensity()
            return
        target_row = 0
        for row, rem in enumerate(items):
            item = QListWidgetItem(
                f"{rem.due:%m-%d %H:%M}   {kind_text(rem)}   "
                f"【{intensity_text(rem.intensity)}】{rem.text}"
            )
            item.setData(Qt.ItemDataRole.UserRole, rem.id)
            self.list_widget.addItem(item)
            if rem.id == keep:
                target_row = row
        self.list_widget.setCurrentRow(target_row)
        self.list_widget.blockSignals(False)
        self._sync_intensity()

    def _sync_intensity(self, *_args) -> None:
        """选中项变化时，把下方强度控件同步成该提醒当前的强度。"""
        rid = self._selected_id()
        rem = self.scheduler.get(rid) if rid else None
        has = rem is not None
        self.intensity_box.setEnabled(has)
        self.apply_btn.setEnabled(has)
        if has:
            idx = self.intensity_box.findData(rem.intensity)
            if idx >= 0:
                self.intensity_box.setCurrentIndex(idx)

    def _apply_intensity(self) -> None:
        rid = self._selected_id()
        if not rid:
            return
        level = int(self.intensity_box.currentData() or DEFAULT_INTENSITY)
        if self.scheduler.update_intensity(rid, level):
            self._refresh(select_id=rid)

    def _delete_selected(self) -> None:
        item = self.list_widget.currentItem()
        if item is None:
            return
        rid = item.data(Qt.ItemDataRole.UserRole)
        if rid:
            self.scheduler.remove(rid)
            self._refresh()
