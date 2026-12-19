from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from app.core.config import Settings


def find_media_binary(name: Literal["ffmpeg", "ffprobe"], configured: str | None = None) -> str | None:
    """
    智能定位 ffmpeg / ffprobe：
    1. 优先环境变量/配置显式路径；
    2. 系统 PATH (`shutil.which`)；
    3. Windows 常见安装路径与 WinGet 链接/包目录（无需重启终端即可即时生效）。
    """
    if configured:
        p = Path(configured)
        if p.is_file():
            return str(p)

    found = shutil.which(name)
    if found:
        return found

    exe = f"{name}.exe" if os.name == "nt" else name
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    user_profile = os.environ.get("USERPROFILE", "")

    candidates: list[Path] = [
        Path(local_app_data) / "Microsoft" / "WinGet" / "Links" / exe,
        Path("C:/ffmpeg/bin") / exe,
        Path(user_profile) / "scoop" / "shims" / exe,
        Path("C:/ProgramData/chocolatey/bin") / exe,
    ]
    for cand in candidates:
        if cand.is_file():
            return str(cand)

    # 兜底扫描 WinGet Packages 下的 Gyan.FFmpeg 解压目录
    if local_app_data:
        pkg_root = Path(local_app_data) / "Microsoft" / "WinGet" / "Packages"
        if pkg_root.is_dir():
            for match in pkg_root.glob(f"*FFmpeg*/**/bin/{exe}"):
                if match.is_file():
                    return str(match)

    return None


def _parse_fps(raw: str | None) -> float | None:
    if not raw or raw in ("0/0", "N/A"):
        return None
    if "/" in raw:
        num_s, den_s = raw.split("/", 1)
        try:
            num, den = float(num_s), float(den_s)
            if den > 0 and num > 0:
                return round(num / den, 3)
        except ValueError:
            return None
        return None
    try:
        val = float(raw)
        return round(val, 3) if val > 0 else None
    except ValueError:
        return None


def _parse_duration_ms(raw: Any) -> int | None:
    if raw is None or raw == "N/A":
        return None
    try:
        secs = float(raw)
        if secs > 0:
            return int(round(secs * 1000))
    except (TypeError, ValueError):
        return None
    return None


@dataclass
class MediaProbeResult:
    duration_ms: int | None = None
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


def probe_media_file(file_path: Path, media_kind: str, settings: Settings) -> MediaProbeResult:
    """调用真实 ffprobe 解析视频/音频/图片元数据；文档类型或无 ffprobe 时优雅降级。"""
    if media_kind == "document":
        return MediaProbeResult(metadata={"media_kind": media_kind, "probe_status": "skipped_document"})

    ffprobe = find_media_binary("ffprobe", settings.ffprobe_bin)
    if not ffprobe:
        return MediaProbeResult(metadata={"media_kind": media_kind, "probe_status": "ffprobe_unavailable"})

    try:
        proc = subprocess.run(
            [
                ffprobe,
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                "-show_streams",
                str(file_path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return MediaProbeResult(
                metadata={
                    "media_kind": media_kind,
                    "probe_status": "probe_failed",
                    "probe_error": (proc.stderr or "empty ffprobe output")[:300],
                }
            )
        raw = json.loads(proc.stdout)
    except Exception as exc:
        return MediaProbeResult(
            metadata={"media_kind": media_kind, "probe_status": "probe_exception", "probe_error": str(exc)[:300]}
        )

    fmt = raw.get("format") or {}
    streams = raw.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration_ms = None
    if media_kind in ("video", "audio"):
        duration_ms = (
            _parse_duration_ms(fmt.get("duration"))
            or (_parse_duration_ms(v_stream.get("duration")) if v_stream else None)
            or (_parse_duration_ms(a_stream.get("duration")) if a_stream else None)
        )

    width = int(v_stream["width"]) if v_stream and v_stream.get("width") else None
    height = int(v_stream["height"]) if v_stream and v_stream.get("height") else None
    fps = None
    if media_kind == "video" and v_stream:
        fps = _parse_fps(v_stream.get("avg_frame_rate")) or _parse_fps(v_stream.get("r_frame_rate"))

    meta: dict[str, Any] = {
        "media_kind": media_kind,
        "probe_status": "ok",
        "format_name": fmt.get("format_name"),
        "bit_rate": int(fmt["bit_rate"]) if str(fmt.get("bit_rate", "")).isdigit() else None,
        "has_video": v_stream is not None,
        "has_audio": a_stream is not None,
    }
    if v_stream:
        meta["video_codec"] = v_stream.get("codec_name")
        meta["pix_fmt"] = v_stream.get("pix_fmt")
    if a_stream:
        meta["audio_codec"] = a_stream.get("codec_name")
        meta["audio_channels"] = a_stream.get("channels")
        meta["audio_sample_rate"] = (
            int(a_stream["sample_rate"]) if str(a_stream.get("sample_rate", "")).isdigit() else None
        )

    return MediaProbeResult(
        duration_ms=duration_ms,
        width=width,
        height=height,
        fps=fps,
        metadata=meta,
    )


def generate_media_thumbnail(
    file_path: Path,
    out_path: Path,
    media_kind: str,
    duration_ms: int | None,
    settings: Settings,
) -> bool:
    """为视频/图片自动生成 640px 宽 JPEG 封面缩略图，供工作台列表与分镜板秒速预览。"""
    if media_kind not in ("video", "image"):
        return False

    ffmpeg = find_media_binary("ffmpeg", settings.ffmpeg_bin)
    if not ffmpeg:
        return False

    out_path.parent.mkdir(parents=True, exist_ok=True)
    seek_attempts = [0.0]
    if media_kind == "video" and duration_ms and duration_ms > 500:
        seek_sec = min(round((duration_ms / 1000.0) * 0.15, 2), 2.0)
        seek_attempts = [seek_sec, 0.0]

    for seek_s in seek_attempts:
        cmd = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error"]
        if media_kind == "video" and seek_s > 0:
            cmd += ["-ss", str(seek_s)]
        cmd += [
            "-i",
            str(file_path),
            "-frames:v",
            "1",
            "-vf",
            "scale='min(640,iw)':-2",
            "-q:v",
            "4",
            str(out_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=20, check=False)
            if proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 0:
                return True
        except Exception:
            continue

    return False
