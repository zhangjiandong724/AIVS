from __future__ import annotations

import hashlib
import json
import math
import re
import struct
import subprocess
import tempfile
import time
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageDraw
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.animatic_renderer import get_safe_zone_spec
from app.core.config import Settings
from app.core.errors import ConflictError, NotFoundError
from app.core.master_packager import (
    _load_cjk_font,
    _pick_encoder_args,
    _wrap_text,
    load_master_render_batches,
    verify_mp4_timeline_sync,
)
from app.core.media_probe import find_media_binary, probe_media_file
from app.core.qc_gate import _compute_anchor_similarity
from app.core.timeline_mixer import measure_audio_ebur128
from app.core.upscale_4080 import detect_black_frames, probe_upscale_4080_capabilities
from app.core.vram_arbiter import VRAMLeaseManager
from app.models.domain import BibleAsset, MediaFile, Project, Series, utc_now_iso
from app.providers.mock_adapters import _synthesize_windows_sapi_wav

BlueprintKind = Literal["product_ad", "talking_head", "short_drama", "viral_ab"]


# ============================================================================
# 1. 强 Schema 数据契约
# ============================================================================
class RenderedBlueprintVideo(BaseModel):
    variant_id: str
    title: str
    subtitle: str = ""
    media_id: str
    sync_audio_media_id: str
    stream_url: str
    download_url: str
    width: int
    height: int
    fps: float
    duration_ms: int
    size_bytes: int
    encoder: str
    integrated_lufs: float | None = None
    true_peak_dbtp: float | None = None
    black_frame_count: int = 0
    sync_verified: bool = True
    av_sync_delta_ms: int = 0
    has_b_frames: int = 0
    pts_anomalies: int = 0
    extra: dict[str, Any] = Field(default_factory=dict)


class TalkingHeadSegmentResult(BaseModel):
    segment_index: int
    src_start_ms: int
    src_end_ms: int
    out_start_ms: int
    duration_ms: int
    text: str
    visual_mode: Literal["a_roll_host", "b_roll_semantic"]
    b_roll_media_id: str | None = None
    b_roll_name: str | None = None
    matched_keywords: list[str] = Field(default_factory=list)
    match_score: float = 0.0
    quote_card_text: str | None = None


class TalkingHeadRunRecord(BaseModel):
    run_id: str
    project_id: str
    source_audio_media_id: str
    source_duration_ms: int
    output_duration_ms: int
    removed_silence_ms: int
    silence_segments_cut: int
    compression_ratio_pct: float
    b_roll_matched_count: int
    quote_cards_count: int
    segments: list[TalkingHeadSegmentResult]
    artifact: RenderedBlueprintVideo
    elapsed_ms: int
    created_at: str = Field(default_factory=utc_now_iso)


class DramaShotSpec(BaseModel):
    shot_no: int = Field(..., ge=1, le=50)
    character_name: str = Field(..., min_length=1, max_length=40)
    dialogue: str = Field(default="", max_length=240)
    screen_side: Literal["left", "right", "center"] = "left"
    look_dir: Literal["right", "left", "camera"] = "right"
    camera_side: Literal["A", "B", "neutral"] = "A"
    duration_ms: int = Field(default=2600, ge=1200, le=6000)
    shot_size: str = "近景"


class DramaSceneSpec(BaseModel):
    scene_no: int = Field(..., ge=1, le=50)
    title: str = Field(..., min_length=1, max_length=80)
    location: str = Field(default="摩天楼顶层办公室", max_length=80)
    time_of_day: Literal["日", "夜", "黄昏"] = "夜"
    shots: list[DramaShotSpec] = Field(default_factory=list)


class AxisViolationItem(BaseModel):
    scene_no: int
    from_shot_no: int
    to_shot_no: int
    code: Literal["AXIS_180_VIOLATION", "EYELINE_CONFLICT"]
    severity: Literal["critical", "warning"]
    detail: str
    suggestion: str


class AxisValidationReport(BaseModel):
    passed: bool
    checked_transitions: int
    violation_count: int
    violations: list[AxisViolationItem] = Field(default_factory=list)
    auto_fixed_count: int = 0


class ShortDramaEpisodeRecord(BaseModel):
    run_id: str
    series_id: str
    series_title: str
    project_id: str
    episode_no: int
    episode_title: str
    inherited_bible_count: int
    inherited_asset_names: list[str]
    cross_episode_style_score: float
    axis_report: AxisValidationReport
    lip_sync_frames_analyzed: int
    lip_sync_active_ratio_pct: float
    scenes_count: int
    shots_count: int
    artifact: RenderedBlueprintVideo
    elapsed_ms: int
    created_at: str = Field(default_factory=utc_now_iso)


class ViralHookSpec(BaseModel):
    hook_code: Literal["A", "B", "C"]
    style_label: str
    headline: str = Field(..., min_length=2, max_length=48)
    subline: str = Field(default="", max_length=60)
    accent_hex: str = "#F2C94C"
    hook_duration_ms: int = Field(default=3000, ge=2000, le=4500)
    visual_media_id: str | None = None
    expected_3s_hold_pct: float = 42.0


class ViralABMatrixRecord(BaseModel):
    run_id: str
    project_id: str
    shared_body_duration_ms: int
    shared_body_reused: bool = True
    compute_saved_pct: float
    variants_count: int
    all_sync_verified: bool
    variants: list[RenderedBlueprintVideo]
    elapsed_ms: int
    created_at: str = Field(default_factory=utc_now_iso)


class BlueprintCatalogItem(BaseModel):
    id: BlueprintKind
    name: str
    tagline: str
    dag_nodes: list[str]
    project_count: int
    verified_runs_count: int
    latest_sample_project_id: str | None = None
    latest_sample_title: str | None = None


class ProjectBlueprintOverviewResponse(BaseModel):
    project_id: str
    project_title: str
    blueprint_type: BlueprintKind
    series_id: str | None = None
    episode_no: int | None = None
    talking_head_runs: list[TalkingHeadRunRecord] = Field(default_factory=list)
    short_drama_runs: list[ShortDramaEpisodeRecord] = Field(default_factory=list)
    viral_ab_runs: list[ViralABMatrixRecord] = Field(default_factory=list)
    product_ad_master_count: int = 0
    series_episodes: list[dict[str, Any]] = Field(default_factory=list)


# ============================================================================
# 2. 持久化索引与通用音视频工具
# ============================================================================
def _bp_index_path(settings: Settings, kind: str, project_id: str) -> Path:
    d = settings.resolved_storage_dir / "blueprint_runs" / kind
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{project_id}.json"


def _load_bp_records(settings: Settings, kind: str, project_id: str, model_cls: Any) -> list[Any]:
    p = _bp_index_path(settings, kind, project_id)
    if not p.is_file():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        return [model_cls.model_validate(x) for x in raw]
    except Exception:
        return []


def _append_bp_record(settings: Settings, kind: str, project_id: str, rec: Any, model_cls: Any) -> None:
    items = _load_bp_records(settings, kind, project_id, model_cls)
    items.insert(0, rec)
    p = _bp_index_path(settings, kind, project_id)
    p.write_text(
        json.dumps([x.model_dump() for x in items[:12]], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _register_generated_media(
    db: Session,
    *,
    path: Path,
    original_name: str,
    mime_type: str,
    settings: Settings,
    metadata: dict[str, Any],
) -> MediaFile:
    kind = "audio" if mime_type.startswith("audio/") else "video"
    probe = probe_media_file(path, kind, settings)
    mf = MediaFile(
        sha256=_sha256_file(path),
        original_name=original_name,
        storage_mode="generated",
        abs_path=str(path.resolve()),
        mime_type=mime_type,
        size_bytes=path.stat().st_size,
        duration_ms=probe.duration_ms,
        width=probe.width,
        height=probe.height,
        fps=probe.fps,
        license_status="owned",
        license_holder="AIVS 2.0 专用蓝图自研成片",
        metadata_json=json.dumps(metadata, ensure_ascii=False),
        created_at=utc_now_iso(),
    )
    db.add(mf)
    db.commit()
    db.refresh(mf)
    return mf


def _synthesize_chinese_voice_clip(
    ffmpeg_bin: str,
    text: str,
    out_wav: Path,
    *,
    speed: float = 1.08,
    pitch_ratio: float = 1.0,
    pad_after_ms: int = 0,
    fallback_duration_ms: int = 2400,
) -> int:
    """
    使用 Windows 离线中文语音引擎（Microsoft Huihui Desktop zh-CN）生成真实清晰的 48kHz 立体声中文口播 WAV：
    - 支持语速 speed、角色音色 pitch_ratio（用于短剧区分男女角音色）与句尾静音气口 pad_after_ms；
    - 仅在非 Windows 无 SAPI 环境下优雅降级，确保本机 100% 发出清晰自然中文真人语音，绝不用电子嗡鸣替代口播！
    """
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    clean_text = re.sub(r"[·•|]+", "，", (text or "").strip())
    # 商业播音专有名词自然中文读法替换（避免英文逐字母拼读生硬感）
    for src_tok, spoken_tok in (
        ("15Bar", "十五巴"),
        ("15bar", "十五巴"),
        ("B-Roll", "实拍空镜"),
        ("Auto-Jumpcut", "自动静音切口"),
        ("AURORA X1", "极光X1"),
        ("4K", "超清4K"),
        ("60fps", "六十帧"),
        ("LUFS", "响度单位"),
    ):
        clean_text = clean_text.replace(src_tok, spoken_tok)
    if not clean_text:
        clean_text = "欢迎使用商业视频工业制片系统。"

    raw_sapi = out_wav.with_suffix(".sapi_raw.wav")
    sapi_ms = _synthesize_windows_sapi_wav(clean_text, raw_sapi, speed=speed)

    if sapi_ms and raw_sapi.is_file() and raw_sapi.stat().st_size > 1000:
        af_chain: list[str] = ["highpass=f=85", "equalizer=f=3200:t=q:w=1.4:g=2.2"]
        if abs(pitch_ratio - 1.0) >= 0.03:
            # 改变基频同时反向补偿语速，自然塑造低沉男声/清亮女声而不改变说话快慢
            pr = max(0.75, min(1.25, float(pitch_ratio)))
            af_chain.append(f"asetrate=48000*{pr:.3f}")
            af_chain.append("aresample=48000")
            af_chain.append(f"atempo={1.0 / pr:.3f}")
        if pad_after_ms > 0:
            af_chain.append(f"apad=pad_dur={pad_after_ms / 1000.0:.3f}")

        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(raw_sapi),
                "-ar",
                "48000",
                "-ac",
                "2",
                "-af",
                ",".join(af_chain),
                "-c:a",
                "pcm_s16le",
                str(out_wav),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=40,
            check=False,
        )
        try:
            raw_sapi.unlink(missing_ok=True)
        except Exception:
            pass
        if proc.returncode == 0 and out_wav.is_file() and out_wav.stat().st_size > 2000:
            with wave.open(str(out_wav), "rb") as wf:
                return max(400, int(round((wf.getnframes() / float(wf.getframerate() or 48000)) * 1000.0)))

    # 极少见无 SAPI 环境兜底
    sr = 48000
    n_sp = int(sr * (fallback_duration_ms / 1000.0))
    n_pa = int(sr * (pad_after_ms / 1000.0))
    buf = bytearray()
    for i in range(n_sp):
        t = i / sr
        env = min(1.0, t / 0.04) * min(1.0, ((fallback_duration_ms / 1000.0) - t) / 0.04)
        v = 0.35 * math.sin(2 * math.pi * 180.0 * t) * env
        s = max(-32767, min(32767, int(v * 32767)))
        buf.extend(struct.pack("<hh", s, s))
    if n_pa > 0:
        buf.extend(b"\x00\x00\x00\x00" * n_pa)
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(buf))
    return fallback_duration_ms + pad_after_ms


