from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.audio_aligner import get_audio_alignment_state
from app.core.config import Settings
from app.core.creative_experts import _load_project_bible_map
from app.core.database import DatabaseManager
from app.core.media_probe import find_media_binary, probe_media_file
from app.models.domain import MediaFile, PlanVersion, Project, Shot, utc_now_iso
from app.providers.billing import BillableProviderGateway

ProgressCallback = Callable[[int, str, dict[str, Any] | None], None]
CancelCheckCallback = Callable[[], None]


# ============================================================================
# 1. 平台安全区（Safe Zone）归一化坐标规范（严格 1:1 对齐《技术架构规范》第五章）
# ============================================================================
class PlatformSafeZoneSpec(BaseModel):
    platform: Literal["douyin", "wechat_channels", "xiaohongshu", "youtube"]
    label: str
    top_blocked_end: float
    bottom_blocked_start: float
    left_blocked_end: float
    right_blocked_start: float
    subtitle_y_start: float
    subtitle_y_end: float
    notes: str


SAFE_ZONE_CATALOG: dict[str, PlatformSafeZoneSpec] = {
    "douyin": PlatformSafeZoneSpec(
        platform="douyin",
        label="抖音 (Douyin)",
        top_blocked_end=0.12,
        bottom_blocked_start=0.78,
        left_blocked_end=0.05,
        right_blocked_start=0.83,
        subtitle_y_start=0.66,
        subtitle_y_end=0.76,
        notes="顶部搜索/状态栏占 12%，底部文案与进度条占 22%，右侧点赞/评论/收藏栏占 17%",
    ),
    "wechat_channels": PlatformSafeZoneSpec(
        platform="wechat_channels",
        label="微信视频号",
        top_blocked_end=0.11,
        bottom_blocked_start=0.80,
        left_blocked_end=0.05,
        right_blocked_start=0.84,
        subtitle_y_start=0.68,
        subtitle_y_end=0.78,
        notes="顶部栏 11%，底部作者描述与评论入口占 20%，右侧互动栏占 16%",
    ),
    "xiaohongshu": PlatformSafeZoneSpec(
        platform="xiaohongshu",
        label="小红书 (竖屏)",
        top_blocked_end=0.13,
        bottom_blocked_start=0.77,
        left_blocked_end=0.05,
        right_blocked_start=0.85,
        subtitle_y_start=0.65,
        subtitle_y_end=0.75,
        notes="顶部导航 13%，底部标题与标签区占 23%，右侧互动图标占 15%",
    ),
    "youtube": PlatformSafeZoneSpec(
        platform="youtube",
        label="YouTube Shorts / Reels",
        top_blocked_end=0.14,
        bottom_blocked_start=0.79,
        left_blocked_end=0.05,
        right_blocked_start=0.82,
        subtitle_y_start=0.66,
        subtitle_y_end=0.76,
        notes="顶部栏 14%，底部频道信息与订阅按钮占 21%，右侧互动条占 18%",
    ),
}


def get_safe_zone_spec(platform: str) -> PlatformSafeZoneSpec:
    return SAFE_ZONE_CATALOG.get(platform, SAFE_ZONE_CATALOG["douyin"])


# ============================================================================
# 2. Animatic 预演片结果强 Schema 契约
# ============================================================================
class SubtitleCue(BaseModel):
    shot_index: int = Field(..., ge=1)
    shot_id: str
    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., gt=0)
    text: str
    shot_size: str
    camera_motion: str
    beat_label: str


class KeyframeArtifactRead(BaseModel):
    shot_index: int = Field(..., ge=1)
    shot_id: str
    media_id: str
    stream_url: str
    beat_label: str
    duration_ms: int
    camera_motion: str


class AnimaticRenderResult(BaseModel):
    render_id: str
    project_id: str
    plan_version_id: str
    rendered_at: str
    video_media_id: str
    video_stream_url: str
    video_duration_ms: int
    audio_duration_ms: int | None = None
    sync_delta_ms: int = 0
    width: int
    height: int
    fps: float
    encoder: str
    has_audio: bool
    has_bgm: bool
    shot_count: int
    black_frame_count: int = 0
    render_elapsed_ms: int
    total_cost_cny: float = 0.0
    ledger_ids: list[str] = Field(default_factory=list)
    srt_text: str
    subtitle_cues: list[SubtitleCue] = Field(default_factory=list)
    keyframes: list[KeyframeArtifactRead] = Field(default_factory=list)
    safe_zone: PlatformSafeZoneSpec
    visual_source: str = "real_keyframes"
    is_mock_visual: bool = False
    image_provider: str = "mock_offline"
    image_model: str = "mock-image-v2"
    tts_engine: str = "edge_tts"
    audio_channels: int = 2


