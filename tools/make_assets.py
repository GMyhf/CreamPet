"""把 raw/ 里的 AI 原图处理成桌面宠物用的透明 PNG 素材。

素材分三组：
1. 静止姿势锚点：坐 (sit) 与趴 (prone) 各有一组"睁眼/闭眼"原图，
   用来标定该姿势的裁剪框与缩放比例；
2. 表情帧：坐姿开心 (sit_happy，被摸摸时)、坐姿哭哭 (sit_cry，被摔疼时)、
   趴姿放松 (prone_relaxed，醒着趴着时)——和所属姿势的锚点帧共用同一个
   裁剪框与缩放比例，只换脸不换身体位置，切换表情时身体不会"跳一下"。
   趴姿闭眼 (prone_closed) 是睡着帧；坐姿睁眼/闭眼是锚点帧本身；
3. 趴下过渡 (down)：坐 → 趴 的 9 帧逐帧动画（前倾起势 → 迈爪 → 前撑 →
   屈肘 → 半卧 → 卧平 → 落定 → 收拢 → 收爪）。起身过渡 (up) 不另画素材：
   直接把这 9 帧倒序播放，两个方向共用同一套图，尺寸/构图天生一致，
   不会再出现"趴下顺滑、起身忽大忽小"的割裂。

处理流程：
1. 抹掉右下角生成水印（过渡帧额外抹掉四周 16px 边框——新生成图在画布
   边缘常有轻微色偏，会被抠图当成半透明杂点，抹掉边框最稳妥）
2. 品红背景抠除（按颜色距离做柔和边缘，并反预乘去掉粉边）；过渡帧额外
   把猫身下的地面接触阴影（品红与暗影的混色，会残留成紫色块）一并抠掉
3. 裁剪到内容框：左右上留 PAD，底部只留 BOTTOM_PAD=2px，保证脚底贴住画布底边。
   内容框用"稳健内容框"（见 content_bbox）：一行/一列里不足 MIN_RUN 个不透明
   像素的孤立杂点不算内容，避免原图边缘的几像素残渣把裁剪框撑大、把猫缩水
3b. 表情帧头部归一化（仅对 HEAD_NORM 里登记的原图）：AI 重画表情时身体没变、
   头却被画大了；以瞳孔中点为锚把头部等比缩回锚点大小、对齐到锚点的瞳孔位置，
   颈部平滑过渡回原图，身体和脚底原样不动——切回普通表情时头不会再"缩一下"
4. 缩放到目标高度：静止姿势按"猫的体型"定；过渡帧按规划好的高度表逐个定高
   （408→397→…→325，接上坐姿 420 与趴姿 316，单调递减、步长均匀），
   个别帧横向微调（目标宽）避免宽度出现"胖瘦回弹"
5. 标定瞳孔对齐：量出每张素材"两眼瞳孔中点"相对画布中心偏左/偏右多少
   （占画布宽度的比例），写入 pupil_align.json。桌宠运行时据此把每帧的
   瞳孔中点平移到窗口正中，换帧时猫头不会左右晃
6. 输出 preview.png：棋盘格上按地面线对齐的全部素材校验图（带标注）
"""
import json
import math
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]   # 仓库根目录（tools/ 的上一级）
RAW = ROOT / "raw"
ASSETS = ROOT / "assets"
ASSETS.mkdir(exist_ok=True)

BG = (255, 0, 255)     # 抠图用背景色（品红）
KEY_INNER = 90         # 与品红距离 <= 它：完全透明
KEY_OUTER = 175        # 与品红距离 >= 它：完全不透明（中间柔和过渡）
ALPHA_FLOOR = 20       # 抠图后的底噪阈值：alpha 低于它归零（清掉渐晕/淡阴影残渣）
BOX_ALPHA = 24         # 计算裁剪框时认为“有内容”的最低 alpha（防止底噪撑大裁剪框）
MIN_RUN = 14           # 稳健内容框：一行/一列至少要有这么多不透明像素才算内容（滤掉孤立杂点）
PAD = 10               # 裁剪后四周留白
BOTTOM_PAD = 2         # 底部只留 2px：脚底必须贴住画布底边，否则渲染时会“悬空”
BORDER_WIPE = 16       # 过渡帧先抹掉的画布边框宽度
WATERMARK = (860, 955, 1024, 1024)  # 右下角水印区域，先涂成品红

