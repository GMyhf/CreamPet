"""把 src 加入模块搜索路径，让测试能直接 import cream_pet。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