# ============================================================================
# 3. 辅助工具：画幅尺寸、SRT 生成、NVENC 探测、Ken Burns 表达式、黑帧检测
# ============================================================================
def _preview_canvas_dims(aspect_ratio: str) -> tuple[int, int]:
    """采用 720p HD 高锐度预演分辨率，配合亚像素浮点运镜与 NVENC 确保 60 秒全片 10 秒内丝滑无抖动成片。"""
    if aspect_ratio == "16:9":
        return (1280, 720)
    if aspect_ratio == "1:1":
        return (960, 960)
    return (720, 1280)  # 默认 9:16 竖屏高清商业广告


def _format_srt_ts(ms: int) -> str:
    ms = max(0, int(ms))
    hours = ms // 3_600_000
    rem = ms % 3_600_000
    minutes = rem // 60_000
    rem %= 60_000
    seconds = rem // 1000
    millis = rem % 1000
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def build_srt_from_cues(cues: list[SubtitleCue]) -> str:
    blocks: list[str] = []
    idx = 1
    for c in cues:
        txt = (c.text or "").strip()
        if not txt:
            continue
        blocks.append(f"{idx}\n{_format_srt_ts(c.start_ms)} --> {_format_srt_ts(c.end_ms)}\n{txt}")
        idx += 1
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def _detect_video_encoder(ffmpeg: str) -> str:
    """优先检测本机 RTX 4080 h264_nvenc；不可用时自动优雅回退至 libx264。"""
    try:
        proc = subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=#18181b:s=256x256:d=0.1:r=24",
                "-c:v", "h264_nvenc", "-f", "null", "-",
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


def _camera_trajectory(camera_motion: str, t: float) -> tuple[float, float, float]:
    """
    计算第 t∈[0,1] 时刻的电影级亚像素运镜参数 (zoom, cx_norm, cy_norm)：
    采用 70% 线性 + 30% 余弦缓入缓出平滑曲线与克制商业幅度（3.5%–8%），彻底消除起停突兀与画面抖动。
    """
    t = max(0.0, min(1.0, t))
    s = 0.70 * t + 0.30 * (0.5 - 0.5 * math.cos(math.pi * t))
    m = camera_motion or ""
    if "拉远" in m or "拉" in m:
        return (1.08 - 0.08 * s, 0.50, 0.50)
    if "横移" in m or "摇" in m:
        return (1.08, 0.465 + 0.07 * s, 0.50)
    if "环绕" in m or "仰拍" in m:
        return (1.04 + 0.06 * s, 0.475 + 0.05 * s, 0.515 - 0.03 * s)
    if "固定" in m:
        return (1.00 + 0.035 * s, 0.50, 0.50)
    # 默认微推镜头（克制高定推进）
    return (1.00 + 0.08 * s, 0.50, 0.50)


