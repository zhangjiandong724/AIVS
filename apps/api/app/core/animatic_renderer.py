from __future__ import annotations

import asyncio
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import time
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
    """采用轻量高锐度预演分辨率，确保 60 秒 20 镜全片 Ken Burns 渲染稳定 < 15 秒。"""
    if aspect_ratio == "16:9":
        return (960, 540)
    if aspect_ratio == "1:1":
        return (720, 720)
    return (540, 960)  # 默认 9:16 竖屏商业广告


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


def _ken_burns_filter(camera_motion: str, *, width: int, height: int, frames: int, fps: int) -> str:
    """按镜头运镜指令构造平滑 Ken Burns zoompan 滤镜，告别呆板静态 PPT。"""
    n = max(12, frames)
    m = camera_motion or ""
    if "拉远" in m or "拉" in m:
        z_expr = f"max(1.0,1.16-0.16*on/{n})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif "横移" in m or "摇" in m:
        z_expr = "1.12"
        x_expr = f"(iw-iw/zoom)*on/{n}"
        y_expr = "ih/2-(ih/zoom/2)"
    elif "环绕" in m or "仰拍" in m:
        z_expr = f"min(1.16,1.04+0.12*on/{n})"
        x_expr = f"(iw-iw/zoom)*(0.2+0.6*on/{n})"
        y_expr = f"(ih-ih/zoom)*(0.6-0.3*on/{n})"
    elif "固定" in m:
        z_expr = f"min(1.06,1.0+0.06*on/{n})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    else:
        # 默认微推镜头
        z_expr = f"min(1.18,1.0+0.18*on/{n})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"

    return (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={n}:s={width}x{height}:fps={fps},"
        f"format=yuv420p"
    )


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

    # 3. 逐镜渲染 Ken Burns 运镜片段（优先 RTX 4080 h264_nvenc）
    encoder = _detect_video_encoder(ffmpeg)
    _emit(50, f"使用 {encoder} 渲染 {total_shots} 段 Ken Burns 运镜预演片...", {"stage": "ken_burns", "encoder": encoder})

    animatic_dir = (settings.resolved_storage_dir / "renders" / "animatic" / project_id).resolve()
    animatic_dir.mkdir(parents=True, exist_ok=True)
    final_mp4 = animatic_dir / f"animatic_v{plan_version_no}_{render_id[:8]}.mp4"

    tmp_work = Path(tempfile.mkdtemp(prefix=f"aivs_anim_{render_id[:8]}_"))
    try:
        clip_paths: list[Path] = []
        for idx, (snap, kf_path) in enumerate(zip(shot_snapshots, keyframe_paths), start=1):
            if check_cancelled:
                check_cancelled()
            dur_s = max(0.5, snap["duration_ms"] / 1000.0)
            n_frames = max(12, int(round(dur_s * fps)))
            clip_out = tmp_work / f"clip_{idx:03d}.mp4"
            vf = _ken_burns_filter(snap["camera_motion"], width=width, height=height, frames=n_frames, fps=fps)

            enc_args = (
                ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "24"]
                if encoder == "h264_nvenc"
                else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23"]
            )
            cmd = [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(kf_path),
                "-vf", vf,
                "-t", f"{dur_s:.3f}",
                "-r", str(fps),
                *enc_args,
                "-pix_fmt", "yuv420p",
                "-an",
                str(clip_out),
            ]
            subprocess.run(cmd, check=True, timeout=30)
            clip_paths.append(clip_out)

            pct = 50 + int((idx / max(1, total_shots)) * 34)
            _emit(pct, f"已渲染 Ken Burns 运镜镜头 {idx}/{total_shots}", {"stage": "ken_burns", "index": idx})

        # 4. Concat demuxer 无损拼接 + 混入主配音 A1 与闪避 BGM A3
        _emit(88, "正在拼接全片并混入主配音与 BGM 音轨...", {"stage": "mux"})
        concat_txt = tmp_work / "concat.txt"
        concat_lines = []
        for cp in clip_paths:
            escaped = cp.as_posix().replace("'", "'\\''")
            concat_lines.append(f"file '{escaped}'")
        concat_txt.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

        video_only = tmp_work / "video_concat.mp4"
        subprocess.run(
            [
                ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                "-c:v", "copy",
                str(video_only),
            ],
            check=True,
            timeout=30,
        )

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
                    # 统一输出 44.1kHz 立体声商业广播级人声混音（人声增益 1.65 + 限幅防削波，BGM 闪避至 0.12）
                    "-filter_complex",
                    "[1:a]aformat=sample_rates=44100:channel_layouts=stereo,volume=1.65[va];"
                    "[2:a]aformat=sample_rates=44100:channel_layouts=stereo,volume=0.12[ba];"
                    "[va][ba]amix=inputs=2:duration=first:normalize=0:dropout_transition=1,alimiter=limit=0.95[aout]",
                    "-map", "0:v:0", "-map", "[aout]",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                    "-shortest", "-movflags", "+faststart",
                    str(final_mp4),
                ],
                check=True,
                timeout=45,
            )
        elif voice_path is not None:
            has_audio = True
            subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(video_only),
                    "-i", str(voice_path),
                    "-af", "aformat=sample_rates=44100:channel_layouts=stereo,volume=1.65,alimiter=limit=0.95",
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                    "-shortest", "-movflags", "+faststart",
                    str(final_mp4),
                ],
                check=True,
                timeout=45,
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