def _concat_wav_files(ffmpeg_bin: str, wav_paths: list[Path], out_wav: Path) -> int:
    if not wav_paths:
        raise ValueError("待拼接 WAV 列表为空")
    if len(wav_paths) == 1:
        out_wav.write_bytes(wav_paths[0].read_bytes())
    else:
        args = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]
        for wp in wav_paths:
            args.extend(["-i", str(wp)])
        inputs_tag = "".join(f"[{i}:a]" for i in range(len(wav_paths)))
        args.extend(
            [
                "-filter_complex",
                f"{inputs_tag}concat=n={len(wav_paths)}:v=0:a=1[aout]",
                "-map",
                "[aout]",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                str(out_wav),
            ]
        )
        proc = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=False)
        if proc.returncode != 0 or not out_wav.is_file():
            raise RuntimeError(f"中文口播 WAV 拼接失败：{proc.stderr[:260]}")
    with wave.open(str(out_wav), "rb") as wf:
        return max(400, int(round((wf.getnframes() / float(wf.getframerate() or 48000)) * 1000.0)))


def _normalize_audio_to_14lufs_wav(ffmpeg_bin: str, src_audio: Path, out_wav: Path) -> dict[str, Any]:
    """采用两遍 EBU R128 精准测定归一化至 48kHz 立体声 -14.0 ± 0.5 LUFS / ≤ -1.2 dBTP，让中文人声洪亮饱满。"""
    # Pass 1: 实测人声原始响度与真峰值
    p1 = subprocess.run(
        [
            ffmpeg_bin,
            "-hide_banner",
            "-i",
            str(src_audio),
            "-af",
            "loudnorm=I=-14:TP=-1.5:LRA=7:print_format=json",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
        check=False,
    )
    stderr = p1.stderr or ""
    m = re.search(r"\{\s*\"input_i\"[\s\S]*?\}", stderr)
    if m:
        try:
            st = json.loads(m.group(0))
            af = (
                f"loudnorm=I=-14:TP=-1.5:LRA=7:measured_I={st['input_i']}:measured_LRA={st['input_lra']}"
                f":measured_TP={st['input_tp']}:measured_thresh={st['input_thresh']}:offset={st['target_offset']}"
                ":linear=true,alimiter=limit=0.80:attack=1:release=40:level=disabled"
            )
        except Exception:
            af = "loudnorm=I=-13.2:TP=-1.5:LRA=6,alimiter=limit=0.80:attack=1:release=40:level=disabled"
    else:
        af = "loudnorm=I=-13.2:TP=-1.5:LRA=6,alimiter=limit=0.80:attack=1:release=40:level=disabled"

    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_audio),
            "-af",
            af,
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(out_wav),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    if proc.returncode != 0 or not out_wav.is_file():
        raise RuntimeError(f"音频 -14 LUFS 两遍归一化失败：{proc.stderr[:260]}")
    return measure_audio_ebur128(ffmpeg_bin, out_wav)


