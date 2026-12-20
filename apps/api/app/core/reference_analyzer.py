from __future__ import annotations

import asyncio
import json
import math
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field

from app.core.config import Settings
from app.core.database import DatabaseManager
from app.core.media_probe import find_media_binary, probe_media_file
from app.models.domain import MediaFile, Project, utc_now_iso
from app.providers.base import SceneBeatDNA, VideoStructureDNA
from app.providers.billing import BillableProviderGateway

ProgressCallback = Callable[[int, str, dict[str, Any] | None], None]
CancelCheckCallback = Callable[[], None]

_SHOWINFO_PTS_RE = re.compile(r"pts_time:\s*([0-9]+(?:\.[0-9]+)?)")
_SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9]+(?:\.[0-9]+)?)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9]+(?:\.[0-9]+)?)\s*\|\s*silence_duration:\s*([0-9]+(?:\.[0-9]+)?)")
_EBUR_I_RE = re.compile(r"Integrated loudness:\s*(?:\r?\n)+\s*I:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*LUFS")
_EBUR_LRA_RE = re.compile(r"\bLRA:\s*([0-9]+(?:\.[0-9]+)?)\s*LU")
_EBUR_PEAK_RE = re.compile(r"True peak:[\s\S]*?Peak:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*dBFS|^\s*Peak:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*dBFS", re.MULTILINE)


class SilenceSegment(BaseModel):
    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., ge=0)
    duration_ms: int = Field(..., ge=0)


class AudioCadenceMetrics(BaseModel):
    has_audio: bool = False
    integrated_lufs: float | None = None
    loudness_range_lu: float | None = None
    true_peak_dbfs: float | None = None
    silence_segments: list[SilenceSegment] = Field(default_factory=list)
    speech_activity_segments: list[SilenceSegment] = Field(default_factory=list)
    speech_ratio_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    audio_rhythm_label: str = "无音轨（纯视觉节奏驱动）"


class HookAnalysis(BaseModel):
    window_ms: int = Field(default=3000, ge=500, le=10000)
    cuts_in_hook: int = Field(default=0, ge=0)
    first_cut_ms: int | None = None
    hook_intensity: Literal["high", "medium", "low"] = "medium"
    hook_summary: str
    recommended_hook_formula: str


class ReferenceBeatDetail(BaseModel):
    beat_index: int = Field(..., ge=1)
    start_ms: int = Field(..., ge=0)
    end_ms: int = Field(..., gt=0)
    duration_ms: int = Field(..., ge=1)
    cut_type: Literal["hard_cut", "virtual_cadence"] = "hard_cut"
    shot_scale: str
    camera_motion: str
    visual_focus: str
    emotion_beat: str
    in_hook_window: bool = False
    has_frame_thumb: bool = False
    frame_url: str | None = None


class ShotDurationHistogram(BaseModel):
    ultra_fast_under_1500ms: int = 0
    fast_1500_3000ms: int = 0
    standard_3000_5000ms: int = 0
    slow_over_5000ms: int = 0


class ReferenceVideoMeta(BaseModel):
    duration_ms: int = Field(..., ge=1)
    width: int | None = None
    height: int | None = None
    resolution: str
    fps: float
    aspect_ratio_label: str
    has_audio: bool = False
    video_codec: str | None = None
    audio_codec: str | None = None


class ReferenceAnalysisResult(BaseModel):
    """入口 01 多模态参考片拆解完整落盘契约（《爆款节奏骨架 JSON》）。"""

    analysis_id: str
    project_id: str
    media_id: str
    media_name: str
    analyzed_at: str
    provider: str
    model_name: str
    is_mock: bool = False
    cost_cny: float = Field(default=0.0, ge=0.0)
    ledger_ids: list[str] = Field(default_factory=list)
    scene_cut_threshold: float = Field(default=0.20, ge=0.05, le=0.95)
    video_meta: ReferenceVideoMeta
    hard_cut_count: int = Field(default=0, ge=0)
    total_beats: int = Field(default=1, ge=1)
    cuts_per_minute: float = Field(default=0.0, ge=0.0)
    average_shot_ms: int = Field(..., ge=1)
    min_shot_ms: int = Field(..., ge=1)
    max_shot_ms: int = Field(..., ge=1)
    shot_duration_histogram: ShotDurationHistogram
    hook: HookAnalysis
    audio_cadence: AudioCadenceMetrics
    dna: VideoStructureDNA
    beats: list[ReferenceBeatDetail] = Field(default_factory=list)
    brief_injection_snippet: str


