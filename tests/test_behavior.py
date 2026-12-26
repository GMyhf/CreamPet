"""行为引擎测试：两姿势节律（坐→趴→睡→醒）的确定性、范围与合理性。"""
import random

from cream_pet.core.behavior import (
    BLINK_HOLD_MS,
    BLINK_RANGE_MS,
    LIE,
    LIE_AWAKE_RANGE,
    SIT,
    SIT_RANGE,
    SLEEP_RANGE,
    BehaviorEngine,
)


def test_pose_constants():
    assert SIT == "sit"
    assert LIE == "lie"


def test_deterministic_with_seed():
    a = BehaviorEngine(random.Random(7))
    b = BehaviorEngine(random.Random(7))
    for _ in range(8):
        assert a.sit_s() == b.sit_s()
        assert a.lie_awake_s() == b.lie_awake_s()
        assert a.sleep_s() == b.sleep_s()
        assert a.blink_delay_ms() == b.blink_delay_ms()


def test_durations_within_ranges():
    engine = BehaviorEngine(random.Random(3))
    for _ in range(500):
        assert SIT_RANGE[0] <= engine.sit_s() <= SIT_RANGE[1]
        assert LIE_AWAKE_RANGE[0] <= engine.lie_awake_s() <= LIE_AWAKE_RANGE[1]
        assert SLEEP_RANGE[0] <= engine.sleep_s() <= SLEEP_RANGE[1]


def test_ranges_are_sensible():
    # 趴下后先睁眼歇几秒再睡；睡着的时间远长于醒着趴着的时间
    assert 1.0 <= LIE_AWAKE_RANGE[0] <= LIE_AWAKE_RANGE[1] <= 20.0
    assert SLEEP_RANGE[0] > LIE_AWAKE_RANGE[1]
    # 坐着至少半分钟以上才去趴下，不会频繁起身趴下
    assert SIT_RANGE[0] >= 20.0
    assert SIT_RANGE[1] <= 180.0
    # 眨眼停留很短，不会看起来像闭眼睡觉
    assert 40 <= BLINK_HOLD_MS <= 300
    assert BLINK_RANGE_MS[0] >= 1000


def test_blink_delay_integer_and_varied():
    engine = BehaviorEngine(random.Random(11))
    draws = [engine.blink_delay_ms() for _ in range(100)]
    assert all(isinstance(d, int) for d in draws)
    assert all(BLINK_RANGE_MS[0] <= d <= BLINK_RANGE_MS[1] for d in draws)
    assert len(set(draws)) > 10  # 间隔有变化，不是固定值


def test_variation_not_constant():
    engine = BehaviorEngine(random.Random(123))
    sits = [engine.sit_s() for _ in range(50)]
    sleeps = [engine.sleep_s() for _ in range(50)]
    assert max(sits) - min(sits) > 5.0
    assert max(sleeps) - min(sleeps) > 5.0