# 姿势 -> (用于标定裁剪框的锚点 raw 列表, 目标高度)。
# 同一姿势的所有输出帧（睁眼/闭眼/表情帧）共用同一个裁剪框和缩放比例：
# 只换表情不换身体位置，切换表情时身体不会“跳一下”。
# 两者高度按“同一只猫”标定：坐姿 420 为锚点，趴姿 316 使两眼间距（IPD）
# 与坐姿一致（趴着时猫本来就矮一截、长一截，高约坐姿的 75%）。
POSES = {
    "sit":   (["cat_open_raw.png", "cat_closed_raw.png"], 420),
    "prone": (["cat_prone_open_raw.png", "cat_prone_closed_raw.png"], 316),
}
# 每个姿势输出的帧：(输出文件名, 原始文件名)
# 趴姿的睁眼锚点原图只参与裁剪框标定、不输出——趴着清醒时上屏的是放松表情帧。
POSE_OUTPUTS = {
    "sit": [
        ("cat_sit_open.png", "cat_open_raw.png"),            # 坐·睁眼
        ("cat_sit_closed.png", "cat_closed_raw.png"),        # 坐·闭眼（眨眼用）
        ("cat_sit_happy.png", "cat_smile_raw.png"),          # 坐·开心（被摸摸时）
        ("cat_sit_cry.png", "cat_cry_raw.png"),              # 坐·哭哭（被摔疼时）
    ],
    "prone": [
        ("cat_prone_relaxed.png", "cat_relax_raw.png"),      # 趴·放松（醒着趴着时）
        ("cat_prone_closed.png", "cat_prone_closed_raw.png"),  # 趴·闭眼（睡着）
    ],
}
# 标定瞳孔对齐用的代表原图：同一姿势的所有表情帧共用它的对齐比例
# （表情只换脸，不换头的位置）。趴姿用醒着的放松脸，因为它是趴姿最常上屏的一帧。
POSE_ALIGN_RAW = {
    "sit": "cat_open_raw.png",
    "prone": "cat_relax_raw.png",
}

# 表情原图"头部归一化"：AI 重画表情时身体和锚点几乎逐像素一致，头（连同眼睛、耳朵）却会被画大——
# 哭哭原图的瞳孔水平间距 160.8px、锚点 cat_open_raw 只有 145.5px（+10.5%），脸部轮廓也宽了约 6~7%，
# 所以切回普通表情时会看到"头突然缩小一下"。这里以两眼黑色瞳孔质心的中点为锚，把头部等比缩回锚点大小
# 并平移到锚点的瞳孔位置，颈部 y∈[y0, y1] 用 smoothstep 把位移平滑过渡回 0，身体/脚底原样不动。
# scale 取两个实测比例的折中：145.5/160.8≈0.905 会把脸宽压窄 3%，取 0.93 后成品瞳孔间距 73px
# （锚点 71px）、头部各高度宽度差 ≤2%。
HEAD_NORM = {
    "cat_cry_raw.png": {
        "src_eye": (477.2, 402.65),   # 原图两眼瞳孔中点（实测）
        "dst_eye": (461.0, 393.1),    # 坐姿锚点两眼瞳孔中点（实测）
        "scale": 0.93,
        "blend_y": (480, 600),        # 以上按头部变换、以下回原图，中间平滑过渡
    },
}

