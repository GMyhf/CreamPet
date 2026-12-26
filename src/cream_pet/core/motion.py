"""纯函数运动学：重力下落、拖拽抛掷（抛物线 + 屏幕边缘反弹）与边界约束。

不依赖 Qt，方便单元测试；界面的每帧更新只负责把返回值写回窗口坐标。
"""
from __future__ import annotations

GRAVITY = 2400.0      # 像素/秒²
MAX_DT = 0.05         # 单帧步长上限（防止卡顿后一帧穿模）
MAX_IMPACT = 2800.0   # 撞击速度归一化上限（像素/秒）
EDGE_TOLERANCE = 8.0  # 屏幕左右边缘的容差（窗口可以探出屏幕这么多像素）

# 抛掷飞行撞到屏幕左右边缘 / 顶边后的反弹：法向速度反向并保留这个比例。
# 剩得太慢就不再弹（贴着墙滑落 / 落到顶边后自然下坠），避免无穷次微小反弹。
WALL_BOUNCE = 0.65
MIN_BOUNCE_SPEED = 90.0


def step_fall(
    y: float, vy: float, floor_y: float, dt: float
) -> tuple[float, float, bool, float]:
    """推进一帧自由下落（竖直方向，无水平速度）。

    返回 (新 y, 新垂直速度, 是否落地, 撞击强度 0~1)。
    落地时 y 精确停在 floor_y，速度归零，并给出撞击强度供压扁动画使用。
    """
    dt = min(max(dt, 0.008), MAX_DT)
    vy += GRAVITY * dt
    y += vy * dt
    if y >= floor_y:
        impact = min(1.0, vy / MAX_IMPACT)
        return floor_y, 0.0, True, impact
    return y, vy, False, 0.0


def clamp_x(x: float, width: float, screen_left: float, screen_right: float) -> float:
    """把窗口左上角 x 约束在屏幕可见范围内（留 EDGE_TOLERANCE 容差）。"""
    return max(
        screen_left - EDGE_TOLERANCE,
        min(x, screen_right - width + EDGE_TOLERANCE),
    )


def step_throw(
    x: float,
    y: float,
    vx: float,
    vy: float,
    floor_y: float,
    x_min: float,
    x_max: float,
    y_min: float,
    dt: float,
) -> tuple[float, float, float, float, bool, float]:
    """推进一帧抛掷飞行：重力抛物线 + 屏幕边缘反弹，直到落地。

    坐标是"窗口左上角"（浮点像素），y 向下为正：
        x, y    窗口左上角当前位置
        vx, vy  当前速度（像素/秒）
        floor_y 落地时窗口左上角的 y（贴地）
        x_min   窗口左上角允许的最小 x（屏幕左缘 − EDGE_TOLERANCE）
        x_max   窗口左上角允许的最大 x（屏幕右缘 − 窗宽 + EDGE_TOLERANCE）
        y_min   窗口左上角允许的最小 y（屏幕顶缘）
        dt      本帧时长（与 step_fall 一样钳在 [0.008, MAX_DT]）
    返回 (新 x, 新 y, 新 vx, 新 vy, 是否落地, 撞击强度 0~1)。

    规则：
        - 水平方向匀速：x += vx·dt；撞到左/右边缘就贴回边界，法向速度反向并乘
          WALL_BOUNCE，反弹后太慢（< MIN_BOUNCE_SPEED）就把 vx 归零；
        - 竖直方向重力加速：vy += g·dt，y += vy·dt；向上撞到顶边时贴回 y_min，
          vy 改向下并乘 WALL_BOUNCE（太慢则只归零，靠重力接着下落）；
        - y 到达 floor_y 即落地（落地不再弹跳）：x 钳回 [x_min, x_max]，
          vx/vy 归零，并给出撞击强度 impact = min(1, 落地速度 / MAX_IMPACT)。
    """
    dt = min(max(dt, 0.008), MAX_DT)
    vx = float(vx)
    vy = float(vy)

    # ---- 水平：匀速 + 左右边缘反弹 ----
    x += vx * dt
    if x < x_min:
        x = x_min
        vx = -vx * WALL_BOUNCE
        if abs(vx) < MIN_BOUNCE_SPEED:
            vx = 0.0
    elif x > x_max:
        x = x_max
        vx = -vx * WALL_BOUNCE
        if abs(vx) < MIN_BOUNCE_SPEED:
            vx = 0.0

    # ---- 竖直：重力加速 + 顶边反弹 / 底边落地 ----
    vy += GRAVITY * dt
    y += vy * dt
    if y < y_min:
        y = y_min
        if vy < 0.0:  # 只有在向上飞的时候撞到顶边才反弹
            vy = -vy * WALL_BOUNCE
            if vy < MIN_BOUNCE_SPEED:
                vy = 0.0
    if y >= floor_y:
        impact = min(1.0, vy / MAX_IMPACT)
        return max(x_min, min(x, x_max)), floor_y, 0.0, 0.0, True, impact
    return x, y, vx, vy, False, 0.0
