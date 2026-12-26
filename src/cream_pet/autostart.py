"""Windows 开机自启动：写当前用户的 Run 注册表项（无需管理员权限）。

路径：HKEY_CURRENT_USER\\Software\\Microsoft\\Windows\\CurrentVersion\\Run
值：  CreamPet = "<pythonw.exe 完整路径>" "<仓库中 main.py 的完整路径>"

用 pythonw 启动可以避免开机时弹出黑色控制台窗口。
非 Windows 平台（或注册表不可写）时所有函数安全地返回 False。
"""
from __future__ import annotations

import sys
from pathlib import Path

from .paths import REPO_ROOT

APP_NAME = "CreamPet"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _pythonw() -> str:
    """优先使用 pythonw.exe（无控制台窗口）；找不到就退回当前解释器。"""
    exe = Path(sys.executable)
    if exe.name.lower() == "python.exe":
        cand = exe.with_name("pythonw.exe")
        if cand.exists():
            return str(cand)
    return str(exe)


def _command() -> str:
    return f'"{_pythonw()}" "{REPO_ROOT / "main.py"}"'


def is_enabled() -> bool:
    """注册表里的启动项是否正好指向本仓库的 CreamPet。"""
    try:
        import winreg
    except ImportError:  # 非 Windows
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, APP_NAME)
        return value == _command()
    except OSError:
        return False


def enable() -> bool:
    try:
        import winreg
    except ImportError:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, _command())
        return True
    except OSError:
        return False


def disable() -> bool:
    try:
        import winreg
    except ImportError:
        return False
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            winreg.DeleteValue(key, APP_NAME)
        return True
    except FileNotFoundError:
        return True  # 本来就没有，视为成功
    except OSError:
        return False
