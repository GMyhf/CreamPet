"""两状态 + 逐帧过渡 + 表情 + 拖拽抛掷 + 缩放 + 提醒强度 自检脚本。

用法：python tools/diag_states.py
流程：坐姿 → 强制趴下过渡（逐帧截图）→ 放松脸检查 → 闭眼睡觉 → 叫醒起身过渡（逐帧截图）
      → 摸摸=开心、高处摔落=哭哭(头部大小与普通脸一致)、轻放不哭、趴着被摔爬起来哭
      → 拖拽抛掷（甩动速度估计 / 鼠标事件链 / 抛物线 + 左右缘、顶边反弹 / 撞击哭哭）
      → 提醒强度（气泡大小 / 连说遍数 / 对话框）→ 缩放 1.5x / 0.7x。
校验点：帧序列组成（预备拍 + 9 张手绘中间帧 + 落定拍 = 11 帧）、起身=趴下帧倒序复用、
        逐帧播放顺序、整段过渡时长（趴下 2.02s / 睡醒起身 2.10s / 醒着起身 1.76s）、
        趴下 11 帧高度单调递减、起身 11 帧高度单调递增（不忽大忽小）、
        趴下逐帧宽度平滑（相邻手绘帧变化 ≤ 8%）、
        帧间补间（blends 配置 + 过渡中实际渲染出混合帧 + 预乘相加不发灰）、
        瞳孔对齐（每张贴图都有对齐比例，基础窗口宽度容得下平移后的贴图）、
        入睡瞬间呼吸包络为 0 再缓慢渐入、
        表情契约（趴着清醒=放松帧、摸摸=开心帧、重摔=哭哭帧、轻放不哭、表情到时自动恢复）、
        哭哭脸头部大小契约（头部各行宽度与普通睁眼帧相差 ≤ 5%，不再"头大一圈"）、
        拖拽抛掷契约（最后 0.1s 鼠标轨迹 → 初速度、停住/慢速不算甩、超速限幅、
        鼠标按下-拖动-松手事件链真的把猫甩进飞行、抛物线飞行、左右缘/顶边按 WALL_BOUNCE
        反弹且全程不出屏、飞行中身体顺水平速度倾斜、重摔照常哭哭、贴地轻放不飞）、
        提醒强度契约（强度 3 气泡比强度 1 大、连说 3 遍且感叹号递增、爱心更多、
        普通说话打断连播、添加/管理对话框正确读写强度）。
输出：临时目录 creampet_diag/ 下的帧截图 + 控制台状态日志与 PASS/FAIL 结论。
"""
import math
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication

from cream_pet.core.motion import EDGE_TOLERANCE, GRAVITY, WALL_BOUNCE
from cream_pet.core.reminder_style import NORMAL_STYLE, STYLES
from cream_pet.core.scheduler import REPEAT_INTERVAL, ReminderScheduler
from cream_pet.ui.dialogs import AddReminderDialog, ManageRemindersDialog
from cream_pet.ui.pet_window import (
    CRY_HOLD,
    CRY_IMPACT,
    DOWN_DWELL,
    FLOOR_MARGIN,
    HAPPY_HOLD,
    POSE_FILES,
    THROW_MAX_SPEED,
    TRANS_FILES,
    UP_AWAKE_DWELL,
    UP_SLEEP_DWELL,
    Pet,
    load_align,
)

OUT = Path(tempfile.gettempdir()) / "creampet_diag"
OUT.mkdir(exist_ok=True)

app = QApplication(sys.argv)
pet = Pet()
pet.show()
app.processEvents()
orig_scale = pet._scale          # 用户持久化的缩放值：测试前统一归一到 1.0，结束后还原
if abs(orig_scale - 1.0) > 1e-6:
    pet._set_scale(1.0)
    app.processEvents()

log: list[str] = []
checks: dict[str, bool] = {}
seen: list[tuple[str, int]] = []      # 过渡中依次出现过的 (方向, 帧序号)
last_key = [None]
seq = [0]
phase = ["init"]
started_trans = {"down": False, "up": False}
blend_seen = {"down": False, "up": False}   # 过渡中是否实际渲染出补间混合帧
pending_snap = [None]                 # 待拍的"补间结束后"代表帧
mix_key = [None]                      # 已拍过补间中段混合帧的 (dir, i)
t_down0 = [0.0]                       # 趴下过渡开始的时刻（perf_counter）
t_up0 = [0.0]                         # 起身过渡开始的时刻
down_elapsed = [0.0]                  # 趴下过渡实测总时长
up_elapsed = [0.0]                    # 起身过渡实测总时长


def snap(tag: str) -> None:
    pet.grab().save(str(OUT / f"{tag}.png"))


def snap_bubble(tag: str) -> None:
    pet.bubble.grab().save(str(OUT / f"{tag}.png"))


def head_span(pix, y: int) -> int:
    """某一行不透明像素（alpha≥128）从最左到最右的宽度，用来量头部大小。"""
    img = pix.toImage()
    xs = [x for x in range(img.width()) if img.pixelColor(x, y).alpha() >= 128]
    return (max(xs) - min(xs) + 1) if xs else 0