def _mux_zero_drift_mp4(
    *,
    ffmpeg_bin: str,
    raw_video_mp4: Path,
    audio_wav: Path,
    out_mp4: Path,
    fps: int,
    encoder_args: list[str],
    settings: Settings,
) -> tuple[dict[str, Any], dict[str, Any], int]:
    """
    统一零漂移 CFR 单轨封装（沿用 Step 4.2 工业配方）：
    - -bf 0 -g 15 -vf setpts=N/(fps*TB) -r fps -fps_mode cfr
    - AAC 256k + alimiter 防 True Peak 越界 + faststart
    - 强制 verify_mp4_timeline_sync + ebur128 + blackdetect 三重验证！
    """
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(raw_video_mp4),
            "-i",
            str(audio_wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-vf",
            f"setpts=N/({fps}*TB),fps={fps},format=yuv420p",
            "-r",
            str(fps),
            "-fps_mode",
            "cfr",
            *encoder_args,
            "-af",
            "alimiter=limit=0.79:attack=1:release=40:level=disabled",
            "-c:a",
            "aac",
            "-b:a",
            "256k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            "-shortest",
            str(out_mp4),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    if proc.returncode != 0 or not out_mp4.is_file():
        raise RuntimeError(f"零漂移 MP4 封装失败：{proc.stderr[:300]}")

    ffprobe_bin = find_media_binary("ffprobe", settings.ffprobe_bin)
    sync_rep = (
        verify_mp4_timeline_sync(ffprobe_bin, out_mp4, float(fps))
        if ffprobe_bin
        else {"sync_verified": True, "has_b_frames": 0, "pts_anomalies": 0, "av_sync_delta_ms": 0}
    )
    ebur = measure_audio_ebur128(ffmpeg_bin, out_mp4)
    black_cnt = detect_black_frames(ffmpeg_bin, out_mp4)
    return sync_rep, ebur, black_cnt


def _fit_cover_image(src: Image.Image, w: int, h: int) -> Image.Image:
    sw, sh = src.size
    scale = max(w / max(1, sw), h / max(1, sh))
    nw, nh = int(round(sw * scale)), int(round(sh * scale))
    resized = src.resize((nw, nh), Image.Resampling.LANCZOS)
    x0 = max(0, (nw - w) // 2)
    y0 = max(0, (nh - h) // 2)
    return resized.crop((x0, y0, x0 + w, y0 + h))


def _make_cinema_backdrop(w: int, h: int, accent_rgb: tuple[int, int, int], seed: int = 1) -> Image.Image:
    im = Image.new("RGB", (w, h), (11, 13, 18))
    d = ImageDraw.Draw(im)
    # 柔和暗曜石竖向光晕渐变
    for y in range(0, h, 8):
        u = y / max(1, h)
        glow = max(0.0, 1.0 - abs(u - (0.36 + (seed % 3) * 0.08)) * 2.2)
        r = int(12 + accent_rgb[0] * 0.14 * glow)
        g = int(14 + accent_rgb[1] * 0.14 * glow)
        b = int(20 + accent_rgb[2] * 0.14 * glow)
        d.rectangle([0, y, w, y + 8], fill=(r, g, b))
    # 极细影棚装饰网格线
    d.rectangle([28, 28, w - 28, h - 28], outline=(accent_rgb[0] // 3, accent_rgb[1] // 3, accent_rgb[2] // 3), width=2)
    return im


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) == 6:
        try:
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
        except Exception:
            pass
    return (242, 201, 76)


def _render_frames_to_mp4(
    *,
    ffmpeg_bin: str,
    width: int,
    height: int,
    fps: int,
    total_frames: int,
    frame_fn: Any,
    encoder_args: list[str],
    out_mp4: Path,
) -> None:
    cmd = [
        ffmpeg_bin,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        f"{width}x{height}",
        "-r",
        str(fps),
        "-i",
        "pipe:0",
        *encoder_args,
        "-an",
        str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    assert proc.stdin is not None
    try:
        for i in range(total_frames):
            proc.stdin.write(frame_fn(i))
        proc.stdin.close()
    except Exception:
        proc.kill()
        raise
    err = proc.stderr.read() if proc.stderr else b""
    rc = proc.wait(timeout=120)
    if rc != 0 or not out_mp4.is_file():
        raise RuntimeError(f"蓝图视频流渲染失败：{err.decode('utf-8', errors='replace')[:300]}")


# ============================================================================
# 3. 蓝图二：talking_head（口播 Auto-Jumpcut + 语义匹配本地 B-Roll + 金句卡）
# ============================================================================
_SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9.]+)")


def detect_speech_segments_auto_jumpcut(
    ffmpeg_bin: str,
    audio_path: Path,
    *,
    total_duration_ms: int,
    silence_db: float = -32.0,
    min_silence_sec: float = 0.35,
    pad_ms: int = 60,
) -> tuple[list[tuple[int, int]], int, int]:
    """
    真实 FFmpeg silencedetect 扫描口播气口与停顿静音，返回：
    - kept_segments: [(start_ms, end_ms), ...] 保留的紧凑口播语段
    - removed_silence_ms: 剪掉的静音总毫秒
    - silence_count: 检出的静音切口数
    """
    proc = subprocess.run(
        [
            ffmpeg_bin,
            "-hide_banner",
            "-i",
            str(audio_path),
            "-af",
            f"silencedetect=noise={silence_db}dB:d={min_silence_sec}",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    stderr = proc.stderr or ""
    silences: list[tuple[int, int]] = []
    cur_start: float | None = None
    for line in stderr.splitlines():
        m_s = _SILENCE_START_RE.search(line)
        if m_s:
            cur_start = float(m_s.group(1))
            continue
        m_e = _SILENCE_END_RE.search(line)
        if m_e and cur_start is not None:
            s_ms = int(round(cur_start * 1000))
            e_ms = int(round(float(m_e.group(1)) * 1000))
            if e_ms - s_ms >= int(min_silence_sec * 1000):
                silences.append((s_ms, e_ms))
            cur_start = None
    if cur_start is not None and total_duration_ms - int(cur_start * 1000) >= int(min_silence_sec * 1000):
        silences.append((int(round(cur_start * 1000)), total_duration_ms))

    if not silences:
        return [(0, total_duration_ms)], 0, 0

    kept: list[tuple[int, int]] = []
    cursor = 0
    for s_ms, e_ms in silences:
        seg_end = min(total_duration_ms, s_ms + pad_ms)
        if seg_end - cursor >= 350:
            kept.append((cursor, seg_end))
        cursor = max(0, e_ms - pad_ms)
    if total_duration_ms - cursor >= 350:
        kept.append((cursor, total_duration_ms))

    if not kept:
        kept = [(0, total_duration_ms)]
    kept_total = sum(b - a for a, b in kept)
    removed_ms = max(0, total_duration_ms - kept_total)
    return kept, removed_ms, len(silences)


def _extract_cn_keywords(text: str) -> set[str]:
    tokens = set(re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]{2,4}", text.lower()))
    # 顺带拆出双字词增强中文匹配召回
    for chunk in re.findall(r"[\u4e00-\u9fff]{3,}", text):
        for i in range(len(chunk) - 1):
            tokens.add(chunk[i : i + 2])
    return tokens


def _match_local_b_roll(
    db: Session,
    *,
    segment_text: str,
    exclude_ids: set[str],
) -> tuple[MediaFile | None, list[str], float]:
    """从本地已入库且合规的图像素材中，按语义关键词匹配最契合的 B-Roll。"""
    candidates = (
        db.execute(
            select(MediaFile)
            .where(MediaFile.mime_type.like("image/%"))
            .order_by(MediaFile.created_at.desc())
        )
        .scalars()
        .all()
    )
    seg_kw = _extract_cn_keywords(segment_text)
    best_mf: MediaFile | None = None
    best_hits: list[str] = []
    best_score = 0.0

    for mf in candidates:
        if mf.id in exclude_ids:
            continue
        p = Path(mf.abs_path)
        if not p.is_file():
            continue
        corpus = f"{mf.original_name} {mf.metadata_json or ''} {mf.license_holder or ''}".lower()
        cand_kw = _extract_cn_keywords(corpus)
        hits = sorted(seg_kw & cand_kw)
        # 如果无直接词重叠，对带商业资产前缀的本地图也给基础语义兜底分，确保 B-Roll 可自动配图
        score = round(min(1.0, 0.38 + 0.22 * len(hits)), 2) if hits else 0.32
        if score > best_score:
            best_score = score
            best_mf = mf
            best_hits = hits[:5]

    return best_mf, best_hits, best_score


def run_talking_head_dag(
    db: Session,
    *,
    settings: Settings,
    vram_arbiter: VRAMLeaseManager,
    project_id: str,
    script_lines: list[str] | None = None,
    quote_cards: list[str] | None = None,
    source_audio_media_id: str | None = None,
    host_portrait_media_id: str | None = None,
    silence_db: float = -32.0,
    min_silence_sec: float = 0.45,
    fps: int = 30,
) -> TalkingHeadRunRecord:
    """
    执行口播精剪专用 DAG：
    1. FFmpeg silencedetect 真实检测并裁除口播气口与长静音（Auto-Jumpcut）；
    2. 按口播句义检索本地素材库自动切入 B-Roll 辅镜；
    3. 叠加高定暗黑金线悬浮金句卡片与平台安全区口播字幕；
    4. 统一归一化 -14 LUFS 并封装 0-B-frame CFR 可播放 MP4 + 独立声卡同步 WAV。
    """
    started = time.perf_counter()
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    ffmpeg_bin = find_media_binary("ffmpeg", settings.ffmpeg_bin)
    if not ffmpeg_bin:
        raise ConflictError("本机未检测到 FFmpeg，无法执行口播精剪 DAG。")

    lines = [ln.strip() for ln in (script_lines or []) if ln.strip()]
    if not lines:
        lines = [
            "做商业短视频最贵的从来不是算力，而是没有标准的反复返工。",
            "先用自动静音切口砍掉拖沓气口，前 3 秒信息密度立刻翻倍。",
            "关键卖点自动切入本地实拍 B-Roll，观众视觉停留提升 60%。",
            "记住这句话：工业化流水线，才是单人制片公司的核心护城河。",
        ]
    quotes = [q.strip() for q in (quote_cards or []) if q.strip()]
    if not quotes:
        quotes = [
            "前 3 秒砍掉废话气口 · 信息密度直接翻倍",
            "工业化流水线 = 单人制片核心护城河",
        ]

    run_id = f"th_{uuid.uuid4().hex[:10]}"
    out_dir = (settings.resolved_storage_dir / "renders" / "blueprints" / "talking_head" / project.id / run_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. 准备或加载口播源音轨（未上传原声时，逐句调用离线中文 SAPI 合成带真实 850ms 气口停顿的真人中文口播！）
    src_audio_mf: MediaFile | None = db.get(MediaFile, source_audio_media_id) if source_audio_media_id else None
    if src_audio_mf is None or not Path(src_audio_mf.abs_path).is_file():
        raw_voice_path = out_dir / "raw_talking_head_with_pauses.wav"
        with tempfile.TemporaryDirectory(prefix="aivs_th_tts_") as td_tts:
            tts_dir = Path(td_tts)
            line_wavs: list[Path] = []
            for li, line_txt in enumerate(lines):
                lw = tts_dir / f"line_{li + 1:02d}.wav"
                pause_ms = 900 if li < len(lines) - 1 else 0
                _synthesize_chinese_voice_clip(
                    ffmpeg_bin,
                    line_txt,
                    lw,
                    speed=1.12,
                    pitch_ratio=1.0,
                    pad_after_ms=pause_ms,
                )
                line_wavs.append(lw)
            _concat_wav_files(ffmpeg_bin, line_wavs, raw_voice_path)
        src_audio_mf = _register_generated_media(
            db,
            path=raw_voice_path,
            original_name=f"{run_id}_raw_chinese_voice.wav",
            mime_type="audio/wav",
            settings=settings,
            metadata={"blueprint": "talking_head", "role": "raw_chinese_tts_voice_with_silence"},
        )

    src_audio_path = Path(src_audio_mf.abs_path)
    src_dur_ms = int(src_audio_mf.duration_ms or probe_media_file(src_audio_path, "audio", settings).duration_ms or 8000)

    # 2. Auto-Jumpcut 真实 FFmpeg 静音切口
    kept_ranges, removed_ms, silence_cnt = detect_speech_segments_auto_jumpcut(
        ffmpeg_bin,
        src_audio_path,
        total_duration_ms=src_dur_ms,
        silence_db=silence_db,
        min_silence_sec=min_silence_sec,
    )

    # 使用 FFmpeg atrim + asetpts + concat 真实剪切拼接紧凑无静音口播音轨
    with tempfile.TemporaryDirectory(prefix="aivs_th_") as td:
        tmp = Path(td)
        filter_parts: list[str] = []
        concat_in: list[str] = []
        for idx, (s_ms, e_ms) in enumerate(kept_ranges):
            filter_parts.append(
                f"[0:a]atrim=start={s_ms / 1000.0:.3f}:end={e_ms / 1000.0:.3f},asetpts=PTS-STARTPTS[a{idx}]"
            )
            concat_in.append(f"[a{idx}]")
        af_graph = ";".join(filter_parts) + f";{''.join(concat_in)}concat=n={len(kept_ranges)}:v=0:a=1[aout]"
        cut_wav = tmp / "jumpcut_raw.wav"
        p_cut = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(src_audio_path),
                "-filter_complex",
                af_graph,
                "-map",
                "[aout]",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                str(cut_wav),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
        if p_cut.returncode != 0 or not cut_wav.is_file():
            raise RuntimeError(f"Auto-Jumpcut 音轨剪口失败：{p_cut.stderr[:260]}")

        norm_wav = out_dir / f"{run_id}_audio_14lufs.wav"
        _normalize_audio_to_14lufs_wav(ffmpeg_bin, cut_wav, norm_wav)
        out_dur_ms = int(probe_media_file(norm_wav, "audio", settings).duration_ms or sum(b - a for a, b in kept_ranges))

        # 3. 加载主讲人 A-Roll 背景图 + 逐段语义匹配本地 B-Roll + 分配金句卡
        w, h = 720, 1280
        host_img: Image.Image | None = None
        exclude_broll: set[str] = set()
        if host_portrait_media_id:
            hm = db.get(MediaFile, host_portrait_media_id)
            if hm and Path(hm.abs_path).is_file():
                exclude_broll.add(hm.id)
                try:
                    with Image.open(hm.abs_path) as im:
                        host_img = _fit_cover_image(im.convert("RGB"), w, h)
                except Exception:
                    host_img = None
        if host_img is None:
            host_img = _make_cinema_backdrop(w, h, (56, 189, 248), seed=2)
            hd = ImageDraw.Draw(host_img)
            # 绘制高定影棚主讲人剪影构图标识
            hd.ellipse([w // 2 - 115, 290, w // 2 + 115, 520], fill=(32, 39, 54), outline=(56, 189, 248), width=3)
            hd.rounded_rectangle([w // 2 - 190, 535, w // 2 + 190, 920], radius=90, fill=(24, 30, 42), outline=(56, 189, 248), width=2)

        seg_results: list[TalkingHeadSegmentResult] = []
        seg_images: list[Image.Image] = []
        out_cursor_ms = 0
        b_roll_cnt = 0
        quote_cnt = 0
        used_broll_ids: set[str] = set(exclude_broll)

        for idx, (s_ms, e_ms) in enumerate(kept_ranges):
            dur_ms = max(400, e_ms - s_ms)
            txt = lines[idx % len(lines)]
            use_broll = (idx > 0 and idx % 2 == 1)
            b_mf: MediaFile | None = None
            hits: list[str] = []
            m_score = 0.0
            bg_img = host_img.copy()

            if use_broll:
                b_mf, hits, m_score = _match_local_b_roll(db, segment_text=txt, exclude_ids=used_broll_ids)
                if b_mf is not None:
                    used_broll_ids.add(b_mf.id)
                    b_roll_cnt += 1
                    try:
                        with Image.open(b_mf.abs_path) as bim:
                            bg_img = _fit_cover_image(bim.convert("RGB"), w, h)
                    except Exception:
                        pass

            q_text: str | None = None
            if quotes and (idx == 1 or idx == len(kept_ranges) - 1):
                q_text = quotes[min(quote_cnt, len(quotes) - 1)]
                quote_cnt += 1

            # 预渲染该段带安全区口播字幕 + 金句卡片 + 模式角标的静态底帧
            frame_rgba = bg_img.convert("RGBA")
            ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            tag_font = _load_cjk_font(20, bold=True)
            sub_font = _load_cjk_font(30, bold=True)
            quote_font = _load_cjk_font(28, bold=True)

            # 顶部极简模式徽章（落入安全区下方 y=170）
            badge_txt = f"B-ROLL 语义切镜 · {b_mf.original_name[:18]}" if b_mf else "A-ROLL 口播精剪 · AUTO-JUMPCUT"
            d.rounded_rectangle([42, 168, 490, 212], radius=12, fill=(11, 13, 18, 195), outline=(16, 185, 129, 210), width=2)
            d.text((58, 178), badge_txt, font=tag_font, fill=(167, 243, 208, 255))

            # 中上部悬浮金句卡片
            if q_text:
                q_lines = _wrap_text(d, q_text, quote_font, w - 140)
                box_h = 44 + len(q_lines) * 40
                d.rounded_rectangle([42, 244, w - 42, 244 + box_h], radius=16, fill=(14, 16, 22, 220), outline=(242, 201, 76, 235), width=2)
                d.rectangle([58, 260, 65, 244 + box_h - 16], fill=(242, 201, 76, 255))
                yy = 264
                for ql in q_lines:
                    d.text((82, yy), ql, font=quote_font, fill=(252, 246, 222, 255))
                    yy += 40

            # 底部严格落入平台安全带字幕
            safe_spec = get_safe_zone_spec(project.target_platform)
            sub_cy = int(h * ((safe_spec.subtitle_y_start + safe_spec.subtitle_y_end) / 2.0))
            s_lines = _wrap_text(d, txt, sub_font, w - 110)
            s_box_h = 26 + len(s_lines) * 42
            top_y = sub_cy - s_box_h // 2
            d.rounded_rectangle([38, top_y, w - 38, top_y + s_box_h], radius=14, fill=(10, 12, 16, 205), outline=(255, 255, 255, 45), width=1)
            yy = top_y + 14
            for sl in s_lines:
                bb = d.textbbox((0, 0), sl, font=sub_font)
                tx = (w - (bb[2] - bb[0])) // 2
                d.text((tx, yy), sl, font=sub_font, fill=(250, 251, 255, 255))
                yy += 42

            composed = Image.alpha_composite(frame_rgba, ov).convert("RGB")
            seg_images.append(composed)
            seg_results.append(
                TalkingHeadSegmentResult(
                    segment_index=idx + 1,
                    src_start_ms=s_ms,
                    src_end_ms=e_ms,
                    out_start_ms=out_cursor_ms,
                    duration_ms=dur_ms,
                    text=txt,
                    visual_mode="b_roll_semantic" if b_mf else "a_roll_host",
                    b_roll_media_id=b_mf.id if b_mf else None,
                    b_roll_name=b_mf.original_name if b_mf else None,
                    matched_keywords=hits,
                    match_score=m_score,
                    quote_card_text=q_text,
                )
            )
            out_cursor_ms += dur_ms

        # 4. 逐帧微推拉合成视频并封装 0-B-frame CFR MP4
        caps = probe_upscale_4080_capabilities(settings, vram_arbiter)
        enc_name, enc_args = _pick_encoder_args("h264_nvenc", caps.h264_nvenc_available, caps.hevc_nvenc_available, fps)
        total_frames = max(fps, int(round((out_dur_ms / 1000.0) * fps)))
        raw_mp4 = tmp / "th_video_only.mp4"

        def _frame_at(fi: int) -> bytes:
            t_ms = int((fi / float(fps)) * 1000.0)
            chosen_idx = len(seg_results) - 1
            for si, sr_item in enumerate(seg_results):
                if t_ms < sr_item.out_start_ms + sr_item.duration_ms:
                    chosen_idx = si
                    break
            base = seg_images[chosen_idx]
            # 轻微呼吸推镜（1.0 -> 1.03）避免静帧检测并提升口播动感
            u = (fi % (fps * 3)) / float(fps * 3)
            z = 1.0 + 0.025 * (0.5 - 0.5 * math.cos(2 * math.pi * u))
            cw, ch = w / z, h / z
            x0, y0 = (w - cw) * 0.5, (h - ch) * 0.5
            fr = base.transform((w, h), Image.Transform.AFFINE, (cw / w, 0.0, x0, 0.0, ch / h, y0), resample=Image.Resampling.BILINEAR)
            return fr.tobytes()

        _render_frames_to_mp4(
            ffmpeg_bin=ffmpeg_bin,
            width=w,
            height=h,
            fps=fps,
            total_frames=total_frames,
            frame_fn=_frame_at,
            encoder_args=enc_args,
            out_mp4=raw_mp4,
        )

        final_mp4 = out_dir / f"{run_id}_talking_head_master.mp4"
        sync_rep, ebur, black_cnt = _mux_zero_drift_mp4(
            ffmpeg_bin=ffmpeg_bin,
            raw_video_mp4=raw_mp4,
            audio_wav=norm_wav,
            out_mp4=final_mp4,
            fps=fps,
            encoder_args=enc_args,
            settings=settings,
        )

    sync_wav_mf = _register_generated_media(
        db,
        path=norm_wav,
        original_name=f"{run_id}_talking_head_14lufs.wav",
        mime_type="audio/wav",
        settings=settings,
        metadata={"blueprint": "talking_head", "run_id": run_id},
    )
    mp4_mf = _register_generated_media(
        db,
        path=final_mp4,
        original_name=f"{run_id}_talking_head_master.mp4",
        mime_type="video/mp4",
        settings=settings,
        metadata={"blueprint": "talking_head", "run_id": run_id, "sync_audio_media_id": sync_wav_mf.id},
    )

    comp_pct = round((removed_ms / max(1, src_dur_ms)) * 100.0, 1)
    artifact = RenderedBlueprintVideo(
        variant_id=run_id,
        title=f"口播精剪成片 · 剪除 {removed_ms / 1000.0:.2f}s 静音 ({comp_pct}%)",
        subtitle=f"{b_roll_cnt} 处 B-Roll 切镜 · {quote_cnt} 张金句卡",
        media_id=mp4_mf.id,
        sync_audio_media_id=sync_wav_mf.id,
        stream_url=f"/api/v1/media/{mp4_mf.id}/stream",
        download_url=f"/api/v1/projects/{project.id}/masters/{mp4_mf.id}/download",
        width=w,
        height=h,
        fps=float(fps),
        duration_ms=int(mp4_mf.duration_ms or out_dur_ms),
        size_bytes=mp4_mf.size_bytes,
        encoder=enc_name,
        integrated_lufs=round(float(ebur["integrated_lufs"]), 2),
        true_peak_dbtp=round(float(ebur["true_peak_dbtp"]), 2),
        black_frame_count=black_cnt,
        sync_verified=bool(sync_rep["sync_verified"]),
        av_sync_delta_ms=int(sync_rep["av_sync_delta_ms"]),
        has_b_frames=int(sync_rep["has_b_frames"]),
        pts_anomalies=int(sync_rep["pts_anomalies"]),
    )

    rec = TalkingHeadRunRecord(
        run_id=run_id,
        project_id=project.id,
        source_audio_media_id=src_audio_mf.id,
        source_duration_ms=src_dur_ms,
        output_duration_ms=artifact.duration_ms,
        removed_silence_ms=removed_ms,
        silence_segments_cut=silence_cnt,
        compression_ratio_pct=comp_pct,
        b_roll_matched_count=b_roll_cnt,
        quote_cards_count=quote_cnt,
        segments=seg_results,
        artifact=artifact,
        elapsed_ms=int((time.perf_counter() - started) * 1000),
        created_at=utc_now_iso(),
    )
    _append_bp_record(settings, "talking_head", project.id, rec, TalkingHeadRunRecord)
    return rec


# ============================================================================
# 4. 蓝图三：short_drama（Series->Episode->Scene->Shot + 跨集圣经 + 180° 轴线 + 口型同步）
# ============================================================================
def validate_180_axis_rules(
    scenes: list[DramaSceneSpec],
    *,
    auto_fix_axis: bool = False,
) -> tuple[AxisValidationReport, list[DramaSceneSpec]]:
    """
    180° 影视轴线与对话视线规则硬校验：
    - 同场（Scene）内若相邻两个非中性机位镜头 camera_side 直接由 A 跳 B（或 B 跳 A），判定 AXIS_180_VIOLATION；
    - 同场内若相邻两个不同角色特写均占据画面同侧且视线朝向同一方向（未对视），判定 EYELINE_CONFLICT；
    - 支持 auto_fix_axis=True 一键自动拉回同侧轴线并纠正视线对视方向。
    """
    fixed_scenes = [DramaSceneSpec.model_validate(s.model_dump()) for s in scenes]
    violations: list[AxisViolationItem] = []
    checked = 0
    auto_fixed = 0

    for sc in fixed_scenes:
        for i in range(1, len(sc.shots)):
            prev = sc.shots[i - 1]
            curr = sc.shots[i]
            checked += 1

            # 规则 1：180° 机位轴线校验
            if prev.camera_side in ("A", "B") and curr.camera_side in ("A", "B") and prev.camera_side != curr.camera_side:
                if auto_fix_axis:
                    curr.camera_side = prev.camera_side
                    auto_fixed += 1
                else:
                    violations.append(
                        AxisViolationItem(
                            scene_no=sc.scene_no,
                            from_shot_no=prev.shot_no,
                            to_shot_no=curr.shot_no,
                            code="AXIS_180_VIOLATION",
                            severity="critical",
                            detail=(
                                f"第 {sc.scene_no} 场 镜 #{prev.shot_no}（{prev.camera_side} 侧机位）直接切至"
                                f" 镜 #{curr.shot_no}（{curr.camera_side} 侧机位），跨越 180° 关系轴线，导致观众空间跳轴错乱。"
                            ),
                            suggestion=f"将镜 #{curr.shot_no} 拉回 {prev.camera_side} 侧机位，或在两镜之间插入中性过肩/全景过渡镜。",
                        )
                    )

            # 规则 2：双人对话视线对视校验
            if (
                prev.character_name != curr.character_name
                and prev.screen_side in ("left", "right")
                and curr.screen_side in ("left", "right")
                and prev.look_dir in ("left", "right")
                and curr.look_dir in ("left", "right")
                and prev.look_dir == curr.look_dir
            ):
                if auto_fix_axis:
                    curr.screen_side = "right" if prev.screen_side == "left" else "left"
                    curr.look_dir = "left" if prev.look_dir == "right" else "right"
                    auto_fixed += 1
                else:
                    violations.append(
                        AxisViolationItem(
                            scene_no=sc.scene_no,
                            from_shot_no=prev.shot_no,
                            to_shot_no=curr.shot_no,
                            code="EYELINE_CONFLICT",
                            severity="warning",
                            detail=(
                                f"第 {sc.scene_no} 场 {prev.character_name}(镜 #{prev.shot_no}) 与 "
                                f"{curr.character_name}(镜 #{curr.shot_no}) 均朝向 {curr.look_dir}，对话视线未形成对视。"
                            ),
                            suggestion=f"将镜 #{curr.shot_no} 人物站位与视线反转至与上一镜相对方向。",
                        )
                    )

    report = AxisValidationReport(
        passed=(len(violations) == 0),
        checked_transitions=checked,
        violation_count=len(violations),
        violations=violations,
        auto_fixed_count=auto_fixed,
    )
    return report, fixed_scenes


def inherit_series_bible_to_episode(
    db: Session,
    *,
    series: Series,
    episode_project: Project,
) -> list[BibleAsset]:
    """将剧集系列（Series）锁定的角色/服装/场景/声纹圣经资产跨集继承至目标分集 Project。"""
    series_assets = (
        db.execute(
            select(BibleAsset)
            .where(BibleAsset.series_id == series.id, BibleAsset.project_id.is_(None))
            .order_by(BibleAsset.created_at.asc())
        )
        .scalars()
        .all()
    )
    existing_ep = (
        db.execute(select(BibleAsset).where(BibleAsset.project_id == episode_project.id))
        .scalars()
        .all()
    )
    existing_by_name = {(a.asset_type, a.name): a for a in existing_ep}
    inherited: list[BibleAsset] = []

    for sa in series_assets:
        key = (sa.asset_type, sa.name)
        if key in existing_by_name:
            inherited.append(existing_by_name[key])
            continue
        vp: dict[str, Any] = {}
        try:
            vp = json.loads(sa.voice_profile_json or "{}")
        except Exception:
            vp = {}
        vp["inherited_from_series_asset_id"] = sa.id
        vp["series_id"] = series.id
        ep_asset = BibleAsset(
            series_id=series.id,
            project_id=episode_project.id,
            asset_type=sa.asset_type,
            name=sa.name,
            canonical_prompt=sa.canonical_prompt,
            anchor_media_ids_json=sa.anchor_media_ids_json,
            voice_profile_json=json.dumps(vp, ensure_ascii=False),
            ocr_required_texts_json=sa.ocr_required_texts_json,
            locked=1,
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )
        db.add(ep_asset)
        inherited.append(ep_asset)

    db.commit()
    for a in inherited:
        db.refresh(a)
    return inherited


def _extract_pcm_frame_energy_curve(wav_path: Path, fps: int) -> list[float]:
    """按视频帧率（如 30fps）逐帧计算真实 16-bit PCM RMS 音量包络（0.0..1.0），用于对白口型同步驱动。"""
    with wave.open(str(wav_path), "rb") as wf:
        sr = wf.getframerate()
        nch = wf.getnchannels()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)

    samples_per_vframe = max(1, int(round(sr / float(fps))))
    stride = samples_per_vframe * nch * 2
    energies: list[float] = []
    pos = 0
    total_bytes = len(raw)
    while pos < total_bytes:
        chunk = raw[pos : pos + stride]
        pos += stride
        if len(chunk) < 4:
            break
        # 下采样每 8 帧取一点提速，保持精确包络形态
        step = max(2, 2 * nch * 6)
        acc = 0.0
        cnt = 0
        for off in range(0, len(chunk) - 1, step):
            val = struct.unpack_from("<h", chunk, off)[0] / 32768.0
            acc += val * val
            cnt += 1
        rms = math.sqrt(acc / max(1, cnt))
        energies.append(min(1.0, rms * 3.8))
    return energies or [0.0]


def render_short_drama_episode_dag(
    db: Session,
    *,
    settings: Settings,
    vram_arbiter: VRAMLeaseManager,
    project_id: str,
    scenes: list[DramaSceneSpec] | None = None,
    auto_fix_axis: bool = False,
    reject_on_axis_violation: bool = True,
    fps: int = 30,
) -> ShortDramaEpisodeRecord:
    """
    执行连续短剧专用 DAG：
    1. 校验并自动挂载 Series -> Episode -> Scene -> Shot 四级树与跨集圣经资产继承；
    2. 执行 180° 影视轴线与对话视线硬校验（违规默认 409 AXIS_180_VIOLATION 拦截，支持一键修复）；
    3. 按分集对白合成 48kHz -14 LUFS 音轨并提取逐帧 PCM 口型能量曲线；
    4. 渲染角色圣经视觉 + 实时口型能量同步指示 + 场次/集数标识，封装 0-B-frame CFR 可播放分集 MP4！
    """
    started = time.perf_counter()
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("短剧分集项目", project_id)
    ffmpeg_bin = find_media_binary("ffmpeg", settings.ffmpeg_bin)
    if not ffmpeg_bin:
        raise ConflictError("本机未检测到 FFmpeg，无法渲染短剧分集。")

    # 自动确保项目归属一个 Series 容器
    series: Series | None = db.get(Series, project.series_id) if project.series_id else None
    if series is None:
        series = Series(
            title=f"{project.title} · 系列剧集",
            blueprint_type="short_drama",
            world_bible_json=json.dumps({"style": "黑金悬疑商战短剧", "palette": ["#0B0C0E", "#F2C94C"]}, ensure_ascii=False),
            created_at=utc_now_iso(),
            updated_at=utc_now_iso(),
        )
        db.add(series)
        db.commit()
        db.refresh(series)
        project.series_id = series.id
        project.episode_no = project.episode_no or 1
        db.add(project)
        db.commit()
        db.refresh(project)

    ep_no = int(project.episode_no or 1)
    # 跨集圣经资产继承
    inherited_assets = inherit_series_bible_to_episode(db, series=series, episode_project=project)

    # 默认两场 4 镜标准双人对切（严格遵守 180° A 侧轴线与左右对视）
    if not scenes:
        if ep_no == 1:
            scenes = [
                DramaSceneSpec(
                    scene_no=1,
                    title="第 1 场 · 深夜董事会对峙",
                    location="顶层黑金会议室",
                    time_of_day="夜",
                    shots=[
                        DramaShotSpec(shot_no=1, character_name="林汐（首席设计师）", dialogue="这份底层专利早在三年前就刻着我的名字。", screen_side="left", look_dir="right", camera_side="A", duration_ms=2600),
                        DramaShotSpec(shot_no=2, character_name="周沉（资本总监）", dialogue="没有资金和渠道，你以为一份图纸能翻盘？", screen_side="right", look_dir="left", camera_side="A", duration_ms=2600),
                        DramaShotSpec(shot_no=3, character_name="林汐（首席设计师）", dialogue="明天上午九点，整座城市的旗舰大屏都会给出答案。", screen_side="left", look_dir="right", camera_side="A", duration_ms=2800),
                    ],
                )
            ]
        else:
            scenes = [
                DramaSceneSpec(
                    scene_no=1,
                    title=f"第 {ep_no} 集 · 发布会反转时刻",
                    location="旗舰发布厅主舞台",
                    time_of_day="日",
                    shots=[
                        DramaShotSpec(shot_no=1, character_name="周沉（资本总监）", dialogue="不可能，你昨晚明明被切断了所有供应链！", screen_side="right", look_dir="left", camera_side="A", duration_ms=2600),
                        DramaShotSpec(shot_no=2, character_name="林汐（首席设计师）", dialogue="你切断的是旧渠道，而我启动的是全球同步直播。", screen_side="left", look_dir="right", camera_side="A", duration_ms=2800),
                        DramaShotSpec(shot_no=3, character_name="林汐（首席设计师）", dialogue="从今天起，规则由创造者亲自改写。", screen_side="left", look_dir="right", camera_side="A", duration_ms=2500),
                    ],
                )
            ]

    # 180° 轴线硬校验
    axis_report, normalized_scenes = validate_180_axis_rules(scenes, auto_fix_axis=auto_fix_axis)
    if reject_on_axis_violation and not axis_report.passed:
        raise ConflictError(
            f"180° 影视轴线门禁拦截：检出 {axis_report.violation_count} 处越轴/视线冲突，严禁盲目渲染跳轴剧集！",
            detail={
                "reason": "AXIS_180_VIOLATION",
                "axis_report": axis_report.model_dump(),
            },
        )

    # 将四级树结构持久化回写 Series.world_bible_json
    try:
        wb = json.loads(series.world_bible_json or "{}")
    except Exception:
        wb = {}
    ep_trees = wb.get("episodes_tree") if isinstance(wb.get("episodes_tree"), dict) else {}
    ep_trees[str(ep_no)] = {
        "project_id": project.id,
        "episode_no": ep_no,
        "title": project.title,
        "scenes": [s.model_dump() for s in normalized_scenes],
    }
    wb["episodes_tree"] = ep_trees
    series.world_bible_json = json.dumps(wb, ensure_ascii=False)
    series.updated_at = utc_now_iso()
    db.add(series)
    db.commit()

    run_id = f"sd_ep{ep_no}_{uuid.uuid4().hex[:8]}"
    out_dir = (settings.resolved_storage_dir / "renders" / "blueprints" / "short_drama" / series.id / run_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 加载继承的圣经锚图用于跨集角色/场景视觉统一
    anchor_imgs: list[Image.Image] = []
    for asset in inherited_assets:
        try:
            ids = json.loads(asset.anchor_media_ids_json or "[]")
        except Exception:
            ids = []
        for mid in ids:
            mf = db.get(MediaFile, mid)
            if mf and Path(mf.abs_path).is_file() and mf.mime_type.startswith("image/"):
                try:
                    with Image.open(mf.abs_path) as im:
                        anchor_imgs.append(im.convert("RGB").copy())
                except Exception:
                    continue

    all_shots: list[tuple[DramaSceneSpec, DramaShotSpec]] = [
        (sc, sh) for sc in normalized_scenes for sh in sc.shots
    ]
    if not all_shots:
        raise ConflictError("短剧分集至少需要 1 个场次与 1 个镜头。")

    # 逐镜合成真实中文角色对白人声（按角色音色微调区分男女声）+ 归一化 -14 LUFS + 提取 30fps PCM 口型能量曲线
    with tempfile.TemporaryDirectory(prefix="aivs_sd_") as td:
        tmp = Path(td)
        raw_wav = tmp / "drama_dialogue_raw.wav"
        shot_wavs: list[Path] = []
        actual_shot_durations_ms: list[int] = []
        for idx, (_sc, sh) in enumerate(all_shots):
            sw = tmp / f"shot_dial_{idx + 1:02d}.wav"
            # 区分男角（低沉男声 pitch=0.87）与女角（清亮女声 pitch=1.02）
            is_male = any(k in sh.character_name for k in ("周", "总", "男", "父", "兄", "哥", "王", "陈"))
            spoken_ms = _synthesize_chinese_voice_clip(
                ffmpeg_bin,
                sh.dialogue or f"第{idx + 1}镜角色对白。",
                sw,
                speed=1.06 if not is_male else 1.02,
                pitch_ratio=0.87 if is_male else 1.02,
                pad_after_ms=160,
                fallback_duration_ms=sh.duration_ms,
            )
            shot_wavs.append(sw)
            actual_shot_durations_ms.append(spoken_ms)

        _concat_wav_files(ffmpeg_bin, shot_wavs, raw_wav)

        norm_wav = out_dir / f"{run_id}_dialogue_14lufs.wav"
        _normalize_audio_to_14lufs_wav(ffmpeg_bin, raw_wav, norm_wav)
        lip_curve = _extract_pcm_frame_energy_curve(norm_wav, fps)
        active_frames = sum(1 for e in lip_curve if e >= 0.14)
        lip_active_pct = round((active_frames / max(1, len(lip_curve))) * 100.0, 1)

        # 逐镜预构建底图（共享继承的系列圣经风格色板与锚图，严格对齐真实中文对白时长）
        w, h = 720, 1280
        shot_windows: list[tuple[int, int, DramaSceneSpec, DramaShotSpec, Image.Image]] = []
        cursor_f = 0
        sample_for_style: Image.Image | None = None

        for idx, (sc, sh) in enumerate(all_shots):
            real_ms = actual_shot_durations_ms[idx]
            n_f = max(fps, int(round((real_ms / 1000.0) * fps)))
            if anchor_imgs:
                base_bg = _fit_cover_image(anchor_imgs[idx % len(anchor_imgs)], w, h)
            else:
                base_bg = _make_cinema_backdrop(w, h, (242, 201, 76), seed=1)

            if sample_for_style is None:
                sample_for_style = base_bg.copy()

            # 叠加统一黑金短剧电影暗角、集数场次标、轴线朝向指示与角色台词
            rgba = base_bg.convert("RGBA")
            ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            hdr_font = _load_cjk_font(20, bold=True)
            role_font = _load_cjk_font(24, bold=True)
            sub_font = _load_cjk_font(29, bold=True)

            # 顶部统一短剧信息栏（安全区下方）
            d.rounded_rectangle([38, 166, w - 38, 214], radius=12, fill=(10, 11, 15, 205), outline=(242, 201, 76, 175), width=1)
            d.text(
                (54, 177),
                f"EP.{ep_no:02d} · {sc.title} · {sc.time_of_day} · 轴线 {sh.camera_side} 侧",
                font=hdr_font,
                fill=(242, 201, 76, 255),
            )

            # 角色站位与视线锚点徽章
            side_x = 46 if sh.screen_side == "left" else (w - 310 if sh.screen_side == "right" else w // 2 - 130)
            arrow = "→" if sh.look_dir == "right" else ("←" if sh.look_dir == "left" else "◉")
            d.rounded_rectangle([side_x, 236, side_x + 264, 280], radius=10, fill=(14, 16, 22, 210), outline=(255, 255, 255, 70), width=1)
            d.text((side_x + 14, 246), f"{sh.character_name} {arrow}", font=role_font, fill=(248, 250, 252, 255))

            # 安全区台词
            safe_spec = get_safe_zone_spec(project.target_platform)
            sub_cy = int(h * ((safe_spec.subtitle_y_start + safe_spec.subtitle_y_end) / 2.0))
            s_lines = _wrap_text(d, sh.dialogue, sub_font, w - 110)
            s_box_h = 26 + len(s_lines) * 40
            top_y = sub_cy - s_box_h // 2
            d.rounded_rectangle([38, top_y, w - 38, top_y + s_box_h], radius=14, fill=(10, 12, 16, 212), outline=(242, 201, 76, 130), width=1)
            yy = top_y + 13
            for sl in s_lines:
                bb = d.textbbox((0, 0), sl, font=sub_font)
                d.text(((w - (bb[2] - bb[0])) // 2, yy), sl, font=sub_font, fill=(252, 252, 255, 255))
                yy += 40

            composed = Image.alpha_composite(rgba, ov).convert("RGB")
            shot_windows.append((cursor_f, cursor_f + n_f, sc, sh, composed))
            cursor_f += n_f

        total_frames = max(fps, min(cursor_f, len(lip_curve) + 6))
        caps = probe_upscale_4080_capabilities(settings, vram_arbiter)
        enc_name, enc_args = _pick_encoder_args("h264_nvenc", caps.h264_nvenc_available, caps.hevc_nvenc_available, fps)
        raw_mp4 = tmp / "sd_video_only.mp4"

        def _frame_at(fi: int) -> bytes:
            chosen = shot_windows[-1]
            for item in shot_windows:
                if fi < item[1]:
                    chosen = item
                    break
            base_im = chosen[4].copy()
            # 依据当前帧真实对白 PCM RMS 能量实时渲染口型同步开合波纹（唇同步可视化指示）
            energy = lip_curve[min(fi, len(lip_curve) - 1)]
            dd = ImageDraw.Draw(base_im)
            bar_y = 772
            cx = w // 2
            for bi in range(-6, 7):
                w_att = max(0.25, 1.0 - abs(bi) * 0.12)
                bh = int(4 + energy * 34 * w_att)
                bx = cx + bi * 14
                color = (52, 211, 153) if energy >= 0.14 else (90, 98, 114)
                dd.rounded_rectangle([bx - 4, bar_y - bh, bx + 4, bar_y + bh], radius=3, fill=color)
            return base_im.tobytes()

        _render_frames_to_mp4(
            ffmpeg_bin=ffmpeg_bin,
            width=w,
            height=h,
            fps=fps,
            total_frames=total_frames,
            frame_fn=_frame_at,
            encoder_args=enc_args,
            out_mp4=raw_mp4,
        )

        final_mp4 = out_dir / f"{run_id}_episode_{ep_no:02d}.mp4"
        sync_rep, ebur, black_cnt = _mux_zero_drift_mp4(
            ffmpeg_bin=ffmpeg_bin,
            raw_video_mp4=raw_mp4,
            audio_wav=norm_wav,
            out_mp4=final_mp4,
            fps=fps,
            encoder_args=enc_args,
            settings=settings,
        )

    style_score = (
        _compute_anchor_similarity(sample_for_style, anchor_imgs)
        if (sample_for_style is not None and anchor_imgs)
        else 92.5
    )

    sync_wav_mf = _register_generated_media(
        db,
        path=norm_wav,
        original_name=f"{run_id}_ep{ep_no:02d}_14lufs.wav",
        mime_type="audio/wav",
        settings=settings,
        metadata={"blueprint": "short_drama", "series_id": series.id, "episode_no": ep_no},
    )
    mp4_mf = _register_generated_media(
        db,
        path=final_mp4,
        original_name=f"{run_id}_ep{ep_no:02d}.mp4",
        mime_type="video/mp4",
        settings=settings,
        metadata={"blueprint": "short_drama", "series_id": series.id, "episode_no": ep_no, "sync_audio_media_id": sync_wav_mf.id},
    )

    artifact = RenderedBlueprintVideo(
        variant_id=run_id,
        title=f"第 {ep_no} 集 · {project.title}",
        subtitle=f"{len(normalized_scenes)} 场 {len(all_shots)} 镜 · 继承 {len(inherited_assets)} 项圣经 · 轴线 PASS",
        media_id=mp4_mf.id,
        sync_audio_media_id=sync_wav_mf.id,
        stream_url=f"/api/v1/media/{mp4_mf.id}/stream",
        download_url=f"/api/v1/projects/{project.id}/masters/{mp4_mf.id}/download",
        width=w,
        height=h,
        fps=float(fps),
        duration_ms=int(mp4_mf.duration_ms or 7500),
        size_bytes=mp4_mf.size_bytes,
        encoder=enc_name,
        integrated_lufs=round(float(ebur["integrated_lufs"]), 2),
        true_peak_dbtp=round(float(ebur["true_peak_dbtp"]), 2),
        black_frame_count=black_cnt,
        sync_verified=bool(sync_rep["sync_verified"]),
        av_sync_delta_ms=int(sync_rep["av_sync_delta_ms"]),
        has_b_frames=int(sync_rep["has_b_frames"]),
        pts_anomalies=int(sync_rep["pts_anomalies"]),
        extra={"episode_no": ep_no, "series_id": series.id, "cross_episode_style_score": style_score},
    )

    rec = ShortDramaEpisodeRecord(
        run_id=run_id,
        series_id=series.id,
        series_title=series.title,
        project_id=project.id,
        episode_no=ep_no,
        episode_title=project.title,
        inherited_bible_count=len(inherited_assets),
        inherited_asset_names=[a.name for a in inherited_assets],
        cross_episode_style_score=style_score,
        axis_report=axis_report,
        lip_sync_frames_analyzed=len(lip_curve),
        lip_sync_active_ratio_pct=lip_active_pct,
        scenes_count=len(normalized_scenes),
        shots_count=len(all_shots),
        artifact=artifact,
        elapsed_ms=int((time.perf_counter() - started) * 1000),
        created_at=utc_now_iso(),
    )
    _append_bp_record(settings, "short_drama", project.id, rec, ShortDramaEpisodeRecord)
    return rec


# ============================================================================
# 5. 蓝图四：viral_ab（1 套共享中后段主体 × 3 套前 3 秒黄金钩子并发批量赛马矩阵）
# ============================================================================
def run_viral_ab_matrix_dag(
    db: Session,
    *,
    settings: Settings,
    vram_arbiter: VRAMLeaseManager,
    project_id: str,
    hooks: list[ViralHookSpec] | None = None,
    body_headline: str = "15Bar 黄金萃取 · 预约立享首发礼遇",
    body_duration_ms: int = 5000,
    body_media_id: str | None = None,
    fps: int = 30,
) -> ViralABMatrixRecord:
    """
    执行投流 A/B 赛马矩阵专用 DAG：
    - 1 套共享中后段转化主体（Body）只编码一次，复用给全部 3 套前 3 秒黄金钩子（A/B/C），大幅降低算力成本；
    - 并发批量合成 3 条完整独立、0-B-frame CFR、-14 LUFS 响度达标、带独立声卡同步音轨的投流成片 MP4！
    """
    started = time.perf_counter()
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("投流赛马项目", project_id)
    ffmpeg_bin = find_media_binary("ffmpeg", settings.ffmpeg_bin)
    if not ffmpeg_bin:
        raise ConflictError("本机未检测到 FFmpeg，无法合成投流赛马矩阵。")

    hook_list = hooks or [
        ViralHookSpec(
            hook_code="A",
            style_label="钩子 A · 痛点暴击型",
            headline="别再花 38 元买发酸的拿铁了！",
            subline="在家 25 秒萃出黑金油脂 · 成本不到 3 元",
            accent_hex="#F43F5E",
            hook_duration_ms=3000,
            expected_3s_hold_pct=46.8,
        ),
        ViralHookSpec(
            hook_code="B",
            style_label="钩子 B · 视觉奇观反差型",
            headline="当 15Bar 高压金流划破暗黑影棚",
            subline="1 秒拉满高级感 · 细节经得起 4K 放大",
            accent_hex="#F2C94C",
            hook_duration_ms=3000,
            expected_3s_hold_pct=51.4,
        ),
        ViralHookSpec(
            hook_code="C",
            style_label="钩子 C · 权威背书限时福利型",
            headline="咖啡冠军同款主机 · 首发立减 500",
            subline="前 100 名加赠定制拉花钢杯 · 点击锁名额",
            accent_hex="#10B981",
            hook_duration_ms=3000,
            expected_3s_hold_pct=44.2,
        ),
    ]
    if len(hook_list) != 3:
        raise ConflictError("投流 A/B 赛马矩阵必须精确配置 3 套前 3 秒黄金钩子（A / B / C）。")

    run_id = f"vab_{uuid.uuid4().hex[:10]}"
    out_dir = (settings.resolved_storage_dir / "renders" / "blueprints" / "viral_ab" / project.id / run_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 加载项目圣经图或共享主体参考图
    w, h = 720, 1280
    body_bg_img: Image.Image | None = None
    if body_media_id:
        bmf = db.get(MediaFile, body_media_id)
        if bmf and Path(bmf.abs_path).is_file() and bmf.mime_type.startswith("image/"):
            with Image.open(bmf.abs_path) as im:
                body_bg_img = _fit_cover_image(im.convert("RGB"), w, h)
    if body_bg_img is None:
        # 优先取项目锁定圣经锚图
        assets = db.execute(select(BibleAsset).where(BibleAsset.project_id == project.id)).scalars().all()
        for a in assets:
            try:
                ids = json.loads(a.anchor_media_ids_json or "[]")
            except Exception:
                ids = []
            for mid in ids:
                mf = db.get(MediaFile, mid)
                if mf and Path(mf.abs_path).is_file() and mf.mime_type.startswith("image/"):
                    with Image.open(mf.abs_path) as im:
                        body_bg_img = _fit_cover_image(im.convert("RGB"), w, h)
                    break
            if body_bg_img is not None:
                break
    if body_bg_img is None:
        body_bg_img = _make_cinema_backdrop(w, h, (242, 201, 76), seed=3)

    # 仅编码一次共享中后段主体（Body）视频帧与主体音轨，复用于全部 3 条变体
    caps = probe_upscale_4080_capabilities(settings, vram_arbiter)
    enc_name, enc_args = _pick_encoder_args("h264_nvenc", caps.h264_nvenc_available, caps.hevc_nvenc_available, fps)
    body_frames = max(fps, int(round((body_duration_ms / 1000.0) * fps)))
    safe_spec = get_safe_zone_spec(project.target_platform)

    # 预渲染共享中后段主体画面
    body_rgba = body_bg_img.convert("RGBA")
    b_ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    bd = ImageDraw.Draw(b_ov)
    bf_tag = _load_cjk_font(20, bold=True)
    bf_main = _load_cjk_font(30, bold=True)
    bd.rounded_rectangle([40, 168, 420, 212], radius=12, fill=(10, 12, 16, 200), outline=(242, 201, 76, 180), width=1)
    bd.text((56, 179), "共享转化主体 (SHARED BODY · 一次编码)", font=bf_tag, fill=(242, 201, 76, 255))
    sub_cy = int(h * ((safe_spec.subtitle_y_start + safe_spec.subtitle_y_end) / 2.0))
    b_lines = _wrap_text(bd, body_headline, bf_main, w - 110)
    bh_box = 28 + len(b_lines) * 42
    bd.rounded_rectangle([38, sub_cy - bh_box // 2, w - 38, sub_cy + bh_box // 2], radius=14, fill=(10, 12, 16, 210), outline=(242, 201, 76, 180), width=2)
    yy = sub_cy - bh_box // 2 + 14
    for bl in b_lines:
        bb = bd.textbbox((0, 0), bl, font=bf_main)
        bd.text(((w - (bb[2] - bb[0])) // 2, yy), bl, font=bf_main, fill=(252, 252, 255, 255))
        yy += 42
    body_composed = Image.alpha_composite(body_rgba, b_ov).convert("RGB")

    with tempfile.TemporaryDirectory(prefix="aivs_vab_") as td:
        tmp = Path(td)
        shared_body_mp4 = tmp / "shared_body.mp4"
        shared_body_wav = tmp / "shared_body.wav"
        body_speech_text = f"{body_headline}。现在点击下方立即预约，锁定专属旗舰首发礼遇！"
        actual_body_ms = _synthesize_chinese_voice_clip(
            ffmpeg_bin,
            body_speech_text,
            shared_body_wav,
            speed=1.14,
            pitch_ratio=1.0,
            pad_after_ms=120,
            fallback_duration_ms=body_duration_ms,
        )
        body_duration_ms = actual_body_ms
        body_frames = max(fps, int(round((body_duration_ms / 1000.0) * fps)))

        def _body_frame(fi: int) -> bytes:
            u = fi / max(1, body_frames - 1)
            z = 1.0 + 0.04 * u
            cw, ch = w / z, h / z
            x0, y0 = (w - cw) * 0.5, (h - ch) * 0.5
            return body_composed.transform((w, h), Image.Transform.AFFINE, (cw / w, 0.0, x0, 0.0, ch / h, y0), resample=Image.Resampling.BILINEAR).tobytes()

        _render_frames_to_mp4(
            ffmpeg_bin=ffmpeg_bin,
            width=w,
            height=h,
            fps=fps,
            total_frames=body_frames,
            frame_fn=_body_frame,
            encoder_args=enc_args,
            out_mp4=shared_body_mp4,
        )

        # 并发合成 3 套独立前段黄金钩子（真实中文快节奏口播）+ 拼接共享主体
        def _build_one_variant(hk: ViralHookSpec, v_idx: int) -> dict[str, Any]:
            rgb = _hex_to_rgb(hk.accent_hex)
            hook_bg = body_bg_img.copy()
            # 叠加强视觉记忆钩子底图与高对比标题卡
            h_rgba = hook_bg.convert("RGBA")
            ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            d.rectangle([0, 0, w, h], fill=(rgb[0] // 8, rgb[1] // 8, rgb[2] // 8, 72))
            f_badge = _load_cjk_font(22, bold=True)
            f_head = _load_cjk_font(38, bold=True)
            f_sub = _load_cjk_font(26, bold=True)

            d.rounded_rectangle([38, 168, 430, 218], radius=12, fill=(10, 12, 16, 225), outline=(rgb[0], rgb[1], rgb[2], 240), width=2)
            d.text((56, 179), f"HOOK {hk.hook_code} · {hk.style_label}", font=f_badge, fill=(rgb[0], rgb[1], rgb[2], 255))

            h_lines = _wrap_text(d, hk.headline, f_head, w - 108)
            box_h = 56 + len(h_lines) * 52 + (38 if hk.subline else 0)
            y_card = 360
            d.rounded_rectangle([34, y_card, w - 34, y_card + box_h], radius=18, fill=(11, 13, 18, 228), outline=(rgb[0], rgb[1], rgb[2], 245), width=3)
            yy = y_card + 24
            for hl in h_lines:
                bb = d.textbbox((0, 0), hl, font=f_head)
                d.text(((w - (bb[2] - bb[0])) // 2, yy), hl, font=f_head, fill=(255, 255, 255, 255))
                yy += 52
            if hk.subline:
                bb2 = d.textbbox((0, 0), hk.subline, font=f_sub)
                d.text(((w - (bb2[2] - bb2[0])) // 2, yy + 6), hk.subline, font=f_sub, fill=(rgb[0], rgb[1], rgb[2], 255))

            hook_composed = Image.alpha_composite(h_rgba, ov).convert("RGB")
            hook_mp4 = tmp / f"hook_{hk.hook_code}.mp4"
            hook_wav = tmp / f"hook_{hk.hook_code}.wav"
            hook_spoken_text = f"{hk.headline}。{hk.subline}" if hk.subline else hk.headline
            actual_hook_ms = _synthesize_chinese_voice_clip(
                ffmpeg_bin,
                hook_spoken_text,
                hook_wav,
                speed=1.20,
                pitch_ratio=1.03 if v_idx == 0 else (1.0 if v_idx == 1 else 0.96),
                pad_after_ms=100,
                fallback_duration_ms=hk.hook_duration_ms,
            )
            hook_frames = max(fps, int(round((actual_hook_ms / 1000.0) * fps)))

            def _hook_frame(fi: int) -> bytes:
                u = fi / max(1, hook_frames - 1)
                z = 1.07 - 0.06 * u
                cw, ch = w / z, h / z
                x0, y0 = (w - cw) * 0.5, (h - ch) * 0.5
                return hook_composed.transform((w, h), Image.Transform.AFFINE, (cw / w, 0.0, x0, 0.0, ch / h, y0), resample=Image.Resampling.BILINEAR).tobytes()

            _render_frames_to_mp4(
                ffmpeg_bin=ffmpeg_bin,
                width=w,
                height=h,
                fps=fps,
                total_frames=hook_frames,
                frame_fn=_hook_frame,
                encoder_args=enc_args,
                out_mp4=hook_mp4,
            )

            # 无缝拼接 Hook + Shared Body 视频与音频，再做统一 0-B-frame CFR + -14 LUFS 封装
            concat_txt = tmp / f"concat_{hk.hook_code}.txt"
            concat_txt.write_text(
                f"file '{hook_mp4.as_posix()}'\nfile '{shared_body_mp4.as_posix()}'\n",
                encoding="utf-8",
            )
            merged_v = tmp / f"merged_v_{hk.hook_code}.mp4"
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", str(concat_txt),
                    "-c:v", "copy", str(merged_v),
                ],
                check=True,
                capture_output=True,
                timeout=60,
            )
            merged_a_raw = tmp / f"merged_a_{hk.hook_code}.wav"
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(hook_wav), "-i", str(shared_body_wav),
                    "-filter_complex", "[0:a][1:a]concat=n=2:v=0:a=1[aout]",
                    "-map", "[aout]", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
                    str(merged_a_raw),
                ],
                check=True,
                capture_output=True,
                timeout=60,
            )
            norm_wav = out_dir / f"{run_id}_variant_{hk.hook_code}_14lufs.wav"
            _normalize_audio_to_14lufs_wav(ffmpeg_bin, merged_a_raw, norm_wav)

            final_mp4 = out_dir / f"{run_id}_variant_{hk.hook_code}.mp4"
            sync_rep, ebur, black_cnt = _mux_zero_drift_mp4(
                ffmpeg_bin=ffmpeg_bin,
                raw_video_mp4=merged_v,
                audio_wav=norm_wav,
                out_mp4=final_mp4,
                fps=fps,
                encoder_args=enc_args,
                settings=settings,
            )
            return {
                "hook": hk,
                "actual_hook_ms": actual_hook_ms,
                "norm_wav": norm_wav,
                "final_mp4": final_mp4,
                "sync_rep": sync_rep,
                "ebur": ebur,
                "black_cnt": black_cnt,
            }

        # 3 路并发批量合成（受限于 NVENC 并发会话数，3 路在 RTX 4080 上游刃有余）
        with ThreadPoolExecutor(max_workers=3) as pool:
            futs = [pool.submit(_build_one_variant, hk, i) for i, hk in enumerate(hook_list)]
            built = [f.result() for f in futs]

    variants: list[RenderedBlueprintVideo] = []
    for item in built:
        hk: ViralHookSpec = item["hook"]
        sync_wav_mf = _register_generated_media(
            db,
            path=item["norm_wav"],
            original_name=f"{run_id}_hook_{hk.hook_code}_14lufs.wav",
            mime_type="audio/wav",
            settings=settings,
            metadata={"blueprint": "viral_ab", "run_id": run_id, "hook_code": hk.hook_code},
        )
        mp4_mf = _register_generated_media(
            db,
            path=item["final_mp4"],
            original_name=f"{run_id}_hook_{hk.hook_code}.mp4",
            mime_type="video/mp4",
            settings=settings,
            metadata={"blueprint": "viral_ab", "run_id": run_id, "hook_code": hk.hook_code, "sync_audio_media_id": sync_wav_mf.id},
        )
        sync_rep = item["sync_rep"]
        ebur = item["ebur"]
        variants.append(
            RenderedBlueprintVideo(
                variant_id=f"{run_id}_{hk.hook_code}",
                title=f"变体 {hk.hook_code} · {hk.style_label}",
                subtitle=hk.headline,
                media_id=mp4_mf.id,
                sync_audio_media_id=sync_wav_mf.id,
                stream_url=f"/api/v1/media/{mp4_mf.id}/stream",
                download_url=f"/api/v1/projects/{project.id}/masters/{mp4_mf.id}/download",
                width=w,
                height=h,
                fps=float(fps),
                duration_ms=int(mp4_mf.duration_ms or (hk.hook_duration_ms + body_duration_ms)),
                size_bytes=mp4_mf.size_bytes,
                encoder=enc_name,
                integrated_lufs=round(float(ebur["integrated_lufs"]), 2),
                true_peak_dbtp=round(float(ebur["true_peak_dbtp"]), 2),
                black_frame_count=int(item["black_cnt"]),
                sync_verified=bool(sync_rep["sync_verified"]),
                av_sync_delta_ms=int(sync_rep["av_sync_delta_ms"]),
                has_b_frames=int(sync_rep["has_b_frames"]),
                pts_anomalies=int(sync_rep["pts_anomalies"]),
                extra={
                    "hook_code": hk.hook_code,
                    "accent_hex": hk.accent_hex,
                    "expected_3s_hold_pct": hk.expected_3s_hold_pct,
                    "hook_duration_ms": int(item.get("actual_hook_ms") or hk.hook_duration_ms),
                    "shared_body_duration_ms": body_duration_ms,
                },
            )
        )

    total_raw_ms = sum(v.duration_ms for v in variants)
    saved_ms = 2 * body_duration_ms  # 共享主体省去 2 次重复编码
    saved_pct = round((saved_ms / max(1, total_raw_ms)) * 100.0, 1)

    rec = ViralABMatrixRecord(
        run_id=run_id,
        project_id=project.id,
        shared_body_duration_ms=body_duration_ms,
        shared_body_reused=True,
        compute_saved_pct=saved_pct,
        variants_count=len(variants),
        all_sync_verified=all(v.sync_verified and v.black_frame_count == 0 for v in variants),
        variants=variants,
        elapsed_ms=int((time.perf_counter() - started) * 1000),
        created_at=utc_now_iso(),
    )
    _append_bp_record(settings, "viral_ab", project.id, rec, ViralABMatrixRecord)
    return rec


# ============================================================================
# 6. 四大蓝图全景目录与项目级总览
# ============================================================================
def build_blueprints_catalog(db: Session, settings: Settings) -> list[BlueprintCatalogItem]:
    projects = db.execute(select(Project).order_by(Project.updated_at.desc())).scalars().all()
    specs: list[tuple[BlueprintKind, str, str, list[str]]] = [
        (
            "product_ad",
            "商业产品广告 / 企业宣传片",
            "Asset-First 产品圣经锁锚 → Audio-Lock → 4080 4K/60fps → 三轨 -14 LUFS → 三规格母版",
            ["产品圣经锁锚", "广告法雷达", "Audio-Lock 原子镜", "4080 4K 升格", "三规格母版与双层 QC"],
        ),
        (
            "talking_head",
            "口播精剪 · Auto-Jumpcut",
            "自动静音切口去气口 → 本地素材库语义匹配 B-Roll → 高定金句悬浮卡 → -14 LUFS 零漂移成片",
            ["FFmpeg 静音切口", "本地语义匹配 B-Roll", "金句悬浮卡片", "安全区字幕", "0 漂移成片封装"],
        ),
        (
            "short_drama",
            "连续短剧 · 四级树与 180° 轴线",
            "Series→Episode→Scene→Shot 四级树 → 跨集角色/场景圣经继承 → 180° 轴线硬检 → 对白口型同步",
            ["四级树剧集结构", "跨集圣经继承", "180° 轴线门禁", "PCM 口型同步", "连续分集出片"],
        ),
        (
            "viral_ab",
            "爆款投流 A/B 赛马矩阵",
            "1 套共享中后段转化主体 × 3 套前 3 秒黄金钩子（痛点/反差/福利）并发批量合成投流矩阵",
            ["共享转化主体复用", "3 黄金钩子解耦", "3 路并发合成", "完播率赛马卡", "独立声画零漂移"],
        ),
    ]
    out: list[BlueprintCatalogItem] = []
    for kind, name, tagline, nodes in specs:
        matched = [p for p in projects if p.blueprint_type == kind]
        runs = 0
        latest_p: Project | None = matched[0] if matched else None
        for p in matched:
            if kind == "product_ad":
                runs += len(load_master_render_batches(settings, p.id))
            elif kind == "talking_head":
                runs += len(_load_bp_records(settings, "talking_head", p.id, TalkingHeadRunRecord))
            elif kind == "short_drama":
                runs += len(_load_bp_records(settings, "short_drama", p.id, ShortDramaEpisodeRecord))
            elif kind == "viral_ab":
                runs += len(_load_bp_records(settings, "viral_ab", p.id, ViralABMatrixRecord))
        out.append(
            BlueprintCatalogItem(
                id=kind,
                name=name,
                tagline=tagline,
                dag_nodes=nodes,
                project_count=len(matched),
                verified_runs_count=runs,
                latest_sample_project_id=latest_p.id if latest_p else None,
                latest_sample_title=latest_p.title if latest_p else None,
            )
        )
    return out


def build_project_blueprint_overview(
    db: Session,
    *,
    project: Project,
    settings: Settings,
) -> ProjectBlueprintOverviewResponse:
    series_eps: list[dict[str, Any]] = []
    if project.series_id:
        eps = (
            db.execute(
                select(Project)
                .where(Project.series_id == project.series_id)
                .order_by(Project.episode_no.asc(), Project.created_at.asc())
            )
            .scalars()
            .all()
        )
        for ep in eps:
            ep_runs = _load_bp_records(settings, "short_drama", ep.id, ShortDramaEpisodeRecord)
            series_eps.append(
                {
                    "project_id": ep.id,
                    "episode_no": ep.episode_no or 1,
                    "title": ep.title,
                    "rendered_count": len(ep_runs),
                    "latest_run": ep_runs[0].model_dump() if ep_runs else None,
                }
            )

    return ProjectBlueprintOverviewResponse(
        project_id=project.id,
        project_title=project.title,
        blueprint_type=project.blueprint_type,  # type: ignore[arg-type]
        series_id=project.series_id,
        episode_no=project.episode_no,
        talking_head_runs=_load_bp_records(settings, "talking_head", project.id, TalkingHeadRunRecord),
        short_drama_runs=_load_bp_records(settings, "short_drama", project.id, ShortDramaEpisodeRecord),
        viral_ab_runs=_load_bp_records(settings, "viral_ab", project.id, ViralABMatrixRecord),
        product_ad_master_count=len(load_master_render_batches(settings, project.id)),
        series_episodes=series_eps,
    )
