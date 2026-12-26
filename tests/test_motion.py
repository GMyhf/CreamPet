"""运动学测试：下落、落地、撞击强度、抛掷抛物线、屏幕边缘反弹与边界约束。"""
import pytest

from cream_pet.core.motion import (
    EDGE_TOLERANCE,
    GRAVITY,
    MAX_DT,
    MIN_BOUNCE_SPEED,
    WALL_BOUNCE,
    clamp_x,
    step_fall,
    step_throw,
)


def _fly(
    x: float,
    y: float,
    vx: float,
    vy: float,
    floor_y: float = 600.0,
    x_min: float = 0.0,
    x_max: float = 1000.0,
    y_min: float = 0.0,
    dt: float = 0.016,
    max_steps: int = 2000,
):
    """连续推进 step_throw 直到落地。

    返回 (轨迹, 落地那步的返回值)；轨迹是每步之后的 (x, y, vx, vy)，起点在最前。
    """
    track = [(x, y, vx, vy)]
    for _ in range(max_steps):
        res = step_throw(x, y, vx, vy, floor_y, x_min, x_max, y_min, dt)
        x, y, vx, vy, landed, _impact = res
        track.append((x, y, vx, vy))
        if landed:
            return track, res
    raise AssertionError("max_steps 内没有落地")


def test_fall_lands_exactly_on_floor():
    y, vy, floor = 0.0, 0.0, 100.0
    landed = False
    impact = 0.0
    for _ in range(600):
        y, vy, landed, impact = step_fall(y, vy, floor, 0.033)
        if landed:
            break
    assert landed
    assert y == floor
    assert vy == 0.0
    assert 0.0 < impact <= 1.0


def test_fall_from_higher_has_stronger_impact():
    def impact_from(start_y: float) -> float:
        y, vy = start_y, 0.0
        while True:
            y, vy, landed, impact = step_fall(y, vy, 300.0, 0.033)
            if landed:
                return impact

    assert impact_from(50.0) > impact_from(250.0)


def test_dt_is_clamped():
    _, vy, _, _ = step_fall(0.0, 0.0, 10_000.0, 10.0)  # dt 超大 → 按 MAX_DT 处理
    assert vy == pytest.approx(GRAVITY * MAX_DT)


def test_clamp_x_keeps_window_on_screen():
    assert clamp_x(-100, 210, 0, 1920) == -EDGE_TOLERANCE
    assert clamp_x(5000, 210, 0, 1920) == 1920 - 210 + EDGE_TOLERANCE
    assert clamp_x(500, 210, 0, 1920) == 500


# ---------- 抛掷：抛物线飞行 + 屏幕边缘反弹 ----------


def test_throw_without_horizontal_speed_equals_free_fall():
    """没有水平初速度时，抛掷飞行应与原来的自由下落逐帧一致（竖直落地）。"""
    x0, y0, floor, dt = 300.0, 100.0, 600.0, 0.016
    track, (fx, fy, fvx, fvy, landed, impact) = _fly(
        x0, y0, 0.0, 0.0, floor_y=floor, x_min=0.0, x_max=1000.0, dt=dt
    )
    assert landed and fy == floor and fvx == 0.0 and fvy == 0.0
    assert all(p[0] == x0 for p in track)  # 水平方向一动不动
    # 与 step_fall 的自由下落逐帧对比：每一步的 y 和最终撞击强度都一致
    y, vy = y0, 0.0
    ys = []
    while True:
        y, vy, landed2, impact2 = step_fall(y, vy, floor, dt)
        ys.append(y)
        if landed2:
            break
    assert [p[1] for p in track[1:]] == pytest.approx(ys)
    assert impact == pytest.approx(impact2)


def test_throw_trajectory_is_parabola_with_constant_horizontal_speed():
    x0, y0, vx, vy0, dt = 100.0, 100.0, 400.0, -500.0, 0.016
    track, (fx, fy, fvx, fvy, landed, impact) = _fly(
        x0, y0, vx, vy0, floor_y=600.0, x_min=0.0, x_max=100000.0, dt=dt
    )
    assert landed and fy == 600.0 and fvx == 0.0 and fvy == 0.0
    steps = len(track) - 1
    # 水平匀速：每步前进 vx·dt，直到落地
    assert track[-1][0] == pytest.approx(x0 + vx * dt * steps)
    # 竖直：先减速上升、再加速下落——y 先变小后变大（抛物线）
    ys = [p[1] for p in track]
    top = ys.index(min(ys))
    assert 0 < top < steps
    assert ys[1] < ys[0] and ys[top + 1] > ys[top]
    # 过最高点后、落地前的每一步下落距离越来越大（重力加速；最后一步被 floor 截断不算）
    deltas = [ys[i] - ys[i - 1] for i in range(top + 2, len(ys) - 1)]
    assert len(deltas) >= 5
    assert all(b > a > 0 for a, b in zip(deltas, deltas[1:]))
    # 未落地前的竖直速度每步恰好增加 g·dt
    for k in range(1, 6):
        assert track[k][3] == pytest.approx(vy0 + GRAVITY * dt * k)


