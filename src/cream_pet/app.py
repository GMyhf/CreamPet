"""应用入口：组装 QApplication、宠物窗口和托盘图标。"""
from __future__ import annotations

import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import quotes
from .paths import ASSETS, QUOTES_FILE
from .ui.pet_window import Pet


def main() -> None:
    if not (ASSETS / "cat_sit_open.png").exists():
        print("assets missing: run `python tools/make_assets.py` first")
        sys.exit(1)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("CreamPet")

    pet = Pet()

    # 托盘图标：即使猫跑到屏幕外面也能找回来
    tray = QSystemTrayIcon(QIcon(str(ASSETS / "tray.png")), app)
    tray_menu = QMenu()
    tray_menu.addAction("叫它一声", lambda: (pet.show(), pet._on_single_click()))
    tray_menu.addAction("换一句语录", pet._new_quote)
    tray_menu.addAction("退出", pet._quit)
    tray.setContextMenu(tray_menu)
    tray.setToolTip("奶油：双击我试试")
    tray.show()

    pet.show()
    pet.raise_()
    # 开场白：每次启动随机播报一条语录（data/quotes.json 可自己编辑）
    quote = quotes.random_quote(QUOTES_FILE)
    pet.say(quote, quotes.quote_ms(quote))
    pet._spawn_hearts(1)

    if "--smoke" in sys.argv:  # 自检：跑一小会儿，截图后自动退出
        def _smoke() -> None:
            pet.grab().save("smoke_pet.png")
            pet.bubble.grab().save("smoke_bubble.png")
            app.quit()

        QTimer.singleShot(1200, _smoke)

    app.aboutToQuit.connect(pet._save_all)
    sys.exit(app.exec())
