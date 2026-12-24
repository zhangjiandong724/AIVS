from __future__ import annotations

import math
import re
import subprocess
from functools import lru_cache
from typing import Any


@lru_cache(maxsize=4)
def detect_best_h264_encoder(ffmpeg: str) -> str:
    """优先探测本机 RTX 4080 h264_nvenc 硬件编码；不可用时平滑回退 libx264。"""
    try:
        proc = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=#18181b:s=256x256:d=0.1:r=24",
                "-c:v", "h264_nvenc", "-bf", "0", "-f", "null", "-",
            ],
            capture_output=True,
            timeout=8,
            check=False,
        )
        if proc.returncode == 0:
            return "h264_nvenc"
    except Exception:
        pass
    return "libx264"


def extract_camera_motion_from_prompt(prompt: str) -> str:
    """从分镜 Prompt 或 [camera_motion=...] 标签中提取电影运镜指令。"""
    if not prompt:
        return ""
    m = re.search(r"\[camera_motion=([^\]]+)\]", prompt)
    if m:
        return m.group(1).strip()
    m2 = re.search(r"\[([^\]]*(?:推|拉|平推|横移|横摇|环绕|弧线|揭示|宽屏|保全|定格|落版)[^\]]*)\]", prompt)
    if m2:
        return m2.group(1).strip()
    for kw in (
        "全景平推（右→左）",
        "全景平推（左→右）",
        "宽屏保全定格微推",
        "弧线环绕",
        "拉远揭示",
        "极慢推镜",
        "缓慢推进",
        "水平横移",
        "缓速横摇",
        "平稳横摇",
        "环绕运镜",
        "缓慢拉远",
    ):
        if kw in prompt:
            return kw
    return ""