@dataclass(frozen=True)
class RawBeatSpan:
    start_ms: int
    end_ms: int
    cut_type: Literal["hard_cut", "virtual_cadence"]


def _infer_aspect_label(width: int | None, height: int | None) -> str:
    if not width or not height or width <= 0 or height <= 0:
        return "未知画幅"
    ratio = width / height
    if abs(ratio - 9 / 16) < 0.08:
        return "9:16 竖屏"
    if abs(ratio - 16 / 9) < 0.08:
        return "16:9 横屏"
    if abs(ratio - 1.0) < 0.08:
        return "1:1 方屏"
    if abs(ratio - 4 / 5) < 0.08:
        return "4:5 信息流"
    return f"{width}:{height}"


def detect_physical_scene_cuts(
    video_path: Path,
    *,
    settings: Settings,
    threshold: float = 0.20,
    duration_ms: int,
    min_cut_gap_ms: int = 600,
) -> list[int]:
    """
    使用 FFmpeg 全通道 RGB24 缩放场景变化检测真实物理硬切点（毫秒）。
    相比纯亮度 Y 通道检测，RGB24 可精准捕获等亮度不同色相的商业棚拍硬切；
    先缩放到 320px 宽再检测，4K 素材亦可在 1-2 秒内完成扫描。
    """
    ffmpeg = find_media_binary("ffmpeg", settings.ffmpeg_bin)
    if not ffmpeg:
        return []

    safe_threshold = max(0.05, min(0.95, float(threshold)))
    vf = f"scale=320:-2,format=rgb24,select=gt(scene\\,{safe_threshold:.3f}),showinfo"
    proc = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-i",
            str(video_path),
            "-vf",
            vf,
            "-an",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )
    if proc.returncode != 0 and not proc.stderr:
        return []

    raw_cuts_ms: list[int] = []
    for line in proc.stderr.splitlines():
        if "pts_time:" not in line:
            continue
        m = _SHOWINFO_PTS_RE.search(line)
        if not m:
            continue
        ts_ms = int(round(float(m.group(1)) * 1000.0))
        if 350 <= ts_ms <= max(350, duration_ms - 450):
            raw_cuts_ms.append(ts_ms)

    # 滤除闪白/频闪引起的过密连切
    filtered: list[int] = []
    for ts in sorted(raw_cuts_ms):
        if not filtered or (ts - filtered[-1]) >= min_cut_gap_ms:
            filtered.append(ts)
    return filtered