# 趴下过渡：坐 → 趴 的 9 帧逐帧动画（每帧独立裁剪、独立定高）。
# 目标高度按"前倾起势 → 迈爪 → 前撑 → 屈肘 → 半卧 → 卧平 → 落定 → 收拢 → 收爪"
# 编成单调递减的链条：420(坐) → 408 → 397 → 386 → 374 → 363 → 354 → 347 → 336
# → 325 → 316(趴)，每一步只矮 9~12px，没有回头、没有忽大忽小。
# 宽度也修顺：第 3 帧原图偏窄（双爪还没完全前伸）横向拉 6% 到 404；
# 第 4、6 帧原图偏宽（趴开/伸长时画得更横向）各横向收 2.7% / 5.6% 到 432 / 472，
# 让宽度跟着一起铺开再收拢：306(坐) → 376 → 396 → 404 → 432 → 455 → 472 → 470
# → 454 → 448 → 450(趴)，不再"宽—窄—宽"来回弹。
# 起身过渡直接倒序使用这 9 帧（见 pet_window.TRANS_FILES），不另出图。
# 每项：(原图, 目标高, 目标宽或 None 表示按原图宽高比)。
DOWN_SPEC = [
    ("trans_down_in0_raw.png", 408, None),  # 前倾起势，前爪微抬前探
    ("trans_down_1_raw.png", 397, None),    # 前爪向前迈出一步
    ("trans_down_in1_raw.png", 386, 404),   # 双爪前撑、胸口下沉（横向微调铺开）
    ("trans_down_2_raw.png", 374, 432),     # 屈肘低伏，前爪前伸（横向回收一点，衔接不跳）
    ("trans_down_in2_raw.png", 363, None),  # 胸腹贴地，后身下落一半
    ("trans_down_3_raw.png", 354, 472),     # 前身卧平，后身基本落下（横向收一点，避免中段凸肚）
    ("trans_down_in3_raw.png", 347, None),  # 后身落定，尾巴绕到身侧
    ("trans_down_4_raw.png", 336, None),    # 伏低收拢
    ("trans_down_in4_raw.png", 325, None),  # 卧平收尾，只差收爪落定
]

# 已经废弃的旧素材命名，生成后清掉，避免和新素材混淆
# （cat_prone_open.png 已被 cat_prone_relaxed.png 取代：趴着清醒时显示放松表情；
#   cat_up_1..5.png 已废弃：起身改用 cat_down_9..1 倒序播放）
LEGACY_ASSETS = (
    "cat_open.png", "cat_closed.png", "cat_stand_open.png",
    "cat_supine_open.png", "cat_walk_a.png", "cat_walk_b.png",
    "cat_prone_open.png",
    "cat_up_1.png", "cat_up_2.png", "cat_up_3.png", "cat_up_4.png", "cat_up_5.png",
)


def load_raw(name: str, wipe_border: bool = False) -> Image.Image:
    img = Image.open(RAW / name).convert("RGB")
    img.paste(BG, WATERMARK)  # 抹水印
    if wipe_border:
        w, h = img.size
        b = BORDER_WIPE
        img.paste(BG, (0, 0, w, b))
        img.paste(BG, (0, h - b, w, h))
        img.paste(BG, (0, 0, b, h))
        img.paste(BG, (w - b, 0, w, h))
    return img


def _is_ground_shadow(r: int, g: int, b: int) -> bool:
    """判断像素是不是"品红 + 地面暗影"的混色（不是猫身上的颜色）。

    接触阴影叠在品红背景上，会变成暗紫色：R≈B 且都比 G 高不少，整体偏暗。
    橘色毛（B<G）、粉色耳朵/鼻子（R 比 B 高很多）、白色胡须（R、B 都接近 255）
    都不满足这些条件，所以不会被误伤。
    """
    return (
        r - g > 25
        and b - g > 25
        and abs(r - b) <= 60
        and max(r, b) < 235
    )


def key_magenta(img: Image.Image, kill_shadow: bool = False) -> Image.Image:
    """按颜色距离把品红背景变成透明，并对半透明边缘做反预乘去粉边。

    kill_shadow=True 时，把猫身下的地面接触阴影（品红与暗影的混色）也抠掉；
    过渡帧用它，避免脚底残留紫色块。
    """
    w, h = img.size
    px = img.load()
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    op = out.load()
    br, bg, bb = BG
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            d = math.sqrt((r - br) ** 2 + (g - bg) ** 2 + (b - bb) ** 2)
            if d <= KEY_INNER:
                continue  # 全透明
            if kill_shadow and _is_ground_shadow(r, g, b):
                continue  # 地面阴影：直接抠掉
            if d >= KEY_OUTER:
                op[x, y] = (r, g, b, 255)
                continue
            a = (d - KEY_INNER) / (KEY_OUTER - KEY_INNER)
            a8 = int(a * 255)
            if a8 < ALPHA_FLOOR:
                continue  # 底噪（背景渐晕、淡阴影）直接清掉，免得撑大裁剪框
            inv = 1.0 - a
            # observed = a*前景 + (1-a)*品红  =>  前景 = (observed - (1-a)*品红) / a
            nr = max(0, min(255, int((r - inv * br) / a)))
            ng = max(0, min(255, int((g - inv * bg) / a)))
            nb = max(0, min(255, int((b - inv * bb) / a)))
            op[x, y] = (nr, ng, nb, a8)
    return out