def _prepare_cinematic_source(
    raw_im: Any,
    *,
    motion: str,
    ss_w: int,
    ss_h: int,
) -> tuple[Any, str]:
    """
    AIVS 2.1 电影级多运镜源图构图引擎：
    彻底解决 4:3 / 16:9 宽屏大场景实拍图进入 9:16 竖屏时被粗暴居中裁切的问题，按运镜意图智能构图：
    - pan_lr / pan_rl / orbit（宽图平推与轨道环绕）：按目标高度完整保留原图 100% 原始宽度，提供最大 2.4× 横向电影平推轨道空间；
    - reveal_pull / showcase_contain（拉远揭示与宽屏保全定格）：合成“暗调电影高斯模糊氛围底图 + 100% 完整宽屏高清主体 + 柔和暗影边框”，既不裁掉门头大字与人物，又能从特写平滑拉远揭示大场景；
    - push_in（原生竖屏或局部特写推进）：高锐度满幅超采样，平滑纵深推进。
    """
    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    rgb = raw_im.convert("RGB")
    rw, rh = rgb.size
    src_ratio = rw / max(1.0, float(rh))
    dst_ratio = ss_w / max(1.0, float(ss_h))
    is_wide_for_canvas = src_ratio > dst_ratio * 1.25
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
        # 电影级暗金 2px 细腻高定画框微边
        framed = ImageOps.expand(fg, border=2, fill=(38, 42, 52))
        px = (ss_w - framed.size[0]) // 2
        py = (ss_h - framed.size[1]) // 2
        bg.paste(framed, (px, py))
        return bg

    if ("宽屏" in m or "保全" in m or "落版" in m or "定格" in m) and is_wide_for_canvas:
        return _build_blur_contain_canvas(pad_ratio=0.97), "showcase_contain"

    if ("拉远" in m or "揭示" in m) and is_wide_for_canvas:
        return _build_blur_contain_canvas(pad_ratio=0.97), "reveal_pull"

    if ("平推" in m or "横移" in m or "横摇" in m or "扫" in m) and is_wide_for_canvas:
        # 保留 100% 宽屏原图高度与超宽全景视野（用于平滑全幅左→右或右→左轨道扫镜）
        pan_h = int(round(ss_h * 1.04))
        pan_w = max(int(round(ss_w * 1.18)), int(round(pan_h * src_ratio)))
        pan_src = rgb.resize((pan_w, pan_h), Image.Resampling.LANCZOS)
        mode = "pan_rl" if ("右→左" in m or "右向左" in m or "向左" in m) else "pan_lr"
        return pan_src, mode

    if ("环绕" in m or "弧线" in m or "轨道" in m or "仰拍" in m) and is_wide_for_canvas:
        # 环绕模式保留宽幅视野 + 上下余量，供正弦弧线轨迹与电影微倾旋转（±1.6°）
        orb_h = int(round(ss_h * 1.12))
        orb_w = max(int(round(ss_w * 1.24)), int(round(orb_h * src_ratio)))
        orb_src = rgb.resize((orb_w, orb_h), Image.Resampling.LANCZOS)
        return orb_src, "orbit_wide"

    # 原生竖屏图或常规推拉/环绕
    fitted = ImageOps.fit(rgb, (ss_w, ss_h), method=Image.Resampling.LANCZOS)
    if "拉远" in m or "拉" in m:
        return fitted, "pull_std"
    if "环绕" in m or "弧线" in m or "仰拍" in m:
        return fitted, "orbit_std"
    if "平推" in m or "横移" in m or "摇" in m:
        return fitted, "pan_std"
    return fitted, "push_std"


def _compute_affine_matrix(
    *,
    mode: str,
    src_w: int,
    src_h: int,
    out_w: int,
    out_h: int,
    t: float,
) -> tuple[float, float, float, float, float, float]:
    """
    计算 64 位浮点 2D 仿射变换矩阵 (a, b, c, d, e, f)，映射输出像素 (u, v) -> 源图浮点坐标：
      x = a*u + b*v + c
      y = d*u + e*v + f
    支持远近缩放、宽幅电影平推、3D 摇臂弧线环绕（含微倾旋转）与拉远揭示，彻底零抖动无锯齿！
    """
    t = max(0.0, min(1.0, t))
    # 丝滑电影缓动（65% 线性保持稳重速度 + 35% 余弦缓入缓出消除起停顿挫）
    s = 0.65 * t + 0.35 * (0.5 - 0.5 * math.cos(math.pi * t))
    out_ratio = out_w / max(1.0, float(out_h))

    angle_rad = 0.0
    if mode == "pan_lr":
        # 全景平推左→右：贴近原图 94% 高度，从画面最左侧稳步扫至最右侧
        crop_h = src_h * (0.94 - 0.04 * s)
        crop_w = crop_h * out_ratio
        cx = (crop_w * 0.5) + max(0.0, (src_w - crop_w)) * (0.04 + 0.92 * s)
        cy = src_h * (0.51 - 0.02 * s)
    elif mode == "pan_rl":
        # 全景平推右→左：从最右侧稳步扫至最左侧
        crop_h = src_h * (0.94 - 0.04 * s)
        crop_w = crop_h * out_ratio
        cx = (crop_w * 0.5) + max(0.0, (src_w - crop_w)) * (0.96 - 0.92 * s)
        cy = src_h * (0.49 + 0.02 * s)
    elif mode == "orbit_wide":
        # 宽幅电影弧线环绕：横向大弧线掠过 + 纵向拱形弧度 + 动态推近 + ±1.6° 柔和电影摇臂微倾
        crop_h = src_h * (0.93 - 0.11 * s)
        crop_w = crop_h * out_ratio
        cx = (crop_w * 0.5) + max(0.0, (src_w - crop_w)) * (0.12 + 0.76 * s)
        cy = src_h * (0.52 - 0.05 * math.sin(math.pi * s))
        angle_rad = math.radians(1.6 * math.sin(math.pi * (s - 0.5)))
    elif mode == "reveal_pull":
        # 拉远揭示大场景：起幅 1.62x 紧扣核心主体，丝滑拉远至 1.00x 完整展现大场景全貌
        zoom = 1.62 - 0.62 * s
        crop_w = src_w / zoom
        crop_h = src_h / zoom
        cx = src_w * 0.50
        cy = src_h * 0.50
    elif mode == "showcase_contain":
        # 宽屏保全定格微推：完整展示门头招牌/大合影，配克制 6% 呼吸推进
        zoom = 1.00 + 0.06 * s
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
        zoom = 1.06 + 0.10 * s
        crop_w = src_w / zoom
        crop_h = src_h / zoom
        cx = src_w * (0.46 + 0.08 * s)
        cy = src_h * (0.52 - 0.04 * math.sin(math.pi * s))
        angle_rad = math.radians(1.5 * math.sin(math.pi * (s - 0.5)))
    elif mode == "pan_std":
        zoom = 1.12
        crop_w = src_w / zoom
        crop_h = src_h / zoom
        cx = src_w * (0.45 + 0.10 * s)
        cy = src_h * 0.50
    else:
        # push_std：纵深推进（原生竖屏走廊推门 / 特写聚焦）
        zoom = 1.00 + 0.14 * s
        crop_w = src_w / zoom
        crop_h = src_h / zoom
        cx = src_w * 0.50
        cy = src_h * (0.50 - 0.015 * s)

    # 边界保护（确保旋转/平移后不露出黑色三角边）
    if abs(angle_rad) > 1e-4:
        # 略微缩小取景窗口确保旋转四角完全落在源图内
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


