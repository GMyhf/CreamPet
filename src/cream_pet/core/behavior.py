"""轻量行为引擎：坐 / 趴 两姿势的节律 + 可注入随机源（便于测试）。

小猫不再满屏乱走，只做两件事：坐着、趴着（睁眼/闭眼睡觉）。
节奏全部由这个引擎给出（纯逻辑，不依赖 Qt；传固定种子的随机源即可复现）：

    坐着(眨眼) --sit_s()--> 趴下 --lie_awake_s()--> 闭眼睡觉 --sleep_s()--> 睁眼起身回坐

- sit_s()：坐着多久后起身去趴下（默认 35~80 秒）
- lie_awake_s()：趴下后睁着眼歇多久再闭眼（默认 4~9 秒）
- sleep_s()：闭眼睡多久自然醒（默认 45~120 秒）
- blink_delay_ms()：坐着时两次眨眼的间隔（默认 2.4~6.5 秒）

交互打断（点击叫醒、右键"让它睡觉"）后重新计时，节奏保持自然、不机械。
"""
from __future__ import annotations

import random

SIT = "sit"      # 坐着
LIE = "lie"      # 趴着

SIT_RANGE = (35.0, 80.0)          # 坐着 → 趴下（秒）
LIE_AWAKE_RANGE = (4.0, 9.0)      # 趴着睁眼 → 闭眼（秒）
SLEEP_RANGE = (45.0, 120.0)       # 睡着 → 自然醒（秒）
BLINK_RANGE_MS = (2400, 6500)     # 眨眼间隔（毫秒）
BLINK_HOLD_MS = 130               # 闭眼帧停留时长（毫秒）


class BehaviorEngine:
    def __init__(self, rng: random.Random | None = None):
        self._rng = rng or random.Random()

    def sit_s(self) -> float:
        """坐着多久后起身去趴下（秒）。"""
        return self._rng.uniform(*SIT_RANGE)

    def lie_awake_s(self) -> float:
        """趴下后睁着眼歇多久再闭眼（秒）。"""
        return self._rng.uniform(*LIE_AWAKE_RANGE)

    def sleep_s(self) -> float:
        """闭眼睡多久自然醒（秒）。"""
        return self._rng.uniform(*SLEEP_RANGE)

    def blink_delay_ms(self) -> int:
        """坐着时两次眨眼之间的间隔（毫秒）。"""
        return self._rng.randint(*BLINK_RANGE_MS)
