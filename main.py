"""开发与运行入口：python main.py（自动把 src 加入模块搜索路径）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from cream_pet.app import main

if __name__ == "__main__":
    main()