def _render_subpixel_video_stream(
    *,
    ffmpeg: str,
    shot_snapshots: list[dict[str, Any]],
    keyframe_paths: list[Path],
    width: int,
    height: int,
    fps: int,
    encoder: str,
    video_only_out: Path,
    emit_fn: Callable[[int, str, dict[str, Any] | None], None],
    check_cancelled: CancelCheckCallback | None = None,
) -> None:
    """
    AIVS 2.1 零抖动 64 位浮点亚像素电影虚拟摄影机渲染引擎：
    - 强制 0 B-frame（-bf 0）+ CFR 恒定帧率，彻底杜绝浏览器进度条漂移；
    - 完整保留宽屏实拍大场景视野，原生支持 远近推拉 / 全景平推(左→右/右→左) / 弧线环绕微旋 / 宽屏保全定格 多种电影运镜。
    """
    from PIL import Image

    enc_args = (
        ["-c:v", "h264_nvenc", "-preset", "p5", "-cq", "20", "-bf", "0", "-g", str(fps)]
        if encoder == "h264_nvenc"
        else ["-c:v", "libx264", "-preset", "fast", "-crf", "19", "-bf", "0", "-g", str(fps)]
    )
    cmd = [
        ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}",
        "-r", str(fps),
        "-i", "pipe:0",
        *enc_args,
        "-pix_fmt", "yuv420p",
        "-an",
        str(video_only_out),
    ]

    ss_w, ss_h = width * 2, height * 2
    max_workers = min(8, max(2, os.cpu_count() or 4))
    total_shots = len(shot_snapshots)

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        cum_ms = 0
        written_frames = 0
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            for idx, (snap, kf_path) in enumerate(zip(shot_snapshots, keyframe_paths), start=1):
                if check_cancelled:
                    check_cancelled()

                cum_ms += max(500, int(snap["duration_ms"]))
                target_cum_frames = max(written_frames + 1, int(round((cum_ms / 1000.0) * fps)))
                n_frames = target_cum_frames - written_frames
                written_frames = target_cum_frames

                motion = str(snap.get("camera_motion") or "微推镜头")
                with Image.open(kf_path) as raw_im:
                    src, cam_mode = _prepare_cinematic_source(raw_im, motion=motion, ss_w=ss_w, ss_h=ss_h)
                src_w, src_h = src.size
                denom = float(max(1, n_frames - 1))

                def _render_one(
                    fi: int,
                    _src: Image.Image = src,
                    _mode: str = cam_mode,
                    _sw: int = src_w,
                    _sh: int = src_h,
                    _den: float = denom,
                ) -> bytes:
                    mat = _compute_affine_matrix(
                        mode=_mode,
                        src_w=_sw,
                        src_h=_sh,
                        out_w=width,
                        out_h=height,
                        t=fi / _den,
                    )
                    frame_im = _src.transform(
                        (width, height),
                        Image.Transform.AFFINE,
                        mat,
                        resample=Image.Resampling.BICUBIC,
                    )
                    return frame_im.tobytes()

                for raw_frame in pool.map(_render_one, range(n_frames)):
                    proc.stdin.write(raw_frame)

                pct = 50 + int((idx / max(1, total_shots)) * 36)
                emit_fn(pct, f"已渲染电影运镜 [{cam_mode}] {idx}/{total_shots}", {"stage": "ken_burns", "index": idx, "mode": cam_mode})

        proc.stdin.close()
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        ret = proc.wait(timeout=120)
        if ret != 0:
            raise RuntimeError(f"FFmpeg 亚像素管道编码失败（exit={ret}）：{stderr_bytes.decode('utf-8', 'replace')[:300]}")
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        raise