def build_beat_spans(
    duration_ms: int,
    hard_cuts_ms: list[int],
    *,
    max_virtual_segment_ms: int = 5500,
    target_cadence_ms: int = 3000,
) -> list[RawBeatSpan]:
    """
    将物理硬切点构造成连续无断缝的 `[0, duration_ms]` 镜头区间；
    对超长无切镜头（如 >5.5s 的一镜到底），按商业 3s 节拍标注 `virtual_cadence` 辅助子拍，
    但完整保留真实 `hard_cut` 标记不做虚假造数。
    """
    safe_duration = max(500, int(duration_ms))
    boundaries = [0, *sorted(c for c in hard_cuts_ms if 350 <= c <= safe_duration - 450), safe_duration]

    spans: list[RawBeatSpan] = []
    for i in range(len(boundaries) - 1):
        seg_start = boundaries[i]
        seg_end = boundaries[i + 1]
        seg_len = seg_end - seg_start
        if seg_len <= 0:
            continue

        if seg_len <= max_virtual_segment_ms:
            cut_type: Literal["hard_cut", "virtual_cadence"] = "hard_cut" if (i > 0 or len(hard_cuts_ms) > 0) else "virtual_cadence"
            spans.append(RawBeatSpan(start_ms=seg_start, end_ms=seg_end, cut_type=cut_type))
        else:
            # 超长镜拆分为可拍参考节拍段，首段继承物理切入属性，后续标注 virtual_cadence
            parts = max(2, int(round(seg_len / float(target_cadence_ms))))
            step = seg_len // parts
            cursor = seg_start
            for p_idx in range(parts):
                p_end = seg_end if p_idx == parts - 1 else min(seg_end, cursor + step)
                if p_end <= cursor:
                    continue
                ctype: Literal["hard_cut", "virtual_cadence"] = (
                    "hard_cut" if (p_idx == 0 and (i > 0 or len(hard_cuts_ms) > 0)) else "virtual_cadence"
                )
                spans.append(RawBeatSpan(start_ms=cursor, end_ms=p_end, cut_type=ctype))
                cursor = p_end

    if not spans:
        spans.append(RawBeatSpan(start_ms=0, end_ms=safe_duration, cut_type="virtual_cadence"))
    return spans