def content_bbox(img: Image.Image) -> tuple[int, int, int, int] | None:
    """稳健内容框：先筛出“够长”的行，再在有效行范围内筛“够长”的列。

    普通 getbbox() 只要有一个半透明像素就会把框撑出去——比如趴姿原图顶部
    有一条约 6px 宽的孤立残渣，会让裁剪框凭空高出上百像素，猫被整体缩小
    三分之一。这里要求一行/一列里至少 MIN_RUN 个不透明像素才算内容，
    几像素的残渣直接被无视。返回 (x0, y0, x1, y1)，不含右/下边界。
    """
    w, h = img.size
    alpha = img.getchannel("A")
    data = (
        alpha.get_flattened_data()
        if hasattr(alpha, "get_flattened_data")
        else list(alpha.getdata())
    )
    on = [v >= BOX_ALPHA for v in data]
    rows = [sum(on[y * w:(y + 1) * w]) for y in range(h)]
    good_rows = [y for y, c in enumerate(rows) if c >= MIN_RUN]
    if not good_rows:
        return None
    top, bottom = good_rows[0], good_rows[-1]
    cols = [0] * w
    for y in range(top, bottom + 1):
        base = y * w
        for x in range(w):
            if on[base + x]:
                cols[x] += 1
    good_cols = [x for x, c in enumerate(cols) if c >= MIN_RUN]
    return good_cols[0], top, good_cols[-1] + 1, bottom + 1


def alpha_bbox(*imgs: Image.Image) -> tuple[int, int, int, int]:
    """取多张图内容框的并集，让成对的帧共用同一个裁剪框。

    底部只留 BOTTOM_PAD：脚底贴住画布底边，绘制时才能准确站在地面上。
    """
    boxes = [content_bbox(im) for im in imgs]
    boxes = [b for b in boxes if b]
    x0 = min(b[0] for b in boxes) - PAD
    y0 = min(b[1] for b in boxes) - PAD
    x1 = max(b[2] for b in boxes) + PAD
    y1 = max(b[3] for b in boxes) + BOTTOM_PAD
    return x0, y0, x1, y1