def test_throw_bounces_off_right_wall_and_keeps_inside_bounds():
    x_max = 500.0
    track, (fx, fy, fvx, fvy, landed, impact) = _fly(
        100.0, 100.0, 1200.0, -100.0,
        floor_y=600.0, x_min=0.0, x_max=x_max, dt=0.016,
    )
    assert landed and fy == 600.0
    assert max(p[0] for p in track) == x_max  # 撞墙时贴住边界，不越界
    # 找到第一次撞右墙的那一步
    hit = next(
        i for i in range(1, len(track))
        if track[i][0] == x_max and track[i][2] < 0
    )
    assert track[hit][2] == pytest.approx(-1200.0 * WALL_BOUNCE)
    assert track[hit + 1][0] < track[hit][0]  # 反弹后往回飞（向左）
    assert track[hit + 1][0] == pytest.approx(x_max - 1200.0 * WALL_BOUNCE * 0.016)
    assert 0.0 <= fx <= x_max


def test_throw_bounces_off_left_wall():
    track, (fx, fy, fvx, fvy, landed, impact) = _fly(
        100.0, 100.0, -900.0, -100.0,
        floor_y=600.0, x_min=0.0, x_max=1000.0, dt=0.016,
    )
    assert landed and fy == 600.0
    assert min(p[0] for p in track) == 0.0  # 贴住左缘，不越界
    hit = next(
        i for i in range(1, len(track))
        if track[i][0] == 0.0 and track[i][2] > 0
    )
    assert track[hit][2] == pytest.approx(900.0 * WALL_BOUNCE)
    assert track[hit + 1][0] > 0.0  # 反弹后向右飞
    assert 0.0 <= fx <= 1000.0


def test_throw_bounces_off_ceiling_then_falls_to_floor():
    track, (fx, fy, fvx, fvy, landed, impact) = _fly(
        300.0, 20.0, 0.0, -900.0,
        floor_y=600.0, x_min=0.0, x_max=1000.0, y_min=0.0, dt=0.016,
    )
    assert landed and fy == 600.0 and impact > 0.0
    assert min(p[1] for p in track) == 0.0  # 撞到顶边时贴住 y_min，不飞出屏幕
    hit = next(i for i in range(1, len(track)) if track[i][1] == 0.0)
    vy_before = track[hit - 1][3] + GRAVITY * 0.016  # 撞顶边那一瞬的向上速度
    assert vy_before < 0.0
    assert track[hit][3] == pytest.approx(-vy_before * WALL_BOUNCE)  # 反弹为向下
    assert track[hit + 1][1] > 0.0


def test_throw_slow_wall_hit_stops_horizontal_speed():
    # 100 px/s 撞墙 → 反弹后 65 px/s < MIN_BOUNCE_SPEED，直接停住水平速度、贴墙下落
    assert 100.0 * WALL_BOUNCE < MIN_BOUNCE_SPEED
    track, (fx, fy, fvx, fvy, landed, impact) = _fly(
        450.0, 100.0, 100.0, 0.0,
        floor_y=600.0, x_min=0.0, x_max=500.0, dt=0.016,
    )
    assert landed and fy == 600.0
    hit = next(i for i in range(1, len(track)) if track[i][0] == 500.0)
    assert track[hit][2] == 0.0  # 水平速度归零，不再来回弹
    assert all(p[0] == 500.0 and p[2] == 0.0 for p in track[hit:])
    assert fx == 500.0


def test_throw_lands_and_impact_grows_with_downward_speed():
    _, a = _fly(300.0, 100.0, 0.0, 0.0, floor_y=600.0)
    _, b = _fly(300.0, 100.0, 0.0, 800.0, floor_y=600.0)
    assert 0.0 < a[5] < b[5] <= 1.0
    assert a[4] and b[4]
    assert a[2] == a[3] == b[2] == b[3] == 0.0  # 落地后水平/竖直速度都归零


def test_throw_dt_is_clamped():
    _, _, _, vy, _, _ = step_throw(
        0.0, 0.0, 0.0, 0.0, 10_000.0, -1e9, 1e9, -1e9, 10.0
    )
    assert vy == pytest.approx(GRAVITY * MAX_DT)


def test_throw_released_off_edge_is_clamped_back_on_screen():
    # 窗口被拖出屏幕左缘后松手（没有水平速度）：第一步就贴回边界，不往屏幕外飞
    x, y, vx, vy, landed, _ = step_throw(
        -50.0, 100.0, 0.0, 0.0, 600.0, 0.0, 500.0, 0.0, 0.016
    )
    assert x == 0.0 and vx == 0.0 and not landed
    # 已经低于地面才松手：第一步就落地，y 精确停在 floor
    x, y, vx, vy, landed, impact = step_throw(
        10.0, 650.0, 0.0, 0.0, 600.0, 0.0, 500.0, 0.0, 0.016
    )
    assert landed and y == 600.0 and impact > 0.0 and vx == vy == 0.0