def analyze_audio_cadence(
    video_path: Path,
    *,
    settings: Settings,
    duration_ms: int,
    has_audio_hint: bool,
) -> AudioCadenceMetrics:
    """用 FFmpeg silencedetect + ebur128 真实测量集成响度、真峰值、静音停顿与人声活跃区间。"""
    if not has_audio_hint:
        return AudioCadenceMetrics(has_audio=False, audio_rhythm_label="无音轨（纯视觉节拍）")

    ffmpeg = find_media_binary("ffmpeg", settings.ffmpeg_bin)
    if not ffmpeg:
        return AudioCadenceMetrics(has_audio=True, audio_rhythm_label="含音轨（FFmpeg 不可用，已跳过声学检测）")

    proc = subprocess.run(
        [
            ffmpeg,
            "-hide_banner",
            "-i",
            str(video_path),
            "-vn",
            "-af",
            "silencedetect=n=-35dB:d=0.35,ebur128=peak=true",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    stderr = proc.stderr or ""
    if proc.returncode != 0 and (
        "Output file does not contain any stream" in stderr
        or "does not contain any stream" in stderr
        or "matches no streams" in stderr
    ):
        return AudioCadenceMetrics(has_audio=False, audio_rhythm_label="无有效音轨")

    silences: list[SilenceSegment] = []
    open_start_ms: int | None = None
    for line in stderr.splitlines():
        ms_start = _SILENCE_START_RE.search(line)
        if ms_start:
            open_start_ms = max(0, int(round(float(ms_start.group(1)) * 1000.0)))
            continue
        ms_end = _SILENCE_END_RE.search(line)
        if ms_end:
            end_ms = min(duration_ms, int(round(float(ms_end.group(1)) * 1000.0)))
            dur_ms = max(0, int(round(float(ms_end.group(2)) * 1000.0)))
            start_ms = open_start_ms if open_start_ms is not None else max(0, end_ms - dur_ms)
            if end_ms > start_ms:
                silences.append(SilenceSegment(start_ms=start_ms, end_ms=end_ms, duration_ms=end_ms - start_ms))
            open_start_ms = None

    if open_start_ms is not None and open_start_ms < duration_ms:
        silences.append(
            SilenceSegment(
                start_ms=open_start_ms,
                end_ms=duration_ms,
                duration_ms=duration_ms - open_start_ms,
            )
        )

    # 反推声音活跃区间
    active: list[SilenceSegment] = []
    cursor = 0
    for s in sorted(silences, key=lambda x: x.start_ms):
        if s.start_ms > cursor + 80:
            active.append(SilenceSegment(start_ms=cursor, end_ms=s.start_ms, duration_ms=s.start_ms - cursor))
        cursor = max(cursor, s.end_ms)
    if duration_ms > cursor + 80:
        active.append(SilenceSegment(start_ms=cursor, end_ms=duration_ms, duration_ms=duration_ms - cursor))

    active_total = sum(a.duration_ms for a in active)
    speech_ratio = round(min(100.0, max(0.0, (active_total / max(1, duration_ms)) * 100.0)), 1)

    lufs_match = _EBUR_I_RE.search(stderr)
    integrated_lufs = round(float(lufs_match.group(1)), 1) if lufs_match else None

    lra_matches = _EBUR_LRA_RE.findall(stderr)
    loudness_range = round(float(lra_matches[-1]), 1) if lra_matches else None

    peak_matches = _EBUR_PEAK_RE.findall(stderr)
    true_peak = None
    if peak_matches:
        last_p = peak_matches[-1]
        raw_p = last_p[0] or last_p[1]
        if raw_p:
            true_peak = round(float(raw_p), 1)

    if speech_ratio >= 82.0:
        rhythm_label = "高密连贯声场（紧凑口播/满铺配乐，停顿极少）"
    elif speech_ratio >= 50.0:
        rhythm_label = "呼吸感商业节奏（张弛有度，含明确气口转场）"
    elif speech_ratio > 0:
        rhythm_label = "留白氛围音轨（大片式音效点缀与长静音反差）"
    else:
        rhythm_label = "全静音音轨（建议配音与 SFX 重建）"

    return AudioCadenceMetrics(
        has_audio=True,
        integrated_lufs=integrated_lufs,
        loudness_range_lu=loudness_range,
        true_peak_dbfs=true_peak,
        silence_segments=silences[:40],
        speech_activity_segments=active[:40],
        speech_ratio_pct=speech_ratio,
        audio_rhythm_label=rhythm_label,
    )


def extract_beat_thumbnails(
    video_path: Path,
    spans: list[RawBeatSpan],
    *,
    analysis_id: str,
    project_id: str,
    settings: Settings,
    max_thumbs: int = 24,
    check_cancelled: CancelCheckCallback | None = None,
) -> dict[int, str]:
    """为拆解出的每个镜头抽取中点真实帧缩略图，落盘至受控缩略图目录并返回只读 API 路径。"""
    ffmpeg = find_media_binary("ffmpeg", settings.ffmpeg_bin)
    if not ffmpeg:
        return {}

    out_dir = (settings.thumbs_dir / "ref_analysis" / analysis_id).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    frame_urls: dict[int, str] = {}

    for idx, span in enumerate(spans[:max_thumbs], start=1):
        if check_cancelled:
            check_cancelled()
        mid_sec = max(0.0, ((span.start_ms + span.end_ms) / 2.0) / 1000.0)
        target = out_dir / f"beat_{idx:03d}.jpg"
        proc = subprocess.run(
            [
                ffmpeg,
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{mid_sec:.3f}",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-vf",
                "scale=480:-2",
                "-q:v",
                "4",
                str(target),
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if proc.returncode == 0 and target.is_file() and target.stat().st_size > 0:
            frame_urls[idx] = f"/api/v1/projects/{project_id}/reference-analysis/{analysis_id}/beats/{idx}/frame"

    return frame_urls


def _build_histogram(spans: list[RawBeatSpan]) -> ShotDurationHistogram:
    hist = ShotDurationHistogram()
    for s in spans:
        d = s.end_ms - s.start_ms
        if d < 1500:
            hist.ultra_fast_under_1500ms += 1
        elif d < 3000:
            hist.fast_1500_3000ms += 1
        elif d <= 5000:
            hist.standard_3000_5000ms += 1
        else:
            hist.slow_over_5000ms += 1
    return hist


def _classify_pacing(avg_ms: int, cpm: float) -> str:
    if avg_ms <= 1800 or cpm >= 32:
        return f"爆款高频强刺激（均镜 {avg_ms / 1000:.2f}s · {cpm:.1f} 切/分）"
    if avg_ms <= 3400 or cpm >= 18:
        return f"商业广告黄金节奏（均镜 {avg_ms / 1000:.2f}s · {cpm:.1f} 切/分）"
    if avg_ms <= 5200:
        return f"质感品牌叙事节奏（均镜 {avg_ms / 1000:.2f}s · {cpm:.1f} 切/分）"
    return f"慢镜沉浸电影节奏（均镜 {avg_ms / 1000:.2f}s · {cpm:.1f} 切/分）"


def run_reference_video_analysis(
    *,
    analysis_id: str,
    project_id: str,
    media_id: str,
    db_manager: DatabaseManager,
    settings: Settings,
    provider_gateway: BillableProviderGateway,
    scene_threshold: float = 0.20,
    custom_focus: str = "",
    model_tier: Literal["fast", "balanced", "pro"] = "balanced",
    report_progress: ProgressCallback | None = None,
    check_cancelled: CancelCheckCallback | None = None,
) -> ReferenceAnalysisResult:
    """
    AIVS 2.0 入口 01 多模态参考片拆解完整流水线：
    1. FFprobe 真实参数探测；
    2. FFmpeg RGB24 全通道物理硬切侦测 + 最小间隔去抖与超长镜虚拟节拍标注；
    3. FFmpeg silencedetect + ebur128 真实声学响度与气口分析；
    4. 镜头中点关键帧缩略图抽取；
    5. 经 BillableProviderGateway (@billable_call + 并发预算预占) 调用 VisionUnderstandAdapter 语义融合并精准入账。
    """

    def _emit(pct: int, msg: str, detail: dict[str, Any] | None = None) -> None:
        if check_cancelled:
            check_cancelled()
        if report_progress:
            report_progress(pct, msg, detail)

    with db_manager.session_factory() as db:
        project = db.get(Project, project_id)
        if not project:
            raise ValueError(f"制片项目不存在：{project_id}")
        media = db.get(MediaFile, media_id)
        if not media:
            raise ValueError(f"参考媒体文件不存在：{media_id}")
        if not media.mime_type.startswith("video/"):
            raise ValueError(f"仅支持视频文件拆解，当前媒体类型为：{media.mime_type}")
        video_path = Path(media.abs_path)
        if not video_path.is_file():
            raise FileNotFoundError(f"参考视频物理文件不存在：{video_path}")
        media_name = media.original_name
        project_title = project.title
        blueprint_type = project.blueprint_type
        target_platform = project.target_platform

    _emit(12, f"正在使用 FFprobe 解析参考视频物理参数：{media_name}", {"stage": "ffprobe"})
    probe = probe_media_file(video_path, "video", settings)
    duration_ms = probe.duration_ms or 10_000
    if duration_ms < 500:
        raise ValueError(f"参考视频有效时长过短（{duration_ms}ms），至少需要 0.5 秒视频流")
    width = probe.width
    height = probe.height
    resolution = f"{width}x{height}" if width and height else "1280x720"
    fps = round(float(probe.fps or 25.0), 2)
    video_codec = probe.metadata.get("video_codec")
    audio_codec = probe.metadata.get("audio_codec")
    has_audio = bool(probe.metadata.get("has_audio") or audio_codec)

    video_meta = ReferenceVideoMeta(
        duration_ms=duration_ms,
        width=width,
        height=height,
        resolution=resolution,
        fps=fps,
        aspect_ratio_label=_infer_aspect_label(width, height),
        has_audio=has_audio,
        video_codec=str(video_codec) if video_codec else None,
        audio_codec=str(audio_codec) if audio_codec else None,
    )

    _emit(36, f"正在扫描全通道 RGB24 物理硬切镜头（阈值 {scene_threshold:.2f}）", {"stage": "scene_cut"})
    hard_cuts_ms = detect_physical_scene_cuts(
        video_path,
        settings=settings,
        threshold=scene_threshold,
        duration_ms=duration_ms,
    )
    spans = build_beat_spans(duration_ms, hard_cuts_ms)

    _emit(
        56,
        f"侦测到 {len(hard_cuts_ms)} 处物理硬切（生成 {len(spans)} 个节奏镜头），正在测量音轨响度与静音气口",
        {"stage": "audio_cadence", "hard_cut_count": len(hard_cuts_ms), "beat_count": len(spans)},
    )
    audio_cadence = analyze_audio_cadence(
        video_path,
        settings=settings,
        duration_ms=duration_ms,
        has_audio_hint=has_audio,
    )
    video_meta.has_audio = audio_cadence.has_audio

    _emit(74, f"正在为 {min(len(spans), 24)} 个分镜抽取中点真实帧缩略图", {"stage": "thumbnails"})
    frame_urls = extract_beat_thumbnails(
        video_path,
        spans,
        analysis_id=analysis_id,
        project_id=project_id,
        settings=settings,
        check_cancelled=check_cancelled,
    )

    # 构造融合真实物理先验的导演级 Vision Prompt
    span_lines = [
        f"Beat {i}: {s.start_ms}ms-{s.end_ms}ms ({s.end_ms - s.start_ms}ms, {s.cut_type})"
        for i, s in enumerate(spans[:24], start=1)
    ]
    vision_prompt = (
        f"你是 AIVS 2.0 商业影视拆解总监。请结合以下真实物理拆解数据，为项目「{project_title}」"
        f"（蓝图={blueprint_type}，平台={target_platform}）提取《爆款节奏骨架 JSON》：\n"
        f"- 视频物理信息：{resolution} @ {fps}fps，总长 {duration_ms}ms，硬切 {len(hard_cuts_ms)} 处，节奏分镜 {len(spans)} 段\n"
        f"- 音频响度与节拍：has_audio={audio_cadence.has_audio}, LUFS={audio_cadence.integrated_lufs}, "
        f"活跃占比={audio_cadence.speech_ratio_pct}%, 结论={audio_cadence.audio_rhythm_label}\n"
        f"- 物理时间轴：{'; '.join(span_lines)}\n"
        f"- 导演额外关注点：{custom_focus.strip() or '重点提炼前 3 秒黄金钩子、景别递进与商业卖点出现时机'}\n"
        f"请严格输出符合 VideoStructureDNA Schema 的 JSON。"
    )

    _emit(88, "正在经 @billable_call 计费网关调用多模态 Vision 模型融合语义骨架", {"stage": "vision_fusion"})
    with db_manager.session_factory() as db:
        raw_dna, ledger_rows = asyncio.run(
            provider_gateway.invoke_vision_analyze(
                db,
                project_id=project_id,
                stage="INTAKE",
                video_path=video_path,
                prompt=vision_prompt,
                duration_hint_ms=duration_ms,
                model_tier=model_tier,
                job_id=analysis_id,
            )
        )
        adapter = provider_gateway.registry.get_vision()
        provider_name = adapter.provider_name
        model_name = adapter.model_name
        is_mock = adapter.is_mock
        total_cost_cny = round(sum(float(r.amount_cny) for r in ledger_rows), 4)
        ledger_ids = [r.id for r in ledger_rows]

    # 将模型语义与真实物理切点严密融合（以真实物理 start_ms / end_ms 为唯一权威时间轴！）
    durations = [s.end_ms - s.start_ms for s in spans]
    avg_shot_ms = max(500, int(round(sum(durations) / len(durations))))
    min_shot_ms = min(durations)
    max_shot_ms = max(durations)
    cuts_per_minute = round((len(hard_cuts_ms) / max(0.5, duration_ms / 1000.0)) * 60.0, 1)
    pacing_style = _classify_pacing(avg_shot_ms, cuts_per_minute)

    hook_window_ms = min(3000, duration_ms)
    cuts_in_hook = sum(1 for c in hard_cuts_ms if c <= hook_window_ms)
    first_cut_ms = hard_cuts_ms[0] if hard_cuts_ms else None
    if cuts_in_hook >= 2 or (first_cut_ms is not None and first_cut_ms <= 1600):
        hook_intensity: Literal["high", "medium", "low"] = "high"
        hook_formula = "高能快切强冲击（前 3 秒 ≥ 2 次切换，建议首镜微距悬念 + 次镜核心卖点反差）"
    elif cuts_in_hook == 1:
        hook_intensity = "medium"
        hook_formula = "双镜递进钩子（前 3 秒完成 1 次景别切换，建议痛点/悬念起手 + 2 秒内露出产品主体）"
    else:
        hook_intensity = "low"
        hook_formula = "长镜氛围引入（前 3 秒无物理硬切，依赖运镜推近、光影变化或金句配音抓停留）"

    semantic_beats = raw_dna.scene_beats or []
    default_scales = ["微距特写", "近景", "中景", "产品全景", "细节特写"]
    default_motions = ["快速推近", "水平横移", "稳定固定", "环绕运镜", "缓慢拉远"]
    fused_dna_beats: list[SceneBeatDNA] = []
    detailed_beats: list[ReferenceBeatDetail] = []

    for idx, span in enumerate(spans, start=1):
        sem = semantic_beats[idx - 1] if idx - 1 < len(semantic_beats) else None
        in_hook = span.start_ms < hook_window_ms
        if idx == 1:
            fallback_emotion = "3秒黄金钩子"
            fallback_focus = "开场核心视觉抓手（建议放置产品高光/痛点反差）"
        elif idx == len(spans):
            fallback_emotion = "收口转化爆发"
            fallback_focus = "品牌定版 Packshot 与行动召唤"
        elif in_hook:
            fallback_emotion = "钩子二次拉升"
            fallback_focus = f"前 3 秒承接镜头 #{idx}"
        else:
            fallback_emotion = "卖点递进" if idx % 2 == 0 else "情绪转折"
            fallback_focus = f"中段叙事与材质佐证 #{idx}"

        shot_scale = sem.shot_scale if sem else default_scales[(idx - 1) % len(default_scales)]
        camera_motion = sem.camera_motion if sem else default_motions[(idx - 1) % len(default_motions)]
        visual_focus = sem.visual_focus if (sem and not is_mock) else (sem.visual_focus if (sem and idx == 1) else fallback_focus)
        emotion_beat = sem.emotion_beat if (sem and not is_mock) else fallback_emotion

        fused_dna_beats.append(
            SceneBeatDNA(
                beat_index=idx,
                start_ms=span.start_ms,
                end_ms=span.end_ms,
                shot_scale=shot_scale,
                camera_motion=camera_motion,
                visual_focus=visual_focus,
                emotion_beat=emotion_beat,
            )
        )
        f_url = frame_urls.get(idx)
        detailed_beats.append(
            ReferenceBeatDetail(
                beat_index=idx,
                start_ms=span.start_ms,
                end_ms=span.end_ms,
                duration_ms=span.end_ms - span.start_ms,
                cut_type=span.cut_type,
                shot_scale=shot_scale,
                camera_motion=camera_motion,
                visual_focus=visual_focus,
                emotion_beat=emotion_beat,
                in_hook_window=in_hook,
                has_frame_thumb=bool(f_url),
                frame_url=f_url,
            )
        )

    audio_note_parts = [audio_cadence.audio_rhythm_label]
    if audio_cadence.integrated_lufs is not None:
        audio_note_parts.append(f"集成响度 {audio_cadence.integrated_lufs} LUFS")
    if audio_cadence.true_peak_dbfs is not None:
        audio_note_parts.append(f"真峰值 {audio_cadence.true_peak_dbfs} dBFS")
    if raw_dna.audio_notes:
        audio_note_parts.append(raw_dna.audio_notes)

    fused_dna = VideoStructureDNA(
        duration_ms=duration_ms,
        resolution=resolution,
        fps=fps,
        hook_window_ms=hook_window_ms,
        hook_summary=raw_dna.hook_summary or hook_formula,
        pacing_style=pacing_style,
        average_shot_ms=avg_shot_ms,
        scene_beats=fused_dna_beats,
        visual_keywords=raw_dna.visual_keywords or ["高对比布光", "微距材质", "快切节拍"],
        audio_notes=" · ".join(audio_note_parts),
    )

    hook_obj = HookAnalysis(
        window_ms=hook_window_ms,
        cuts_in_hook=cuts_in_hook,
        first_cut_ms=first_cut_ms,
        hook_intensity=hook_intensity,
        hook_summary=fused_dna.hook_summary,
        recommended_hook_formula=hook_formula,
    )

    snippet = (
        f"【参考片节奏骨架 · {media_name}】总长 {duration_ms / 1000:.1f}s（{resolution}@{fps}fps），"
        f"物理硬切 {len(hard_cuts_ms)} 处（{cuts_per_minute:.1f} 切/分，均镜 {avg_shot_ms / 1000:.2f}s），"
        f"前 3 秒切镜 {cuts_in_hook} 次（{hook_intensity.upper()} 强度钩子：{hook_formula}）；"
        f"声学结构：{audio_cadence.audio_rhythm_label}"
        f"{f'（{audio_cadence.integrated_lufs} LUFS）' if audio_cadence.integrated_lufs is not None else ''}。"
        f"建议正片严格沿用此均镜节奏与 3 秒钩子密度。"
    )

    result = ReferenceAnalysisResult(
        analysis_id=analysis_id,
        project_id=project_id,
        media_id=media_id,
        media_name=media_name,
        analyzed_at=utc_now_iso(),
        provider=provider_name,
        model_name=model_name,
        is_mock=is_mock,
        cost_cny=total_cost_cny,
        ledger_ids=ledger_ids,
        scene_cut_threshold=round(float(scene_threshold), 3),
        video_meta=video_meta,
        hard_cut_count=len(hard_cuts_ms),
        total_beats=len(detailed_beats),
        cuts_per_minute=cuts_per_minute,
        average_shot_ms=avg_shot_ms,
        min_shot_ms=min_shot_ms,
        max_shot_ms=max_shot_ms,
        shot_duration_histogram=_build_histogram(spans),
        hook=hook_obj,
        audio_cadence=audio_cadence,
        dna=fused_dna,
        beats=detailed_beats,
        brief_injection_snippet=snippet,
    )

    # 同步将最新拆解索引写回 MediaFile.metadata_json（严格遵守 11 张表契约，便于资产库跨项目追溯）
    with db_manager.session_factory() as db:
        mf = db.get(MediaFile, media_id)
        if mf is not None:
            try:
                meta_obj = json.loads(mf.metadata_json or "{}")
                if not isinstance(meta_obj, dict):
                    meta_obj = {}
            except Exception:
                meta_obj = {}
            history = meta_obj.get("reference_analyses")
            if not isinstance(history, list):
                history = []
            history = [h for h in history if isinstance(h, dict) and h.get("analysis_id") != analysis_id]
            history.insert(
                0,
                {
                    "analysis_id": analysis_id,
                    "project_id": project_id,
                    "analyzed_at": result.analyzed_at,
                    "hard_cut_count": result.hard_cut_count,
                    "total_beats": result.total_beats,
                    "average_shot_ms": result.average_shot_ms,
                    "cuts_per_minute": result.cuts_per_minute,
                },
            )
            meta_obj["reference_analyses"] = history[:20]
            mf.metadata_json = json.dumps(meta_obj, ensure_ascii=False)
            db.add(mf)
            db.commit()

    _emit(98, "《爆款节奏骨架 JSON》生成与算力账本入账完成", {"stage": "done", "cost_cny": total_cost_cny})
    return result