def _smoothstep(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def _sample_rgba(px, w: int, h: int, fx: float, fy: float) -> tuple[int, int, int, int]:
    """双线性采样一张 RGBA 图（按 alpha 加权取色，透明边缘不会串进黑边/杂色）。"""
    fx = max(0.0, min(w - 1.001, fx))
    fy = max(0.0, min(h - 1.001, fy))
    x0, y0 = int(fx), int(fy)
    tx, ty = fx - x0, fy - y0
    r = g = b = a = 0.0
    for dx, dy, wgt in (
        (0, 0, (1 - tx) * (1 - ty)),
        (1, 0, tx * (1 - ty)),
        (0, 1, (1 - tx) * ty),
        (1, 1, tx * ty),
    ):
        pr, pg, pb, pa = px[x0 + dx, y0 + dy]
        if pa:
            r += pr * pa * wgt
            g += pg * pa * wgt
            b += pb * pa * wgt
            a += pa * wgt
    if a <= 1e-6:
        return (0, 0, 0, 0)
    return (
        min(255, int(r / a + 0.5)),
        min(255, int(g / a + 0.5)),
        min(255, int(b / a + 0.5)),
        min(255, int(a + 0.5)),
    )


def normalize_head(img: Image.Image, cfg: dict) -> Image.Image:
    """表情原图头部归一化（逆映射 + 双线性采样，见 HEAD_NORM 的说明）。

    输出图里，头部像素按 P_out = dst_eye + scale·(P_src − src_eye) 落位；
    y ≤ y0 整行都按头部变换，y ∈ (y0, y1) 逐行把采样坐标从"头部逆映射"平滑
    过渡到"原样不动"，y ≥ y1 直接保留原图像素。
    """
    sx, sy = cfg["src_eye"]
    dx, dy = cfg["dst_eye"]
    k = cfg["scale"]
    y0, y1 = cfg["blend_y"]
    src = img.load()
    w, h = img.size
    out = img.copy()
    op = out.load()
    for y in range(min(h, y1)):
        wgt = 0.0 if y <= y0 else _smoothstep((y - y0) / (y1 - y0))
        sy_head = sy + (y - dy) / k
        for x in range(w):
            sx_head = sx + (x - dx) / k
            if wgt <= 0.0:
                fx, fy = sx_head, sy_head
            else:
                fx = (1.0 - wgt) * sx_head + wgt * x
                fy = (1.0 - wgt) * sy_head + wgt * y
            op[x, y] = _sample_rgba(src, w, h, fx, fy)
    return out


def pupil_center_x(img: Image.Image, bbox: tuple[int, int, int, int]) -> float | None:
    """找两只眼睛瞳孔的质心，返回两眼连线中点的 x（原图坐标）；找不到返回 None。

    瞳孔 = 内容框上部 62% 里近乎纯黑的像素（alpha>200 且 RGB 都很低）。
    按 x 中位数把黑像素分成左右两团（两只眼），分别取质心，再取两质心的中点。
    同一只猫在不同姿势里，头在画布里的水平位置差别很大（坐姿偏左、趴姿偏右），
    这个中点就是用来把每帧的"脸"对齐到窗口正中的。
    """
    px = img.load()
    h = bbox[3] - bbox[1]
    pts = []
    for y in range(bbox[1], bbox[1] + int(h * 0.62)):
        for x in range(bbox[0], bbox[2]):
            r, g, b, a = px[x, y]
            if a > 200 and r < 110 and g < 80 and b < 60:
                pts.append((x, y))
    if len(pts) < 20:
        return None
    xs = sorted(p[0] for p in pts)
    mid = (xs[0] + xs[-1]) / 2
    left = [p for p in pts if p[0] < mid]
    right = [p for p in pts if p[0] >= mid]
    if not left or not right:
        return None
    lx = sum(p[0] for p in left) / len(left)
    rx = sum(p[0] for p in right) / len(right)
    return (lx + rx) / 2


def align_ratio(img: Image.Image, bbox, crop_x0: int, crop_x1: int) -> float:
    """瞳孔中点相对裁剪框中心的偏移（占裁剪框宽度的比例，正值=偏右）。

    输出画布中心 = 裁剪框中心；运行时把整张贴图横向平移 -ratio*画布宽，
    瞳孔中点就正好落在窗口正中。找不到瞳孔（理论上不会）时退回 0。
    """
    mid = pupil_center_x(img, bbox)
    if mid is None:
        return 0.0
    return (mid - crop_x0) / (crop_x1 - crop_x0) - 0.5


def checkerboard(size: tuple[int, int], cell: int = 16) -> Image.Image:
    w, h = size
    board = Image.new("RGB", size, (205, 205, 205))
    for yy in range(0, h, cell):
        for xx in range(0, w, cell):
            if (xx // cell + yy // cell) % 2:
                board.paste((235, 235, 235), (xx, yy, min(xx + cell, w), min(yy + cell, h)))
    return board


def main() -> None:
    align: dict[str, float] = {}

    # ---- 1. 静止姿势与表情帧（同一姿势共用裁剪框与缩放比例）----
    outputs: dict[str, Image.Image] = {}
    for pose, (raw_files, target_h) in POSES.items():
        # 裁剪框按锚点 raw（不抠地面阴影）的稳健内容框标定，与过渡帧的标定口径一致；
        # 真正输出时把地面接触阴影一并抠掉，避免脚底残留紫色块
        box = alpha_bbox(*[key_magenta(load_raw(name)) for name in raw_files])
        scale = target_h / (box[3] - box[1])
        new_w = round((box[2] - box[0]) * scale)
        # 该姿势的对齐比例：用代表原图（坐着=睁眼锚点、趴着=放松脸）量一次，
        # 同姿势的所有表情帧共用
        cimg = key_magenta(load_raw(POSE_ALIGN_RAW[pose]), kill_shadow=True)
        ratio = align_ratio(cimg, content_bbox(cimg), box[0], box[2])
        print(f"  [{pose}] pupil align ratio = {ratio:+.4f}")
        for out_name, raw_name in POSE_OUTPUTS[pose]:
            frame = key_magenta(load_raw(raw_name), kill_shadow=True)
            norm = HEAD_NORM.get(raw_name)
            if norm is not None:
                frame = normalize_head(frame, norm)
                print(f"  {raw_name}: head normalized (scale={norm['scale']})")
            frame = frame.crop(box)
            frame = frame.resize((new_w, target_h), Image.LANCZOS)
            outputs[out_name] = frame
            align[out_name] = ratio
            frame.save(ASSETS / out_name)
            print(f"  {out_name}: {frame.width}x{frame.height}")

    # ---- 2. 趴下过渡：9 帧逐帧动画（每帧独立裁剪、独立定高/定宽）----
    down_frames: list[Image.Image] = []
    for i, (raw_name, target_h, target_w) in enumerate(DOWN_SPEC, start=1):
        img = key_magenta(
            load_raw(raw_name, wipe_border=True), kill_shadow=True
        )
        b = content_bbox(img)
        x0, y0, x1, y1 = b[0] - PAD, b[1] - PAD, b[2] + PAD, b[3] + BOTTOM_PAD
        new_w = target_w if target_w else round((x1 - x0) * target_h / (y1 - y0))
        ratio = align_ratio(img, b, x0, x1)
        img = img.crop((x0, y0, x1, y1)).resize((new_w, target_h), Image.LANCZOS)
        out_name = f"cat_down_{i}.png"
        down_frames.append(img)
        align[out_name] = ratio
        img.save(ASSETS / out_name)
        print(
            f"  {out_name}: {img.width}x{img.height}  "
            f"(raw {raw_name}, target_h={target_h}, stretch={new_w / round((x1 - x0) * target_h / (y1 - y0)):.3f}, "
            f"align={ratio:+.4f})"
        )

    # 对齐标定写盘：桌宠运行时读它做水平居中
    (ASSETS / "pupil_align.json").write_text(
        json.dumps(align, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    # 清理旧命名的素材（含废弃的 cat_up_*.png）
    for legacy in LEGACY_ASSETS:
        p = ASSETS / legacy
        if p.exists():
            p.unlink()

    # 托盘图标用坐姿
    tray = outputs["cat_sit_open.png"].copy()
    tray.thumbnail((128, 128), Image.LANCZOS)
    tray.save(ASSETS / "tray.png")

    # ---- 3. 校验图：按“坐姿各表情 → 趴下 9 帧 → 趴姿各表情”的顺序铺在棋盘格上 ----
    gap = 20
    label_h = 22
    entries: list[tuple[str, Image.Image]] = []
    entries.append(("sit open", outputs["cat_sit_open.png"]))
    entries.append(("sit closed", outputs["cat_sit_closed.png"]))
    entries.append(("sit happy", outputs["cat_sit_happy.png"]))
    entries.append(("sit cry", outputs["cat_sit_cry.png"]))
    entries += [(f"down {i}", im) for i, im in enumerate(down_frames, start=1)]
    entries.append(("prone relaxed", outputs["cat_prone_relaxed.png"]))
    entries.append(("prone closed", outputs["cat_prone_closed.png"]))
    floor_h = max(im.height for _, im in entries)
    total_w = gap + sum(im.width + gap for _, im in entries)
    board = checkerboard((total_w, floor_h + gap * 2 + label_h))
    draw = ImageDraw.Draw(board)
    x = gap
    for label, im in entries:
        draw.text((x + 2, 6), label, fill=(40, 40, 40))
        board.paste(im, (x, label_h + gap + floor_h - im.height), im)
        x += im.width + gap
    board.save(ASSETS / "preview.png")
    print(f"done: preview {board.width}x{board.height} -> {ASSETS}")


if __name__ == "__main__":
    main()
