"""生成 docs/screenshots 下的展示图：立绘、场景合成、两个对话框、逐帧过渡分镜、表情一览。

用法：python tools/make_screenshots.py
"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication

from cream_pet.core.reminder_style import STRONG_STYLE
from cream_pet.core.scheduler import REPEAT_INTERVAL, ReminderScheduler
from cream_pet.ui.dialogs import AddReminderDialog, ManageRemindersDialog
from cream_pet.ui.pet_window import CRY_HOLD, HAPPY_HOLD, Pet

SHOTS = ROOT / "docs" / "screenshots"
ASSETS = ROOT / "assets"


def make_transition_strip() -> None:
    """把逐帧过渡素材排成分镜：坐→趴（11 帧）、睡醒→坐（12 帧，含起点睡着帧）。

    所有帧用同一个比例尺（按全组最高的一帧定高）、脚底对齐地面线，
    所以分镜里的大小关系就是桌面上真实看到的大小关系；标签后标注该帧的停留时长。
    起身不另出素材：直接倒序复用趴下那 9 张手绘帧（cat_down_9..1）。
    """
    rows = [
        (
            "坐 → 趴（坐姿预备 0.26s → 9 帧手绘过渡 → 趴姿落定 0.30s，共 11 帧 ≈ 2.02 秒）",
            [
                ("坐姿·预备 0.26s", "cat_sit_open.png"),
                ("①起势 0.20s", "cat_down_1.png"),
                ("②迈爪 0.18s", "cat_down_2.png"),
                ("③前撑 0.16s", "cat_down_3.png"),
                ("④低伏 0.15s", "cat_down_4.png"),
                ("⑤贴地 0.15s", "cat_down_5.png"),
                ("⑥卧平 0.14s", "cat_down_6.png"),
                ("⑦落定 0.14s", "cat_down_7.png"),
                ("⑧收拢 0.16s", "cat_down_8.png"),
                ("⑨收尾 0.18s", "cat_down_9.png"),
                ("趴姿·落定 0.30s", "cat_prone_relaxed.png"),
            ],
        ),
        (
            "睡醒 → 坐（睁眼清醒 0.34s → 倒序复用 9 张手绘帧 → 坐姿落定 0.30s，共 11 帧 ≈ 2.10 秒；醒着趴起 10 帧 ≈ 1.76 秒）",
            [
                ("睡着(起点)", "cat_prone_closed.png"),
                ("睁眼·清醒 0.34s", "cat_prone_relaxed.png"),
                ("⑨收尾 0.20s", "cat_down_9.png"),
                ("⑧收拢 0.18s", "cat_down_8.png"),
                ("⑦落定 0.16s", "cat_down_7.png"),
                ("⑥卧平 0.15s", "cat_down_6.png"),
                ("⑤贴地 0.15s", "cat_down_5.png"),
                ("④低伏 0.14s", "cat_down_4.png"),
                ("③前撑 0.14s", "cat_down_3.png"),
                ("②迈爪 0.16s", "cat_down_2.png"),
                ("①起势 0.18s", "cat_down_1.png"),
                ("坐姿·落定 0.30s", "cat_sit_open.png"),
            ],
        ),
    ]
    target_h = 150                       # 全组最高的一帧（坐姿 420px）在分镜里的高度
    col_w, gap = 186, 10
    margin, title_h, label_h, row_gap, foot_h = 28, 30, 24, 34, 58
    n_cols = max(len(frames) for _, frames in rows)
    W = margin * 2 + n_cols * col_w + (n_cols - 1) * gap
    row_h = title_h + target_h + label_h + 6
    H = margin * 2 + row_h * len(rows) + row_gap * (len(rows) - 1) + foot_h

    pms = {
        name: QPixmap(str(ASSETS / name)) for _, frames in rows for _, name in frames
    }
    base_h = max(pm.height() for pm in pms.values())   # 同一比例尺 → 真实相对大小
    scale = target_h / base_h

    img = QImage(W, H, QImage.Format.Format_RGB32)
    img.fill(QColor("#f6f2ea"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    title_font = QFont("Microsoft YaHei", 12)
    title_font.setBold(True)
    label_font = QFont("Microsoft YaHei", 9)
    for r, (row_title, frames) in enumerate(rows):
        y0 = margin + r * (row_h + row_gap)
        p.setFont(title_font)
        p.setPen(QColor("#3d3428"))
        p.drawText(
            QRectF(margin, y0, W - margin * 2, title_h),
            int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
            row_title,
        )

        board = y0 + title_h
        line_y = board + target_h + 2
        p.setPen(QColor(170, 155, 135, 140))
        p.drawLine(margin, line_y, W - margin, line_y)

        for c, (label, name) in enumerate(frames):
            pm = pms[name]
            dw = pm.width() * scale
            dh = pm.height() * scale
            cx = margin + c * (col_w + gap) + col_w / 2
            p.drawPixmap(
                QRectF(cx - dw / 2, line_y - dh, dw, dh),
                pm,
                QRectF(0, 0, pm.width(), pm.height()),
            )
            p.setFont(label_font)
            p.setPen(QColor("#5a4e40"))
            p.drawText(
                QRectF(cx - col_w / 2, line_y + 4, col_w, label_h),
                int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
                label,
            )
            if c < len(frames) - 1:  # 帧间箭头（垂直居中在该帧上）
                p.setPen(QColor("#b49a78"))
                ax = cx + col_w / 2 + gap / 2
                p.drawText(
                    QRectF(ax - 14, line_y - dh / 2 - 12, 28, 24),
                    int(Qt.AlignmentFlag.AlignCenter),
                    "→",
                )

    p.setFont(label_font)
    p.setPen(QColor("#7a6c5a"))
    p.drawText(
        QRectF(margin, H - margin - foot_h + 6, W - margin * 2, foot_h - 6),
        int(
            Qt.AlignmentFlag.AlignLeft
            | Qt.AlignmentFlag.AlignVCenter
            | Qt.TextFlag.TextWordWrap
        ),
        "节奏：每帧停留 0.14～0.34 秒（慢起 → 中段略快 → 慢收），每帧开头用 smoothstep 交叉淡入补间"
        "（预乘相加合成，约 60fps 逐帧渲染，不硬切、不发灰）；坐→趴 11 帧 ≈ 2.02 秒，睡醒→坐 11 帧 ≈ 2.10 秒"
        "（醒着趴→坐 10 帧 ≈ 1.76 秒）。起身不另画素材：直接倒序复用趴下那 9 张手绘帧（同一组 QPixmap 对象），"
        "两个方向的尺寸/构图完全一致；逐帧高度单调（420→316 / 316→420 px），宽度平滑铺开再收拢（相邻手绘帧变化 ≤ 8%）。"
        "素材为 2x 高清透明 PNG（assets/cat_*.png），由 tools/make_assets.py 抠图并按瞳孔位置标定水平对齐（pupil_align.json），"
        "分镜按同一比例尺摆放。",
    )
    p.end()
    img.save(str(SHOTS / "05_transition.png"))


def make_expression_strip() -> None:
    """表情一览：坐姿 4 张脸 + 趴姿 2 张脸，同一比例尺、脚底对齐地面线。

    每张脸下面标注出现时机；同一姿势的几张脸身体位置完全一致（共用裁剪框与缩放比例）。
    """
    faces = [
        ("坐·睁眼", "日常 · 坐姿空闲", "cat_sit_open.png"),
        ("坐·闭眼", "眨眼瞬间（坐姿）", "cat_sit_closed.png"),
        ("坐·开心", f"摸摸头 / 双击 → 保持 {HAPPY_HOLD:g}s", "cat_sit_happy.png"),
        ("坐·哭哭", f"从高处摔下 → 保持 {CRY_HOLD:g}s", "cat_sit_cry.png"),
        ("趴·放松", "醒着趴着时（默认）", "cat_prone_relaxed.png"),
        ("趴·闭眼", "睡着（带呼吸起伏）", "cat_prone_closed.png"),
    ]
    title = "表情一览（坐姿 4 张脸 + 趴姿 2 张脸，同一比例尺）"
    target_h = 176                      # 全组最高的一帧（坐姿 420px）在分镜里的高度
    col_w, gap = 226, 14
    margin, title_h, label_h, foot_h = 28, 30, 46, 42
    n_cols = len(faces)
    W = margin * 2 + n_cols * col_w + (n_cols - 1) * gap
    H = margin * 2 + title_h + target_h + label_h + foot_h

    pms = {name: QPixmap(str(ASSETS / name)) for _, _, name in faces}
    base_h = max(pm.height() for pm in pms.values())   # 同一比例尺 → 真实相对大小
    scale = target_h / base_h

    img = QImage(W, H, QImage.Format.Format_RGB32)
    img.fill(QColor("#f6f2ea"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)

    title_font = QFont("Microsoft YaHei", 12)
    title_font.setBold(True)
    label_font = QFont("Microsoft YaHei", 9)
    sub_font = QFont("Microsoft YaHei", 8)

    p.setFont(title_font)
    p.setPen(QColor("#3d3428"))
    p.drawText(
        QRectF(margin, margin, W - margin * 2, title_h),
        int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
        title,
    )

    board = margin + title_h
    line_y = board + target_h + 2
    p.setPen(QColor(170, 155, 135, 140))
    p.drawLine(margin, line_y, W - margin, line_y)

    for c, (label, cond, name) in enumerate(faces):
        pm = pms[name]
        dw = pm.width() * scale
        dh = pm.height() * scale
        cx = margin + c * (col_w + gap) + col_w / 2
        p.drawPixmap(
            QRectF(cx - dw / 2, line_y - dh, dw, dh),
            pm,
            QRectF(0, 0, pm.width(), pm.height()),
        )
        p.setFont(label_font)
        p.setPen(QColor("#4a3f33"))
        p.drawText(
            QRectF(cx - col_w / 2, line_y + 6, col_w, 20),
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
            label,
        )
        p.setFont(sub_font)
        p.setPen(QColor("#8a7b68"))
        p.drawText(
            QRectF(cx - col_w / 2, line_y + 25, col_w, 18),
            int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop),
            cond,
        )

    p.setFont(sub_font)
    p.setPen(QColor("#7a6c5a"))
    p.drawText(
        QRectF(margin, H - margin - foot_h + 4, W - margin * 2, foot_h - 4),
        int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter),
        "同一姿势的表情帧与锚点帧共用裁剪框与缩放比例（tools/make_assets.py），只换脸不换身体位置；"
        "哭哭帧另按瞳孔间距做头部归一化（头放大系数 0.93），头部各行宽度与普通睁眼帧相差 ≤ 2%，切回普通脸不「头忽大忽小」；"
        "被拎起/摔落时收起临时表情，趴下后只剩「放松 / 闭眼」两种脸；摔落撞击强度 > 0.25（约 100px 高）才摔哭，"
        "趴着被摔会自己爬起来哭。素材为 2x 高清透明 PNG。",
    )
    p.end()
    img.save(str(SHOTS / "06_expressions.png"))


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    app = QApplication(sys.argv)

    pet = Pet()
    # 截图统一按 1.0x 标准尺寸抓，不受用户当前保存的缩放影响；
    # 直接改窗口尺寸而不走 _set_scale，避免把用户 QSettings 里的缩放值覆盖掉
    pet._scale = 1.0
    pet._w = max(1, round(pet._base_w * 1.0))
    pet._h = max(1, round(pet._base_h * 1.0))
    pet.setFixedSize(pet._w, pet._h)
    pet._y = pet._floor_y()
    pet._apply_pos()
    pet.show()
    app.processEvents()

    # 1) 单独立绘（透明底）
    pet.grab().save(str(SHOTS / "01_pet.png"))

    # 2) 场景合成：深色"桌面" + 提醒气泡（展示"加强"档气泡）+ 宠物
    pet.bubble.say("叮咚，该喝一杯水啦！", 60_000, STRONG_STYLE)
    app.processEvents()
    remind_bubble = pet.bubble.grab()
    pet_img = pet.grab()

    W, H = 880, 460
    canvas = QImage(W, H, QImage.Format.Format_RGB32)
    p = QPainter(canvas)
    grad = QLinearGradient(0, 0, 0, H)
    grad.setColorAt(0, QColor("#2a3446"))
    grad.setColorAt(1, QColor("#10141c"))
    p.fillRect(canvas.rect(), grad)
    p.setPen(QColor(255, 255, 255, 18))
    p.drawLine(0, H - 24, W, H - 24)

    pet_x = W - pet_img.width() - 60
    pet_y = H - pet_img.height() - 8
    p.drawPixmap(pet_x, pet_y, pet_img)
    p.drawPixmap(
        pet_x + pet_img.width() // 2 - remind_bubble.width() // 2,
        pet_y - remind_bubble.height() + 16,
        remind_bubble,
    )

    p.setPen(QColor("#f3ead9"))
    title_font = QFont("Microsoft YaHei", 16)
    title_font.setBold(True)
    p.setFont(title_font)
    p.drawText(
        QRectF(56, 96, 460, 40), int(Qt.AlignmentFlag.AlignLeft), "奶油桌宠 CreamPet"
    )
    p.setPen(QColor("#a8b3c7"))
    p.setFont(QFont("Microsoft YaHei", 10))
    p.drawText(
        QRectF(56, 144, 400, 240),
        int(Qt.TextFlag.TextWordWrap),
        "安静地坐着，或者趴下打个盹；\n"
        "摸摸会眯眼笑，摔疼会掉眼泪，趴着时一脸放松；\n"
        "坐 ↔ 趴是 9 张手绘帧的逐帧过渡，起身倒序复用；\n"
        "右键菜单或 Ctrl + 滚轮可以随时调大小；\n"
        "到点提醒你喝水、起身，每条提醒可选\n"
        "普通 / 加强 / 强烈——气泡更大、连说更多遍；\n"
        "一个用最小堆调度提醒的小小学习伴侣。",
    )
    p.end()
    canvas.save(str(SHOTS / "02_showcase.png"))

    # 3) 添加提醒对话框（选中间隔模式 + 强烈档展示）
    dlg = AddReminderDialog()
    dlg.repeat_box.setCurrentIndex(2)
    dlg.intensity_box.setCurrentIndex(dlg.intensity_box.findData(3))
    dlg.text_edit.setText("站起来走一走，看看远处")
    dlg.adjustSize()
    app.processEvents()
    dlg.grab().save(str(SHOTS / "03_dialog_add.png"))

    # 4) 管理提醒对话框（塞几条示例数据，三种强度各来一条）
    sched = ReminderScheduler()
    base = datetime.now()
    sched.add("喝一杯水", base + timedelta(minutes=40), "daily", intensity=2)
    sched.add("起来活动肩膀", base + timedelta(hours=2), intensity=1)
    sched.add(
        "站起来走一走，看看远处",
        base + timedelta(minutes=40),
        REPEAT_INTERVAL,
        interval_min=40,
        intensity=3,
    )
    manage = ManageRemindersDialog(sched)
    manage.adjustSize()
    app.processEvents()
    manage.grab().save(str(SHOTS / "04_dialog_manage.png"))

    # 5) 逐帧过渡分镜
    make_transition_strip()

    # 6) 表情一览
    make_expression_strip()

    print("screenshots saved:", SHOTS)


if __name__ == "__main__":
    main()