def sample() -> None:
    cur = None
    if pet.state == "trans" and pet._trans is not None:
        cur = (pet._trans["dir"], pet._trans["i"])
        if cur != last_key[0]:
            seen.append(cur)
            seq[0] += 1
            pending_snap[0] = f"{seq[0]:02d}_{cur[0]}_{cur[1]}"
            log.append(
                f"frame #{seq[0]:02d}  dir={cur[0]:4s} i={cur[1]}  "
                f"state={pet.state:5s} pose={pet.pose:3s} asleep={int(pet._asleep)}"
            )
    if cur is not None:
        started_trans[cur[0]] = True
        bl = pet._current_blend()
        if bl is not None and 0.0 <= bl[1] <= 1.0:
            blend_seen[cur[0]] = True
            # 补间中段（u≈0.3~0.7）另存一张混合帧，作为"确实在做交叉淡入"的截图证据
            if 0.3 <= bl[1] <= 0.7 and mix_key[0] != cur:
                snap(f"{seq[0]:02d}_{cur[0]}_{cur[1]}_mix")
                mix_key[0] = cur
        if pending_snap[0] is not None and (bl is None or cur != last_key[0]):
            snap(pending_snap[0])
            pending_snap[0] = None
    last_key[0] = cur


def step() -> None:
    """30ms 轮询推进流程。"""
    if phase[0] == "init":
        log.append(f"start: state={pet.state} pose={pet.pose} scale={pet._scale}")
        log.append(f"window: base={pet._base_w}x{pet._base_h} now={pet._w}x{pet._h}")
        snap("00_sit")
        checks["初始为坐姿且空闲"] = pet.state == "idle" and pet.pose == "sit"

        # 起身与趴下共用同一组 9 张手绘帧（倒序），两个方向尺寸/构图天生一致
        checks["起身复用趴下 9 帧倒序(两方向同一套图)"] = (
            len(pet.trans["down"]) == 9
            and len(pet.trans["up"]) == 9
            and pet.trans["up"] == list(reversed(pet.trans["down"]))
            and TRANS_FILES["up"] == list(reversed(TRANS_FILES["down"]))
        )
        # 瞳孔对齐：每张贴图都登记了对齐比例，基础窗口宽度容得下平移后的所有帧
        align = load_align()
        al_pix = [p for pair in pet.pix.values() for p in pair]
        al_pix += list(pet.mood_pix.values()) + pet.trans["down"] + pet.trans["up"]
        a_names = [POSE_FILES["sit"][0], POSE_FILES["sit"][1], POSE_FILES["lie"][0],
                   POSE_FILES["lie"][1]] + TRANS_FILES["down"]
        checks["瞳孔对齐：每张贴图都已标定对齐比例"] = (
            all(0.05 < abs(align.get(n, 0.0)) < 0.4 for n in a_names)
            and all(abs(pet._align.get(id(p), 0.0)) > 0.0 for p in al_pix)
        )
        extents = [
            (0.5 + abs(pet._align.get(id(p), 0.0))) * p.deviceIndependentSize().width()
            for p in al_pix
        ]
        checks["瞳孔对齐：基础窗口宽度容得下平移后的贴图"] = (
            max(extents) <= pet._base_w / 2.0 + 1e-6
            and max(extents) > pet._base_w / 2.0 - 2.0  # 基础宽度正是按最宽的那张贴图定的
        )

        pet._begin_transition("down")
        tr = pet._trans
        checks["趴下帧序列=坐姿预备拍+9张手绘+趴姿落定拍"] = (
            tr is not None
            and len(tr["frames"]) == 11
            and tr["frames"][0] is pet.pix["sit"][0]
            and tr["frames"][1:10] == pet.trans["down"]
            and tr["frames"][10] is pet.pix["lie"][0]
            and len(tr["dwells"]) == 11
        )
        checks["趴下停留时长慢起快中慢收(首>中,尾>中)"] = (
            tr["dwells"][0] > tr["dwells"][6]
            and tr["dwells"][-1] > tr["dwells"][6]
            and tr["dwells"][-1] > tr["dwells"][0]
        )
        # 大小一致性回归：坐姿 420 → 408 → 397 → 386 → 374 → 363 → 354 → 347 → 336
        # → 325 → 趴姿 316，一路单调矮下去，不回头、不忽大忽小
        down_heights = (
            [pet.pix["sit"][0].height()]
            + [p.height() for p in pet.trans["down"]]
            + [pet.pix["lie"][0].height()]
        )
        log.append(f"down heights: {down_heights}")
        checks["趴下逐帧高度单调递减(不忽大忽小)"] = all(
            a > b for a, b in zip(down_heights, down_heights[1:])
        )
        # 起身 = 同一串帧倒序播放：高度 316 → 325 → … → 408 → 420 单调递增
        up_heights = list(reversed(down_heights))
        log.append(f"up heights:   {up_heights}")
        checks["起身(倒序)逐帧高度单调递增"] = all(
            a < b for a, b in zip(up_heights, up_heights[1:])
        )
        # 宽度也不能"宽—窄—宽"回弹：相邻手绘帧宽度变化不超过 8%
        # （坐姿 306 是竖直坐姿，迈爪后自然铺开到 376，这一段不算回弹）
        down_widths = (
            [pet.pix["sit"][0].width()]
            + [p.width() for p in pet.trans["down"]]
            + [pet.pix["lie"][0].width()]
        )
        log.append(f"down widths:  {down_widths}")
        w_jumps = [abs(b - a) / a for a, b in zip(down_widths[1:], down_widths[2:])]
        log.append("width jumps(%): " + ", ".join(f"{j * 100:.1f}" for j in w_jumps))
        checks["趴下逐帧宽度平滑(相邻手绘帧变化≤8%)"] = max(w_jumps) <= 0.08
        checks["趴下帧间补间：10 段交叉淡入，均不超过所在帧停留"] = (
            tr is not None
            and len(tr["blends"]) == 11
            and tr["blends"][0] == 0.0
            and tr["from"] is pet.pix["sit"][0]
            and all(0.0 <= b <= d for b, d in zip(tr["blends"], tr["dwells"]))
            and sum(1 for b in tr["blends"] if b > 0.05) == 10
        )
        # 补间必须"预乘相加"而不是普通叠加：u=0.5 时两帧重叠处 alpha 应 ≈255；
        # 旧版 SourceOver 先后画两张半透明图，重叠处 alpha 只有 0.75×255≈191（发灰闪烁）
        mix = pet._render_blend(tr["frames"][1], tr["frames"][2], 0.5, 1.0, 1.0)
        opaque = nonzero = 0
        for yy in range(int(mix.height() * 0.25), int(mix.height() * 0.95), 2):
            for xx in range(int(mix.width() * 0.25), int(mix.width() * 0.95), 2):
                a = mix.pixelColor(xx, yy).alpha()
                if a > 0:
                    nonzero += 1
                if a >= 250:
                    opaque += 1
        log.append(
            f"blend u=0.5: opaque(alpha>=250)={opaque} nonzero={nonzero} "
            f"buf={mix.width()}x{mix.height()} dpr={mix.devicePixelRatio():.2f}"
        )
        checks["补间用预乘相加合成(重叠处 alpha≈255,不发灰)"] = opaque > 2000

        t_down0[0] = time.perf_counter()
        phase[0] = "down"
    elif phase[0] == "down":
        if started_trans["down"] and pet.state != "trans":
            down_elapsed[0] = time.perf_counter() - t_down0[0]
            log.append(f"after down: state={pet.state} pose={pet.pose} asleep={int(pet._asleep)} "
                       f"elapsed={down_elapsed[0]:.2f}s")
            checks["趴下过渡结束进入趴姿"] = pet.pose == "lie" and pet.state == "idle"
            checks["趴下后先是清醒放松脸(未睡,不急着闭眼)"] = not pet._asleep
            checks["趴着清醒时=放松表情帧(prone_relaxed)"] = (
                pet._current_pixmap() is pet.pix["lie"][0]
                and POSE_FILES["lie"][0] == "cat_prone_relaxed.png"
            )
            snap("10_lie_open")
            # 把"睁眼歇一会儿再闭眼"的计划立刻执行掉（正常由 4~9s 定时器触发）
            pet.decide_timer.stop()
            pet._on_plan()
            checks["闭眼计划生效进入睡眠"] = pet._asleep
            checks["闭眼帧=趴姿闭眼贴图"] = pet._current_pixmap() is pet.pix["lie"][1]
            # 入睡瞬间：呼吸包络必须从 0、相位从 0 开始（sin(0)=0），之后的起伏靠包络渐入
            checks["入睡瞬间呼吸包络=0 且相位归零(不突然拱背)"] = (
                pet._breath == 0.0 and pet._breath_t == 0.0
            )
            pet._step_breath(0.1)
            checks["呼吸幅度缓慢渐入(0.1s 仅约 11%)"] = 0.0 < pet._breath <= 0.15
            snap("11_lie_asleep")
            pet._wake_up(announce=False)
            tr = pet._trans
            checks["起身帧序列=睁眼清醒拍+9张手绘(倒序)+坐姿落定拍"] = (
                pet.state == "trans" and tr is not None
                and len(tr["frames"]) == 11
                and tr["frames"][0] is pet.pix["lie"][0]
                and tr["frames"][1:10] == pet.trans["up"]
                and tr["frames"][1:10] == list(reversed(pet.trans["down"]))
                and tr["frames"][10] is pet.pix["sit"][0]
                and len(tr["dwells"]) == 11
            )
            checks["起身帧间补间：首段从闭眼淡入睁眼、均不超过所在帧停留"] = (
                tr is not None
                and len(tr["blends"]) == 11
                and tr["from"] is pet.pix["lie"][1]
                and tr["blends"][0] > 0.0
                and all(0.0 < b <= d for b, d in zip(tr["blends"], tr["dwells"]))
            )
            t_up0[0] = time.perf_counter()
            phase[0] = "up"
    elif phase[0] == "up":
        if started_trans["up"] and pet.state != "trans":
            up_elapsed[0] = time.perf_counter() - t_up0[0]
            log.append(f"after up: state={pet.state} pose={pet.pose} asleep={int(pet._asleep)} "
                       f"elapsed={up_elapsed[0]:.2f}s")
            checks["醒来过渡结束回到坐姿"] = pet.pose == "sit" and pet.state == "idle"
            checks["醒来后眼睛睁开"] = not pet._asleep and not pet._blinking
            snap("20_sit_again")

            down_frames = [i for d, i in seen if d == "down"]
            up_frames = [i for d, i in seen if d == "up"]
            checks["趴下过程逐帧播放 11 帧(预备+9过渡+落定)"] = down_frames == list(range(11))
            checks["起身过程逐帧播放 11 帧(睁眼+9过渡+落定)"] = up_frames == list(range(11))
            # 先校验配置表本身：趴下 2.02s、睡醒起身 2.10s、醒着起身 1.76s
            log.append(
                f"dwell sums: down={sum(DOWN_DWELL):.2f}s "
                f"up_sleep={sum(UP_SLEEP_DWELL):.2f}s up_awake={sum(UP_AWAKE_DWELL):.2f}s"
            )
            checks["过渡时长配置：趴下 2.02s / 睡醒起身 2.10s / 醒着起身 1.76s"] = (
                abs(sum(DOWN_DWELL) - 2.02) < 1e-6
                and abs(sum(UP_SLEEP_DWELL) - 2.10) < 1e-6
                and abs(sum(UP_AWAKE_DWELL) - 1.76) < 1e-6
            )
            # 再看实测墙钟：本脚本在过渡中还要 pet.grab()+存 PNG（每次几十毫秒，和 _tick
            # 共用同一事件循环），_tick 的 dt 上限 0.05s 会把采样卡顿折算掉一点，
            # 所以实测只会比配置略长；上限给 +0.9s 采样余量，下限按配置的 0.8 倍卡。
            checks["趴下过渡总时长约 2.02 秒"] = (
                0.8 * sum(DOWN_DWELL) <= down_elapsed[0] <= sum(DOWN_DWELL) + 0.9
            )
            checks["起身过渡总时长约 2.10 秒"] = (
                0.8 * sum(UP_SLEEP_DWELL) <= up_elapsed[0] <= sum(UP_SLEEP_DWELL) + 0.9
            )
            checks["过渡中实际渲染了帧间补间(两段都出现混合帧)"] = (
                blend_seen["down"] and blend_seen["up"]
            )

            # ---- 表情 ----
            # 1) 摸摸头 → 开心脸（眯眼笑），并且有表情时不再眨眼
            pet._on_single_click()        # 坐姿空闲：走 _react() → 开心脸
            log.append(f"pat: mood={pet._mood} t={pet._mood_t:.2f}")
            checks["摸摸时=开心表情帧(sit_happy)"] = (
                pet._mood == "happy"
                and pet._current_pixmap() is pet.mood_pix["happy"]
                and pet._mood_t > 0.0
            )
            snap("21_sit_happy")
            pet._blinking = False
            pet._do_blink()
            pet.blink_timer.stop()
            checks["有表情时不眨眼(闭眼帧不盖表情)"] = not pet._blinking
            pet._step_mood(HAPPY_HOLD + 0.1)
            checks["开心表情到时自动恢复普通脸"] = (
                pet._mood is None and pet._current_pixmap() is pet.pix["sit"][0]
            )
            pet._hearts.clear()

            # 2) 从 300px 高处摔下（撞击强度约 0.43 > CRY_IMPACT）→ 哭哭脸
            pet._y = pet._floor_y() - 300
            pet._start_fall()
            for _ in range(400):
                if pet.state != "fall":
                    break
                pet._step_fall(0.02)
            log.append(
                f"drop 300px: state={pet.state} pose={pet.pose} mood={pet._mood} "
                f"t={pet._mood_t:.2f} y={pet._y:.0f}"
            )
            checks["从高处摔下来=哭哭表情帧(sit_cry)"] = (
                pet.state == "idle"
                and pet.pose == "sit"
                and pet._mood == "cry"
                and pet._current_pixmap() is pet.mood_pix["cry"]
                and pet._mood_t > 1.0
            )
            snap("22_sit_cry")

            # 哭哭脸头部大小回归：旧版哭哭帧的头比普通睁眼帧大一圈（y=140 行宽 279 vs 231，
            # 约 +21%），切回普通表情时肉眼可见"头忽大忽小"。现在管线里按瞳孔间距做了头部
            # 归一化，在头部中上段取三行量宽度，都应和普通睁眼帧相差 ≤ 5%。
            span_rows = [140, 160, 180]
            open_spans = [head_span(pet.pix["sit"][0], y) for y in span_rows]
            cry_spans = [head_span(pet.mood_pix["cry"], y) for y in span_rows]
            span_rel = [
                abs(c - o) / o for c, o in zip(cry_spans, open_spans)
            ]
            log.append(
                f"head spans @y={span_rows}: open={open_spans} cry={cry_spans} "
                f"rel={[f'{r * 100:.1f}%' for r in span_rel]}"
            )
            checks["哭哭脸头部大小与普通脸一致(头部各行宽度差≤5%)"] = max(span_rel) <= 0.05

            # 3) 轻轻放下（40px，撞击强度约 0.16 < CRY_IMPACT）→ 不哭
            pet._set_mood(None)
            pet._y = pet._floor_y() - 40
            pet._start_fall()
            for _ in range(400):
                if pet.state != "fall":
                    break
                pet._step_fall(0.02)
            log.append(f"drop 40px: state={pet.state} mood={pet._mood}")
            checks["小高度落地不哭(恢复普通脸)"] = (
                pet.state == "idle"
                and pet._mood is None
                and pet._current_pixmap() is pet.pix["sit"][0]
            )
            pet._hearts.clear()

            # 4) 趴着被摔：哭哭脸 + 自己爬起来（起身过渡的落定拍直接是哭哭脸）
            pet.pose = "lie"
            pet._asleep = False
            pet._y = pet._floor_y() - 300
            pet._start_fall()
            for _ in range(400):
                if pet.state != "fall":
                    break
                pet._step_fall(0.02)
            tr = pet._trans
            log.append(
                f"drop while lying: state={pet.state} mood={pet._mood} "
                f"dir={tr['dir'] if tr else None} frames={len(tr['frames']) if tr else 0}"
            )
            checks["趴着被摔：哭哭脸+自己爬起来(落定拍=哭哭)"] = (
                pet.state == "trans"
                and tr is not None
                and tr["dir"] == "up"
                and len(tr["frames"]) == 10
                and tr["frames"][:9] == pet.trans["up"]
                and tr["frames"][-1] is pet.mood_pix["cry"]
                and pet._mood == "cry"
            )
            pet._finish_transition()
            checks["爬起来坐稳后接着哭(哭哭脸仍在)"] = (
                pet.pose == "sit"
                and pet.state == "idle"
                and pet._current_pixmap() is pet.mood_pix["cry"]
            )
            pet._step_mood(CRY_HOLD + 0.1)
            checks["哭哭表情会到期恢复普通脸"] = (
                pet._mood is None and pet._current_pixmap() is pet.pix["sit"][0]
            )
            pet._hearts.clear()

            # ---- 拖拽抛掷 ----
            avail_t = pet._screen().availableGeometry()
            floor_t = pet._floor_y()
            x_lo = float(avail_t.left()) - EDGE_TOLERANCE
            x_hi = float(avail_t.right()) - pet._w + EDGE_TOLERANCE
            top_t = float(avail_t.top())
            x_mid = (x_lo + x_hi) / 2.0

            # 1) 甩动速度估计：取松手前最后约 0.1s 鼠标轨迹的首尾平均速度
            t0 = time.perf_counter()
            pet._drag_trail = [
                (t0 - 0.09, 200.0, 400.0),
                (t0 - 0.06, 254.0, 385.0),
                (t0 - 0.03, 308.0, 370.0),
                (t0, 362.0, 355.0),
            ]
            vx_e, vy_e = pet._release_velocity()
            t1 = time.perf_counter()
            pet._drag_trail = [
                (t1 - 0.30, 100.0, 400.0),
                (t1 - 0.18, 160.0, 390.0),
            ]
            vx_s, vy_s = pet._release_velocity()
            t2 = time.perf_counter()
            pet._drag_trail = [(t2 - 0.08, 100.0, 400.0), (t2, 105.0, 402.0)]
            vx_l, vy_l = pet._release_velocity()
            t3 = time.perf_counter()
            pet._drag_trail = [(t3 - 0.02, 100.0, 400.0), (t3, 700.0, 100.0)]
            vx_f, vy_f = pet._release_velocity()
            sp_f = math.hypot(vx_f, vy_f)
            log.append(
                f"release vel: flick=({vx_e:.0f},{vy_e:.0f}) still=({vx_s:.0f},{vy_s:.0f}) "
                f"slow=({vx_l:.0f},{vy_l:.0f}) fast=({vx_f:.0f},{vy_f:.0f}) |v|={sp_f:.0f}"
            )
            checks["松手速度估计：沿最后 0.1s 鼠标方向(右上甩→vx>0,vy<0)且数值正确"] = (
                abs(vx_e - 1800.0) < 30.0 and abs(vy_e + 500.0) < 30.0
            )
            checks["松手前停住/慢慢拖不算甩：速度归零"] = (
                vx_s == 0.0 and vy_s == 0.0 and vx_l == 0.0 and vy_l == 0.0
            )
            checks["超快甩动限幅到 THROW_MAX_SPEED 且方向不变"] = (
                abs(sp_f - THROW_MAX_SPEED) < 1e-6 and vx_f > 0.0 and vy_f < 0.0
            )
            pet._drag_trail.clear()

            # 2) 真实鼠标事件链：按下 → 拖着向右上甩 → 松手：应带着甩动初速度进入飞行
            pet._set_mood(None)
            pet._hearts.clear()
            pet.bubble.hide()
            pet.decide_timer.stop()
            pet._plan = None
            pet.pose = "sit"
            pet._asleep = False
            pet.state = "idle"
            pet._x = x_mid
            pet._y = floor_t
            pet._tilt = 0.0
            pet._apply_pos()
            app.processEvents()
            local_p = QPointF(pet._w / 2.0, pet._h * 0.80)
            gp0 = pet.pos() + QPoint(round(local_p.x()), round(local_p.y()))
            no_mod = Qt.KeyboardModifier.NoModifier
            btn_l = Qt.MouseButton.LeftButton
            btn_none = Qt.MouseButton.NoButton
            pet.mousePressEvent(
                QMouseEvent(
                    QEvent.Type.MouseButtonPress, local_p, QPointF(gp0), btn_l, btn_l, no_mod
                )
            )
            t_chain = time.perf_counter()
            steps_xy = [(0, 0), (30, -8), (60, -16), (90, -24), (120, -30)]
            loc = local_p
            g2 = QPointF(gp0)
            for k, (dx, dy) in enumerate(steps_xy):
                if k:
                    while time.perf_counter() - t_chain < k * 0.012:
                        time.sleep(0.001)
                loc = QPointF(local_p.x() + dx, local_p.y() + dy)
                g2 = QPointF(gp0.x() + dx, gp0.y() + dy)
                pet.mouseMoveEvent(
                    QMouseEvent(QEvent.Type.MouseMove, loc, g2, btn_none, btn_l, no_mod)
                )
            while time.perf_counter() - t_chain < 0.050:
                time.sleep(0.001)
            pet.mouseReleaseEvent(
                QMouseEvent(QEvent.Type.MouseButtonRelease, loc, g2, btn_l, btn_none, no_mod)
            )
            log.append(
                f"mouse chain release: state={pet.state} vx={pet._vx:.0f} vy={pet._vy:.0f} "
                f"pos=({pet._x:.0f},{pet._y:.0f}) floor={floor_t:.0f}"
            )
            checks["鼠标按下-拖动-松手：带着甩动初速度被抛进飞行(fall)"] = (
                pet.state == "fall"
                and pet._vx > 200.0
                and pet._vy < -30.0
                and pet._y < floor_t - 2.0
            )
            # 上面只验证"松手 → 起飞"；下面用固定 1/60s 步长直接推进 _step_fall 精确模拟飞行
            pet.state = "idle"
            pet._vx = 0.0
            pet._vy = 0.0
            pet._y = floor_t
            pet._tilt = 0.0
            pet._dragging = False
            pet._press_global = None
            pet.decide_timer.stop()
            pet._plan = None

            def fly(vx0: float, vy0: float, x0: float, y0: float | None = None):
                """从 (x0, y0) 以初速度 (vx0, vy0) 抛出，按 1/60s 步长飞到落地。"""
                pet._set_mood(None)
                pet._hearts.clear()
                pet.decide_timer.stop()
                pet._plan = None
                pet.pose = "sit"
                pet._asleep = False
                pet.state = "idle"
                pet._tilt = 0.0
                pet._x = x0
                pet._y = floor_t if y0 is None else y0
                pet._start_fall(vx0, vy0)
                pts: list[tuple[float, float, float, float, float]] = []
                walls: list[float] = []
                tops: list[float] = []
                dt_fly = 1.0 / 60.0
                for _ in range(1500):
                    if pet.state != "fall":
                        break
                    vxb, vyb = pet._vx, pet._vy
                    pet._step_fall(dt_fly)
                    pts.append((pet._x, pet._y, pet._vx, pet._vy, pet._tilt))
                    if vxb * pet._vx < 0.0:  # 撞左右边缘，水平速度反向
                        walls.append(abs(pet._vx) / abs(vxb))
                    if vyb < 0.0 < pet._vy and abs(pet._y - top_t) < 1e-6:
                        # 撞顶边：步内先加了一帧重力（vyb<0，g*dt 让它变慢），碰壁时的速度是
                        # |vyb| - g*dt，反弹后应为它的 WALL_BOUNCE 倍
                        tops.append(pet._vy / (abs(vyb) - GRAVITY * dt_fly))
                pet.decide_timer.stop()
                pet._plan = None
                return pts, walls, tops

            # 3) 向右上甩（贴近右缘起手，任何屏宽都能撞到右缘）：抛物线 + 右缘反弹
            pts_a, walls_a, _ = fly(2200.0, -600.0, x_hi - 260.0)
            xs_a = [p[0] for p in pts_a]
            ys_a = [p[1] for p in pts_a]
            tilts_a = [p[4] for p in pts_a]
            log.append(
                f"throw A (2200,-600): steps={len(pts_a)} wall_bounces={len(walls_a)} "
                f"x=[{min(xs_a):.0f},{max(xs_a):.0f}] bounds=[{x_lo:.0f},{x_hi:.0f}] "
                f"peak_up={floor_t - min(ys_a):.1f}px end=({pet._x:.0f},{pet._y:.0f}) "
                f"state={pet.state} mood={pet._mood} tilt=[{min(tilts_a):.1f},{max(tilts_a):.1f}]"
            )
            checks["抛掷：向右上甩出→抛物线先升后降，撞右缘反弹后落地不出屏"] = (
                pet.state == "idle"
                and abs(pet._y - floor_t) < 1e-6
                and len(walls_a) >= 1
                and abs(max(xs_a) - x_hi) < 1e-6
                and all(x_lo - 1e-6 <= x <= x_hi + 1e-6 for x in xs_a)
                and (floor_t - min(ys_a)) > 40.0
            )
            checks["抛掷：撞左右边缘后水平速度反向并衰减为 WALL_BOUNCE 倍"] = (
                len(walls_a) >= 1
                and all(abs(r - WALL_BOUNCE) < 1e-6 for r in walls_a)
            )
            checks["抛掷：飞行中身体顺水平速度倾斜(向右飞右倾，反弹后左倾)"] = (
                max(tilts_a[:20]) > 2.0 and min(tilts_a) < -1.0
            )

            # 4) 高高向上抛：撞顶边弹回，再摔到地上（撞击大 → 哭哭脸）
            pet._set_mood(None)
            pts_b, walls_b, tops_b = fly(0.0, -2400.0, x_mid, top_t + 120.0)
            ys_b = [p[1] for p in pts_b]
            log.append(
                f"throw B (0,-2400 @top+120): steps={len(pts_b)} ceil_bounces={len(tops_b)} "
                f"min_y={min(ys_b):.1f} (top={top_t:.1f}) end=({pet._x:.0f},{pet._y:.0f}) "
                f"state={pet.state} mood={pet._mood} tops={[round(r, 3) for r in tops_b]}"
            )
            checks["抛掷：向上甩撞顶边会按 WALL_BOUNCE 反弹回落，再落地"] = (
                pet.state == "idle"
                and len(tops_b) >= 1
                and all(abs(r - WALL_BOUNCE) < 1e-6 for r in tops_b)
                and abs(min(ys_b) - top_t) < 1e-6
                and abs(pet._y - floor_t) < 1e-6
                and all(abs(p[0] - x_mid) < 1e-6 for p in pts_b)
            )
            checks["抛掷：从高处摔下(撞击>CRY_IMPACT)照常哭哭"] = (
                pet._mood == "cry" and pet._current_pixmap() is pet.mood_pix["cry"]
            )
            pet._set_mood(None)
            pet._hearts.clear()
            pet.bubble.hide()

            # 5) 向左上甩（贴近左缘起手）：左缘反弹后落地
            pts_c, walls_c, _ = fly(-2300.0, -600.0, x_lo + 260.0)
            xs_c = [p[0] for p in pts_c]
            log.append(
                f"throw C (-2300,-600): steps={len(pts_c)} wall_bounces={len(walls_c)} "
                f"x=[{min(xs_c):.0f},{max(xs_c):.0f}] end=({pet._x:.0f},{pet._y:.0f}) "
                f"state={pet.state} mood={pet._mood}"
            )
            checks["抛掷：向左甩出→撞左缘反弹后再落地，全程不出屏"] = (
                pet.state == "idle"
                and len(walls_c) >= 1
                and abs(min(xs_c) - x_lo) < 1e-6
                and abs(pet._y - floor_t) < 1e-6
                and all(x_lo - 1e-6 <= x <= x_hi + 1e-6 for x in xs_c)
                and pet._x > x_lo + 50.0
            )

            # 6) 贴地原地松手（无初速度）→ 不进入飞行，直接落地
            pet._set_mood(None)
            pet._hearts.clear()
            pet.decide_timer.stop()
            pet._plan = None
            pet.pose = "sit"
            pet._asleep = False
            pet.state = "idle"
            pet._x = x_mid
            pet._y = floor_t
            pet._start_fall(0.0, 0.0)
            log.append(
                f"release on floor: state={pet.state} y={pet._y:.0f} "
                f"squash={pet._squash_amp:.2f} floor={floor_t:.0f}"
            )
            checks["贴地原地松手(无速度)不飞：直接落地并轻微压扁"] = (
                pet.state == "idle"
                and abs(pet._y - floor_t) < 1e-6
                and abs(pet._squash_amp - 0.12) < 1e-6
                and pet._vx == 0.0
                and pet._vy == 0.0
            )
            pet.decide_timer.stop()
            pet._plan = None
            pet.bubble.hide()
            pet._hearts.clear()

            # ---- 提醒强度 ----
            # 同一句话在等级 1 与等级 3 下：气泡更大、连说更多遍、感叹号递增
            pet._hearts.clear()
            pet._announce_reminder("喝水、起身", 1)
            w1, h1 = pet.bubble.width(), pet.bubble.height()
            log.append(
                f"remind L1: style={pet.bubble._style.level} bubble={w1}x{h1} "
                f"text={pet.bubble._text!r} queue={len(pet._reminder_queue)} "
                f"repeat_timer={pet.reminder_repeat.isActive()} hearts={len(pet._hearts)}"
            )
            checks["提醒强度1：普通气泡+只说1遍+2颗爱心"] = (
                pet.bubble._style is NORMAL_STYLE
                and pet.bubble._text == "叮咚，喝水、起身！"
                and len(pet._reminder_queue) == 0
                and not pet.reminder_repeat.isActive()
                and len(pet._hearts) == NORMAL_STYLE.hearts
            )
            snap_bubble("23_remind_l1_bubble")
            pet._hearts.clear()
            pet._announce_reminder("喝水、起身", 3)
            w3, h3 = pet.bubble.width(), pet.bubble.height()
            log.append(
                f"remind L3: style={pet.bubble._style.level} bubble={w3}x{h3} "
                f"text={pet.bubble._text!r} queue={pet._reminder_queue} "
                f"repeat_timer={pet.reminder_repeat.isActive()} hearts={len(pet._hearts)}"
            )
            checks["提醒强度3：气泡比强度1更大(宽、高都大)"] = (
                pet.bubble._style is STYLES[3] and w3 > w1 and h3 > h1
            )
            snap_bubble("24_remind_l3_bubble")
            checks["提醒强度3：同内容连说3遍(感叹号递增)且定时器排队"] = (
                pet.bubble._text == "叮咚，喝水、起身！"
                and pet._reminder_queue == ["叮咚，喝水、起身！！", "叮咚，喝水、起身！！！"]
                and pet.reminder_repeat.isActive()
            )
            checks["提醒强度3：飘6颗爱心(强度1=2颗)"] = (
                len(pet._hearts) == STYLES[3].hearts == 6
            )
            pet._show_reminder_line()
            t2, timer2 = pet.bubble._text, pet.reminder_repeat.isActive()
            pet._show_reminder_line()
            t3, timer3 = pet.bubble._text, pet.reminder_repeat.isActive()
            log.append(f"remind L3 lines: {t2!r} -> {t3!r} timer={timer2}->{timer3}")
            checks["提醒强度3：连播推进到最后一遍后自动收尾"] = (
                t2 == "叮咚，喝水、起身！！"
                and timer2
                and t3 == "叮咚，喝水、起身！！！"
                and not timer3
                and pet._reminder_queue == []
            )
            # 普通说话(say)会打断提醒连播并恢复普通气泡
            pet._announce_reminder("喝水", 2)
            pet.say("普通说话", 1200)
            checks["普通说话打断提醒连播并恢复普通气泡"] = (
                pet._reminder_queue == []
                and not pet.reminder_repeat.isActive()
                and pet.bubble._style is NORMAL_STYLE
                and pet.bubble._text == "普通说话"
            )
            pet.bubble.hide()
            pet._hearts.clear()

            # 对话框：添加提醒能带回强度；管理提醒能改强度并刷新标签
            dlg = AddReminderDialog(pet)
            dlg.text_edit.setText("喝水")
            dlg.repeat_box.setCurrentIndex(dlg.repeat_box.findData(REPEAT_INTERVAL))
            dlg.minutes_spin.setValue(30)
            dlg.intensity_box.setCurrentIndex(dlg.intensity_box.findData(3))
            dlg._on_ok()
            vals = dlg.values()
            log.append(f"add dialog values: {vals}")
            checks["添加对话框：values() 为5元组且带回强度3"] = (
                vals is not None
                and len(vals) == 5
                and vals[0] == "喝水"
                and vals[2] == REPEAT_INTERVAL
                and vals[3] == 30
                and vals[4] == 3
            )
            dlg.deleteLater()

            tmp_sched = ReminderScheduler(now=lambda: datetime(2026, 12, 19, 12, 0, 0))
            r_tmp = tmp_sched.add(
                "起身活动", datetime(2026, 12, 19, 12, 0, 0), REPEAT_INTERVAL,
                interval_min=40,
            )
            md = ManageRemindersDialog(tmp_sched, pet)
            md.list_widget.setCurrentRow(0)
            md.intensity_box.setCurrentIndex(md.intensity_box.findData(3))
            md._apply_intensity()
            item_text = md.list_widget.currentItem().text()
            log.append(f"manage dialog: text={item_text!r} intensity={r_tmp.intensity}")
            checks["管理对话框：改强度生效并刷新【强烈】标签"] = (
                r_tmp.intensity == 3
                and "【强烈】" in item_text
                and md.intensity_box.currentData() == 3
                and md.list_widget.currentRow() == 0
            )
            md.deleteLater()

            # ---- 缩放 ----
            w0, h0 = pet._w, pet._h
            pet._set_scale(1.5)
            avail = pet._screen().availableGeometry()
            log.append(f"scale 1.5: window={pet._w}x{pet._h} pos=({pet._x:.0f},{pet._y:.0f})")
            checks["1.5x 窗口尺寸按比例变大"] = (
                pet._w == round(pet._base_w * 1.5) and pet._h == round(pet._base_h * 1.5)
            )
            checks["1.5x 仍然贴地"] = round(pet._y) == avail.bottom() - pet._h + 1 - FLOOR_MARGIN
            checks["1.5x 窗口实际尺寸同步"] = (pet.width(), pet.height()) == (pet._w, pet._h)
            snap("30_scale_150")
            pet._set_scale(0.7)
            log.append(f"scale 0.7: window={pet._w}x{pet._h}")
            checks["0.7x 窗口尺寸按比例变小"] = pet._w == round(pet._base_w * 0.7)
            checks["缩小时窗口实际尺寸同步"] = (pet.width(), pet.height()) == (pet._w, pet._h)
            snap("31_scale_070")
            checks["放大后不再回到原始尺寸"] = (pet._w, pet._h) != (w0, h0)
            # 命中测试：空白角落不算点中，身体中部算点中
            corner = pet._hit_alpha(QPointF(1, 1))
            mid_pts = [
                pet._hit_alpha(QPointF(pet._w / 2, pet._h * f))
                for f in (0.6, 0.7, 0.8, 0.9, 0.96)
            ]
            log.append(f"hit alpha: corner={corner} body={mid_pts}")
            checks["命中测试：角落透明=0"] = corner == 0
            checks["命中测试：身体中部可点中"] = max(mid_pts) > 0
            pet._set_scale(1.0)
            checks["恢复 1.0x 尺寸"] = (pet._w, pet._h) == (w0, h0)
            snap("32_scale_100")
            if abs(orig_scale - 1.0) > 1e-6:
                pet._set_scale(orig_scale)   # 还原用户原本保存的缩放
                log.append(f"restore user scale: {orig_scale} -> {pet._w}x{pet._h}")
            finish()

    if phase[0] in ("down", "up") and time_ms[0] > 9000:
        log.append("TIMEOUT")
        finish()


time_ms = [0]


def tick_flow() -> None:
    time_ms[0] += 30
    step()


poll = QTimer()
poll.timeout.connect(tick_flow)
poll.start(30)

sampler = QTimer()
sampler.timeout.connect(sample)
sampler.start(25)


def finish() -> None:
    poll.stop()
    sampler.stop()
    log.append("---- 结论 ----")
    for name, ok in checks.items():
        log.append(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    app.quit()


QTimer.singleShot(15000, app.quit)  # 兜底超时
app.exec()

print("\n".join(log))
print("frames saved to:", OUT)