def prepare_cinematic_source(
    raw_im: Any,
    *,
    motion: str,
    ss_w: int,
    ss_h: int,
    preserve_square: bool = True,
) -> tuple[Any, str]:
    """
    AIVS 2.1 电影级多运镜源图构图引擎（Animatic 预演 & 视频工厂双引擎共享）：
    - pan_lr / pan_rl / orbit_wide（宽图平推与轨道环绕）：按目标高度保留原图 100% 原始宽度，提供最大 2.4× 横向电影平推轨道；
    - reveal_pull / showcase_contain（拉远揭示与宽屏/方形保全定格）：合成“暗调电影高斯模糊氛围底图 + 100% 完整高清主体 + 2px 细腻画框”，既绝不裁飞门头招牌/塞尔比/杯子主体，又能从特写平滑拉远揭示大场景；
    - push_std / pull_std / orbit_std / pan_std：原生竖屏或同比例素材的高锐度满幅超采样。
    """
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    rgb = raw_im.convert("RGB")
    rw, rh = rgb.size
    src_ratio = rw / max(1.0, float(rh))
    dst_ratio = ss_w / max(1.0, float(ss_h))
    is_wide_for_canvas = src_ratio > dst_ratio * 1.25
    is_square_mismatch = preserve_square and abs(src_ratio - dst_ratio) > 0.18 and (0.85 <= src_ratio <= 1.20)
    m = motion or ""

    def _build_blur_contain_canvas(pad_ratio: float = 0.96) -> Image.Image:
        bg = ImageOps.fit(rgb, (ss_w, ss_h), method=Image.Resampling.LANCZOS)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=max(18, ss_w // 38)))
        bg = ImageEnhance.Brightness(bg).enhance(0.42)
        bg = ImageEnhance.Color(bg).enhance(0.85)
        fg_w = int(round(ss_w * pad_ratio))
        fg_h = max(2, int(round(fg_w / max(0.2, src_ratio))))
        if fg_h > int(ss_h * 0.88):
            fg_h = int(ss_h * 0.88)
            fg_w = max(2, int(round(fg_h * src_ratio)))
        fg = rgb.resize((fg_w, fg_h), Image.Resampling.LANCZOS)
        framed = ImageOps.expand(fg, border=2, fill=(38, 42, 52))
        px = (ss_w - framed.size[0]) // 2
        py = (ss_h - framed.size[1]) // 2
        bg.paste(framed, (px, py))
        return bg

    if ("宽屏" in m or "保全" in m or "落版" in m or "定格" in m) and (is_wide_for_canvas or is_square_mismatch):
        return _build_blur_contain_canvas(pad_ratio=0.97), "showcase_contain"

    if ("拉远" in m or "揭示" in m) and (is_wide_for_canvas or is_square_mismatch):
        return _build_blur_contain_canvas(pad_ratio=0.97), "reveal_pull"

    if ("平推" in m or "横移" in m or "横摇" in m or "扫" in m) and is_wide_for_canvas:
        pan_h = int(round(ss_h * 1.04))
        pan_w = max(int(round(ss_w * 1.18)), int(round(pan_h * src_ratio)))
        pan_src = rgb.resize((pan_w, pan_h), Image.Resampling.LANCZOS)
        mode = "pan_rl" if ("右→左" in m or "右向左" in m or "向左" in m) else "pan_lr"
        return pan_src, mode

    if ("环绕" in m or "弧线" in m or "轨道" in m or "仰拍" in m) and is_wide_for_canvas:
        orb_h = int(round(ss_h * 1.12))
        orb_w = max(int(round(ss_w * 1.24)), int(round(orb_h * src_ratio)))
        orb_src = rgb.resize((orb_w, orb_h), Image.Resampling.LANCZOS)
        return orb_src, "orbit_wide"

    # 1:1 商业产品方图进入 9:16 竖屏默认走主体完整保全构图（铁律：绝不裁飞底部咖啡杯等主体）
    if is_square_mismatch:
        return _build_blur_contain_canvas(pad_ratio=0.98), "showcase_contain"

    # 若无明确运镜关键词且为横屏进竖屏，默认采用宽屏保全以保护主体完整性
    if is_wide_for_canvas and not any(k in m for k in ("推", "特写", "微距")):
        return _build_blur_contain_canvas(pad_ratio=0.97), "showcase_contain"

    fitted = ImageOps.fit(rgb, (ss_w, ss_h), method=Image.Resampling.LANCZOS)
    if "拉远" in m or "拉" in m:
        return fitted, "pull_std"
    if "环绕" in m or "弧线" in m or "仰拍" in m:
        return fitted, "orbit_std"
    if "平推" in m or "横移" in m or "摇" in m:
        return fitted, "pan_std"
    return fitted, "push_std"


def compute_affine_matrix(
    *,
    mode: str,
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    t: float,
    variant_offset: int = 0,
) -> tuple[float, float, float, float, float, float]:
    """
    计算 64 位浮点 2D 仿射变换矩阵 (a, b, c, d, e, f)，映射输出像素 (u, v) -> 源图浮点坐标：
      x = a*u + b*v + c
      y = d*u + e*v + f
    支持远近缩放、宽幅电影平推、3D 摇臂弧线环绕（含 ±1.6° 微倾旋转）与拉远揭示，彻底零抖动无锯齿！
    variant_offset (0..3) 为 Multi-Take 盲选池提供同运镜基调下的轻微节奏/景深差异。
    """
    t = max(0.0, min(1.0, t))
    s = 0.65 * t + 0.35 * (0.5 - 0.5 * math.cos(math.pi * t))
    out_ratio = out_w / max(1.0, float(out_h))
    v_boost = 1.0 + (variant_offset % 4) * 0.015

    angle_rad = 0.0
    if mode == "pan_lr":
        crop_h = src_h * (0.94 - 0.04 * s) / v_boost
        crop_w = crop_h * out_ratio
        cx = (crop_w * 0.5) + max(0.0, (src_w - crop_w)) * (0.04 + 0.92 * s)
        cy = src_h * (0.51 - 0.02 * s)
    elif mode == "pan_rl":
        crop_h = src_h * (0.94 - 0.04 * s) / v_boost
        crop_w = crop_h * out_ratio
        cx = (crop_w * 0.5) + max(0.0, (src_w - crop_w)) * (0.96 - 0.92 * s)
        cy = src_h * (0.49 + 0.02 * s)
    elif mode == "orbit_wide":
        crop_h = src_h * (0.93 - 0.11 * s) / v_boost
        crop_w = crop_h * out_ratio
        cx = (crop_w * 0.5) + max(0.0, (src_w - crop_w)) * (0.12 + 0.76 * s)
        cy = src_h * (0.52 - 0.05 * math.sin(math.pi * s))
        sign = -1.0 if (variant_offset % 2 == 1) else 1.0
        angle_rad = math.radians(sign * 1.6 * math.sin(math.pi * (s - 0.5)))
    elif mode == "reveal_pull":
        zoom = (1.62 - 0.62 * s) * (1.0 + (variant_offset % 4) * 0.01)
        crop_w = src_w / zoom
        crop_h = src_h / zoom
        cx = src_w * 0.50
        cy = src_h * 0.50
    elif mode == "showcase_contain":
        zoom = 1.00 + (0.06 + (variant_offset % 4) * 0.015) * s
        crop_w = src_w / zoom
        crop_h = src_h / zoom
        cx = src_w * 0.50
        cy = src_h * 0.50
    elif mode == "pull_std":
        zoom = 1.16 - 0.16 * s
        crop_w = src_w / zoom
        crop_h = src_h / zoom
        cx = src_w * 0.50
        cy = src_h * 0.50
    elif mode == "orbit_std":
        zoom = (1.06 + 0.10 * s) * v_boost
        crop_w = src_w / zoom
        crop_h = src_h / zoom
        cx = src_w * (0.46 + 0.08 * s)
        cy = src_h * (0.52 - 0.04 * math.sin(math.pi * s))
        sign = -1.0 if (variant_offset % 2 == 1) else 1.0
        angle_rad = math.radians(sign * 1.5 * math.sin(math.pi * (s - 0.5)))
    elif mode == "pan_std":
        zoom = 1.12 * v_boost
        crop_w = src_w / zoom
        crop_h = src_h / zoom
        cx = src_w * (0.45 + 0.10 * s)
        cy = src_h * 0.50
    else:
        zoom = (1.00 + 0.14 * s) * v_boost
        crop_w = src_w / zoom
        crop_h = src_h / zoom
        cx = src_w * 0.50
        cy = src_h * (0.50 - 0.015 * s)

    if abs(angle_rad) > 1e-4:
        margin = 1.0 + abs(math.sin(angle_rad)) * max(out_ratio, 1.0 / max(0.2, out_ratio))
        crop_w = min(crop_w, src_w / margin)
        crop_h = min(crop_h, src_h / margin)
    half_w = crop_w * 0.5
    half_h = crop_h * 0.5
    cx = max(half_w, min(src_w - half_w, cx))
    cy = max(half_h, min(src_h - half_h, cy))

    sx = crop_w / float(out_w)
    sy = crop_h / float(out_h)
    cos_a = math.cos(angle_rad)
    sin_a = math.sin(angle_rad)

    a = sx * cos_a
    b = -sy * sin_a
    d = sx * sin_a
    e = sy * cos_a
    ou = out_w * 0.5
    ov = out_h * 0.5
    c = cx - a * ou - b * ov
    f = cy - d * ou - e * ov
    return (a, b, c, d, e, f)