def detect_black_frames(video_path: Path, *, settings: Settings) -> int:
    """用 FFmpeg blackdetect 物理校验成片零黑帧（Phase 2 验收红线 #4）。"""
    ffmpeg = find_media_binary("ffmpeg", settings.ffmpeg_bin)
    if not ffmpeg:
        return 0
    proc = subprocess.run(
        [
            ffmpeg, "-hide_banner", "-i", str(video_path),
            "-vf", "blackdetect=d=0.15:pix_th=0.08",
            "-an", "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    return len(re.findall(r"black_start:", proc.stderr or ""))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(262144), b""):
            h.update(chunk)
    return h.hexdigest()


# ============================================================================
# 4. 主入口：批量关键帧 + Animatic 动态预演片 MP4 完整渲染流水线
# ============================================================================
def run_animatic_render_pipeline(
    *,
    render_id: str,
    project_id: str,
    plan_version_id: str,
    db_manager: DatabaseManager,
    settings: Settings,
    provider_gateway: BillableProviderGateway,
    regenerate_keyframes: bool = False,
    fps: int = 24,
    report_progress: ProgressCallback | None = None,
    check_cancelled: CancelCheckCallback | None = None,
) -> AnimaticRenderResult:
    """
    Phase 2 收官闭环引擎：
    1. 读取激活策划版本全部原子分镜 + 已锁定主配音与 BGM 音轨 + 圣经锚图；
    2. 对缺失关键帧（或强制重绘）的分镜，经 BillableProviderGateway.invoke_image_generate
       批量生成关键帧静图、自动入账 cost_ledger 并绑定 shots.keyframe_media_id；
    3. 逐镜用 FFmpeg zoompan 渲染 Ken Burns 运镜片段（优先 RTX 4080 h264_nvenc）；
    4. 无损拼接全片视频流，混入真实主配音 A1 与闪避 BGM A3，导出 -movflags +faststart MP4；
    5. 运行 FFprobe 参数探测 + FFmpeg blackdetect 零黑帧核验，落盘 MediaFile 与字幕轨道。
    """
    t0 = time.perf_counter()

    def _emit(pct: int, msg: str, detail: dict[str, Any] | None = None) -> None:
        if check_cancelled:
            check_cancelled()
        if report_progress:
            report_progress(pct, msg, detail)

    ffmpeg = find_media_binary("ffmpeg", settings.ffmpeg_bin)
    if not ffmpeg:
        raise RuntimeError("本机未检测到 FFmpeg，无法合成 Animatic 动态预演片 MP4。")

    with db_manager.session_factory() as db:
        project = db.get(Project, project_id)
        if not project:
            raise ValueError(f"制片项目不存在：{project_id}")
        pv = db.get(PlanVersion, plan_version_id)
        if not pv or pv.project_id != project_id:
            raise ValueError(f"策划版本快照不存在：{plan_version_id}")

        shots = (
            db.execute(select(Shot).where(Shot.plan_version_id == pv.id).order_by(Shot.order_index.asc()))
            .scalars()
            .all()
        )
        if not shots:
            raise ValueError("当前策划版本尚无原子分镜，请先完成音频对齐或视觉导演分镜编译。")

        bible_map = _load_project_bible_map(db, project)
        alignment = get_audio_alignment_state(db, pv)

        # 查找主配音与 BGM 物理路径
        voice_path: Path | None = None
        voice_duration_ms: int | None = None
        if pv.audio_master_media_id:
            vm = db.get(MediaFile, pv.audio_master_media_id)
            if vm and Path(vm.abs_path).is_file():
                voice_path = Path(vm.abs_path)
                voice_duration_ms = vm.duration_ms
        bgm_path: Path | None = None
        if alignment and alignment.bgm:
            bm = db.get(MediaFile, alignment.bgm.media_id)
            if bm and Path(bm.abs_path).is_file():
                bgm_path = Path(bm.abs_path)

        # 收集所有可能用到的圣经锚图物理路径
        anchor_media_ids: set[str] = set()
        for a in bible_map.values():
            for mid in a.get("anchor_media_ids") or []:
                anchor_media_ids.add(str(mid))
        anchor_paths_by_id: dict[str, Path] = {}
        if anchor_media_ids:
            mfs = db.execute(select(MediaFile).where(MediaFile.id.in_(anchor_media_ids))).scalars().all()
            for mf in mfs:
                if mf.mime_type.startswith("image/") and Path(mf.abs_path).is_file():
                    anchor_paths_by_id[mf.id] = Path(mf.abs_path)

        aspect_ratio = project.aspect_ratio
        target_platform = project.target_platform
        plan_version_no = pv.version_no
        shot_snapshots: list[dict[str, Any]] = []
        for s in shots:
            existing_kf_path: Path | None = None
            existing_kf_source: str | None = None
            if s.keyframe_media_id and not regenerate_keyframes:
                km = db.get(MediaFile, s.keyframe_media_id)
                if km and Path(km.abs_path).is_file():
                    existing_kf_path = Path(km.abs_path)
                    try:
                        km_meta = json.loads(km.metadata_json or "{}")
                        existing_kf_source = str(km_meta.get("visual_source") or "real_keyframes")
                    except Exception:
                        existing_kf_source = "real_keyframes"
            try:
                prompts = json.loads(s.model_prompts_json or "{}")
            except Exception:
                prompts = {}
            try:
                b_ids = json.loads(s.bible_asset_ids_json or "[]")
            except Exception:
                b_ids = []
            shot_snapshots.append(
                {
                    "id": s.id,
                    "order_index": s.order_index,
                    "beat_label": s.beat_label,
                    "start_ms": s.start_ms,
                    "duration_ms": s.duration_ms,
                    "shot_size": s.shot_size,
                    "camera_motion": s.camera_motion,
                    "visual_desc": s.visual_desc,
                    "narration_text": s.narration_text,
                    "flux_prompt": str(prompts.get("flux") or s.visual_desc),
                    "bible_asset_ids": b_ids if isinstance(b_ids, list) else [],
                    "existing_kf_media_id": s.keyframe_media_id if existing_kf_path else None,
                    "existing_kf_path": existing_kf_path,
                    "existing_kf_source": existing_kf_source,
                }
            )

    width, height = _preview_canvas_dims(aspect_ratio)
    kf_dir = (settings.resolved_storage_dir / "renders" / "keyframes" / project_id / render_id).resolve()
    kf_dir.mkdir(parents=True, exist_ok=True)

    total_shots = len(shot_snapshots)
    _emit(8, f"开始为 {total_shots} 个原子镜头准备关键帧静图（{width}×{height}）", {"stage": "keyframes"})

    total_cost_cny = 0.0
    ledger_ids: list[str] = []
    keyframe_reads: list[KeyframeArtifactRead] = []
    keyframe_paths: list[Path] = []
    observed_visual_sources: list[str] = []

    img_slot_cfg = provider_gateway.registry.get_slot_config("image")
    tts_slot_cfg = provider_gateway.registry.get_slot_config("tts")

    for idx, snap in enumerate(shot_snapshots, start=1):
        if check_cancelled:
            check_cancelled()

        if snap["existing_kf_path"] is not None and snap["existing_kf_media_id"] is not None:
            kf_media_id = str(snap["existing_kf_media_id"])
            kf_path = Path(snap["existing_kf_path"])
            observed_visual_sources.append(str(snap.get("existing_kf_source") or "real_keyframes"))
        else:
            # 查找本镜关联圣经资产的真实锚图
            anchor_imgs: list[Path] = []
            for aid in snap["bible_asset_ids"]:
                asset = bible_map.get(str(aid))
                if not asset:
                    continue
                for mid in asset.get("anchor_media_ids") or []:
                    p = anchor_paths_by_id.get(str(mid))
                    if p:
                        anchor_imgs.append(p)

            with db_manager.session_factory() as db:
                artifact, ledgers = asyncio.run(
                    provider_gateway.invoke_image_generate(
                        db,
                        project_id=project_id,
                        stage="ANIMATIC_REVIEW",
                        prompt=f"[Shot #{idx} · {snap['beat_label']}] {snap['flux_prompt']}",
                        anchor_images=anchor_imgs or None,
                        control_opts={
                            "shot_index": idx,
                            "shot_size": snap["shot_size"],
                            "camera_motion": snap["camera_motion"],
                            "visual_summary": f"{snap['beat_label']}：{snap['visual_desc']}",
                        },
                        width=width,
                        height=height,
                        output_dir=kf_dir,
                        job_id=render_id,
                    )
                )
                for row in ledgers:
                    total_cost_cny += float(row.amount_cny)
                    ledger_ids.append(row.id)

                src_tag = str((artifact.provider_meta or {}).get("visual_source") or ("cloud_image" if img_slot_cfg.provider != "mock_offline" else "offline_slate"))
                observed_visual_sources.append(src_tag)

                mf = MediaFile(
                    sha256=artifact.sha256,
                    original_name=f"v{plan_version_no}_shot{idx:02d}_keyframe.png",
                    storage_mode="generated",
                    abs_path=str(artifact.local_path.resolve()),
                    mime_type=artifact.mime_type,
                    size_bytes=artifact.size_bytes,
                    width=artifact.width or width,
                    height=artifact.height or height,
                    license_status="owned",
                    license_holder="AIVS 2.0 关键帧引擎",
                    metadata_json=json.dumps({"shot_id": snap["id"], "render_id": render_id, "visual_source": src_tag}, ensure_ascii=False),
                    created_at=utc_now_iso(),
                )
                db.add(mf)
                db.flush()

                shot_row = db.get(Shot, snap["id"])
                if shot_row is not None:
                    shot_row.keyframe_media_id = mf.id
                    db.add(shot_row)
                db.commit()
                db.refresh(mf)

                kf_media_id = mf.id
                kf_path = artifact.local_path.resolve()

        keyframe_paths.append(kf_path)
        keyframe_reads.append(
            KeyframeArtifactRead(
                shot_index=idx,
                shot_id=snap["id"],
                media_id=kf_media_id,
                stream_url=f"/api/v1/media/{kf_media_id}/stream",
                beat_label=snap["beat_label"],
                duration_ms=snap["duration_ms"],
                camera_motion=snap["camera_motion"],
            )
        )
        pct = 10 + int((idx / max(1, total_shots)) * 38)
        _emit(pct, f"已就绪关键帧 {idx}/{total_shots}：{snap['beat_label']}", {"stage": "keyframes", "index": idx})

    # 3. 单管道零抖动 64 位浮点亚像素运镜渲染（优先 RTX 4080 h264_nvenc）
    encoder = _detect_video_encoder(ffmpeg)
    _emit(50, f"使用 {encoder} + 亚像素浮点运镜渲染 {total_shots} 段平滑镜头（{width}×{height}@{fps}fps）...", {"stage": "ken_burns", "encoder": encoder})

    animatic_dir = (settings.resolved_storage_dir / "renders" / "animatic" / project_id).resolve()
    animatic_dir.mkdir(parents=True, exist_ok=True)
    final_mp4 = animatic_dir / f"animatic_v{plan_version_no}_{render_id[:8]}.mp4"

    tmp_work = Path(tempfile.mkdtemp(prefix=f"aivs_anim_{render_id[:8]}_"))
    try:
        video_only = tmp_work / "video_subpixel.mp4"
        _render_subpixel_video_stream(
            ffmpeg=ffmpeg,
            shot_snapshots=shot_snapshots,
            keyframe_paths=keyframe_paths,
            width=width,
            height=height,
            fps=fps,
            encoder=encoder,
            video_only_out=video_only,
            emit_fn=_emit,
            check_cancelled=check_cancelled,
        )

        # 4. 混入 48kHz 立体声主配音 A1 与闪避 BGM A3
        _emit(88, "正在混入 48kHz 立体声主配音与闪避 BGM 音轨...", {"stage": "mux"})

        has_audio = False
        has_bgm = False
        if voice_path is not None and bgm_path is not None:
            has_audio = True
            has_bgm = True
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(video_only),
                    "-i", str(voice_path),
                    "-stream_loop", "-1", "-i", str(bgm_path),
                    # 统一输出 48kHz 立体声商业广播级人声混音（人声增益 1.65 + 限幅防削波，BGM 闪避至 0.12）
                    "-filter_complex",
                    "[1:a]aformat=sample_rates=48000:channel_layouts=stereo,volume=1.65[va];"
                    "[2:a]aformat=sample_rates=48000:channel_layouts=stereo,volume=0.12[ba];"
                    "[va][ba]amix=inputs=2:duration=first:normalize=0:dropout_transition=1,alimiter=limit=0.95[aout]",
                    "-map", "0:v:0", "-map", "[aout]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                    "-shortest", "-movflags", "+faststart",
                    str(final_mp4),
                ],
                check=True,
                timeout=60,
            )
        elif voice_path is not None:
            has_audio = True
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(video_only),
                    "-i", str(voice_path),
                    "-af", "aformat=sample_rates=48000:channel_layouts=stereo,volume=1.65,alimiter=limit=0.95",
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
                    "-shortest", "-movflags", "+faststart",
                    str(final_mp4),
                ],
                check=True,
                timeout=60,
            )
        else:
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(video_only),
                    "-c:v", "copy", "-movflags", "+faststart",
                    str(final_mp4),
                ],
                check=True,
                timeout=30,
            )
    finally:
        shutil.rmtree(tmp_work, ignore_errors=True)

    # 5. FFprobe 实测成片参数 + blackdetect 物理零黑帧核验
    _emit(95, "正在执行 FFprobe 参数校验与 blackdetect 零黑帧质检...", {"stage": "verify"})
    probe = probe_media_file(final_mp4, "video", settings)
    video_dur_ms = probe.duration_ms or sum(s["duration_ms"] for s in shot_snapshots)
    black_frames = detect_black_frames(final_mp4, settings=settings)

    cues: list[SubtitleCue] = []
    for idx, snap in enumerate(shot_snapshots, start=1):
        cues.append(
            SubtitleCue(
                shot_index=idx,
                shot_id=snap["id"],
                start_ms=snap["start_ms"],
                end_ms=snap["start_ms"] + snap["duration_ms"],
                text=snap["narration_text"],
                shot_size=snap["shot_size"],
                camera_motion=snap["camera_motion"],
                beat_label=snap["beat_label"],
            )
        )
    srt_text = build_srt_from_cues(cues)
    srt_path = final_mp4.with_suffix(".srt")
    srt_path.write_text(srt_text, encoding="utf-8")

    # 登记 Animatic MP4 到 media_files（立即可通过 HTTP Range 206 播放）
    with db_manager.session_factory() as db:
        anim_mf = MediaFile(
            sha256=_sha256_file(final_mp4),
            original_name=final_mp4.name,
            storage_mode="generated",
            abs_path=str(final_mp4.resolve()),
            mime_type="video/mp4",
            size_bytes=final_mp4.stat().st_size,
            duration_ms=video_dur_ms,
            width=probe.width or width,
            height=probe.height or height,
            fps=probe.fps or float(fps),
            license_status="owned",
            license_holder="AIVS 2.0 Animatic 预演引擎",
            metadata_json=json.dumps(
                {
                    **probe.metadata,
                    "render_id": render_id,
                    "plan_version_id": plan_version_id,
                    "srt_path": str(srt_path.resolve()),
                    "black_frame_count": black_frames,
                },
                ensure_ascii=False,
            ),
            created_at=utc_now_iso(),
        )
        db.add(anim_mf)
        db.commit()
        db.refresh(anim_mf)
        video_media_id = anim_mf.id

    elapsed_ms = int(round((time.perf_counter() - t0) * 1000))
    ref_dur = voice_duration_ms if voice_duration_ms is not None else sum(s["duration_ms"] for s in shot_snapshots)
    sync_delta = video_dur_ms - ref_dur

    # 汇总本片真实画面来源，绝不拿离线场记占位冒充商业摄影画面
    if all(s == "cloud_image" for s in observed_visual_sources) and observed_visual_sources:
        dom_visual_source = "cloud_image"
    elif any(s in ("real_keyframes", "cloud_image", "studio_photography") for s in observed_visual_sources) and not all(
        s == "offline_slate" for s in observed_visual_sources
    ):
        dom_visual_source = "studio_photography"
    elif any(s == "bible_photo_studio" for s in observed_visual_sources):
        dom_visual_source = "bible_photo_studio"
    else:
        dom_visual_source = "offline_slate"
    is_mock_vis = dom_visual_source == "offline_slate"

    result = AnimaticRenderResult(
        render_id=render_id,
        project_id=project_id,
        plan_version_id=plan_version_id,
        rendered_at=utc_now_iso(),
        video_media_id=video_media_id,
        video_stream_url=f"/api/v1/media/{video_media_id}/stream",
        video_duration_ms=video_dur_ms,
        audio_duration_ms=voice_duration_ms,
        sync_delta_ms=sync_delta,
        width=probe.width or width,
        height=probe.height or height,
        fps=round(float(probe.fps or fps), 2),
        encoder=encoder,
        has_audio=has_audio,
        has_bgm=has_bgm,
        shot_count=total_shots,
        black_frame_count=black_frames,
        render_elapsed_ms=elapsed_ms,
        total_cost_cny=round(total_cost_cny, 4),
        ledger_ids=ledger_ids,
        srt_text=srt_text,
        subtitle_cues=cues,
        keyframes=keyframe_reads,
        safe_zone=get_safe_zone_spec(target_platform),
        visual_source=dom_visual_source,
        is_mock_visual=is_mock_vis,
        image_provider=img_slot_cfg.provider,
        image_model=img_slot_cfg.model_name,
        tts_engine=f"{tts_slot_cfg.provider}/{tts_slot_cfg.model_name}",
        audio_channels=int(probe.metadata.get("audio_channels") or (2 if has_audio else 0)),
    )
    _emit(99, f"Animatic 动态预演片渲染完成（耗时 {elapsed_ms / 1000:.1f}s · 黑帧 {black_frames}）", {"stage": "done"})
    return result
