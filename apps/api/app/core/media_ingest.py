from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import DomainError, NotFoundError
from app.core.media_probe import generate_media_thumbnail, probe_media_file
from app.models.domain import MediaFile, utc_now_iso

EXTENSION_TO_MIME: dict[str, tuple[str, str]] = {
    # Video
    ".mp4": ("video/mp4", "video"),
    ".mov": ("video/quicktime", "video"),
    ".mkv": ("video/x-matroska", "video"),
    ".webm": ("video/webm", "video"),
    ".m4v": ("video/x-m4v", "video"),
    ".avi": ("video/x-msvideo", "video"),
    ".ts": ("video/mp2t", "video"),
    ".mts": ("video/mp2t", "video"),
    # Image
    ".png": ("image/png", "image"),
    ".jpg": ("image/jpeg", "image"),
    ".jpeg": ("image/jpeg", "image"),
    ".webp": ("image/webp", "image"),
    ".bmp": ("image/bmp", "image"),
    ".tif": ("image/tiff", "image"),
    ".tiff": ("image/tiff", "image"),
    # Audio
    ".mp3": ("audio/mpeg", "audio"),
    ".wav": ("audio/wav", "audio"),
    ".flac": ("audio/flac", "audio"),
    ".aac": ("audio/aac", "audio"),
    ".m4a": ("audio/mp4", "audio"),
    ".ogg": ("audio/ogg", "audio"),
    # Document / Script / Subtitle
    ".pdf": ("application/pdf", "document"),
    ".txt": ("text/plain; charset=utf-8", "document"),
    ".md": ("text/markdown; charset=utf-8", "document"),
    ".srt": ("application/x-subrip; charset=utf-8", "document"),
    ".vtt": ("text/vtt; charset=utf-8", "document"),
    ".json": ("application/json; charset=utf-8", "document"),
}


def resolve_extension_info(filename: str) -> tuple[str, str, str]:
    """校验文件扩展名白名单，拦截可执行程序等危险后缀。"""
    ext = Path(filename).suffix.lower()
    if ext not in EXTENSION_TO_MIME:
        raise DomainError(
            code="UNSUPPORTED_MEDIA_TYPE",
            message=f"不支持的素材文件格式：{ext or '(无后缀)'}",
            status_code=415,
            detail={"extension": ext, "allowed_extensions": sorted(EXTENSION_TO_MIME.keys())},
        )
    mime_type, media_kind = EXTENSION_TO_MIME[ext]
    return ext, mime_type, media_kind


def compute_file_sha256(file_path: Path) -> str:
    """使用 Python 3.11+ OpenSSL C 级 file_digest 流式哈希，百兆 4K 素材毫秒级完成且恒定低内存。"""
    with file_path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def _find_reusable_media(db: Session, sha256: str) -> MediaFile | None:
    rows = db.execute(
        select(MediaFile).where(MediaFile.sha256 == sha256).order_by(MediaFile.created_at.asc())
    ).scalars().all()
    for row in rows:
        if Path(row.abs_path).is_file():
            return row
    return None


@dataclass
class IngestResult:
    media: MediaFile
    deduplicated: bool


_COPY_SUFFIX_RE = re.compile(r"(?:\(\d+\)|（\d+）|[\s_-]copy|副本)$", re.IGNORECASE)


def _natural_dedup_sort_key(path: Path) -> tuple[int, int, str]:
    """
    AIVS 2.1 去重排序键：
    优先把干净原文件名排在带 `(1)` / `（1）` / `copy` / `副本` 的重复副本之前，
    杜绝 ASCII 中 `(` < `.` 导致去重误保留 `IMG_2232(1).JPG` 的问题。
    """
    stem = path.stem.strip()
    has_copy_suffix = 1 if _COPY_SUFFIX_RE.search(stem) else 0
    return (has_copy_suffix, len(path.name), path.name.lower())


def inspect_media_quality(
    file_path: Path,
    media_kind: str,
    width: int | None,
    height: int | None,
) -> dict[str, Any]:
    """
    AIVS 2.1 轻量本地入库体检（零外网耗时 < 25ms/张）：
    - 方向标签：landscape / portrait / square；
    - 分辨率检查：图片长边 < 900px 标记 low_res；
    - 边缘拉普拉斯清晰度评分：自动揪出明显手抖虚焦废片（如 IMG_1326.JPG）。
    """
    flags: list[str] = []
    orientation = "unknown"
    aspect_ratio = None
    if width and height and width > 0 and height > 0:
        aspect_ratio = round(width / float(height), 3)
        if 0.85 <= aspect_ratio <= 1.20:
            orientation = "square"
        elif aspect_ratio > 1.20:
            orientation = "landscape"
        else:
            orientation = "portrait"
        if media_kind == "image" and max(width, height) < 900:
            flags.append("low_res")

    sharpness_score: float | None = None
    if media_kind == "image" and file_path.is_file():
        try:
            from PIL import Image, ImageFilter, ImageStat

            with Image.open(file_path) as im:
                gray = im.convert("L")
                gray.thumbnail((640, 640), Image.Resampling.BILINEAR)
                edges = gray.filter(ImageFilter.FIND_EDGES)
                stat = ImageStat.Stat(edges)
                sharpness_score = round(float(stat.stddev[0]), 2)
                if sharpness_score < 13.5:
                    flags.append("blurry_suspected")
        except Exception:
            sharpness_score = None

    return {
        "orientation": orientation,
        "aspect_ratio": aspect_ratio,
        "sharpness_score": sharpness_score,
        "quality_flags": flags,
        "recommended_for_master": len(flags) == 0,
    }


def mount_local_file(
    db: Session,
    settings: Settings,
    raw_path: str,
    *,
    license_status: str = "unverified",
    license_holder: str | None = None,
    license_expires_at: str | None = None,
    source_tag: str | None = None,
    project_id: str | None = None,
    deduplicate: bool = True,
) -> IngestResult:
    """
    零拷贝本地大文件挂载：
    - 不复制原文件，直接对源路径流式计算 SHA-256 + FFprobe 探测 + 自动封面缩略图；
    - 相同 SHA-256 默认自动去重复用。
    """
    target = Path(raw_path).expanduser().resolve()
    if not target.exists():
        raise NotFoundError("本地媒体文件", str(target))
    if not target.is_file():
        raise DomainError(
            code="NOT_A_REGULAR_FILE",
            message=f"路径不是有效文件（如需批量挂载目录请调用 mount-directory）：{target}",
            status_code=400,
        )

    _ext, mime_type, media_kind = resolve_extension_info(target.name)
    size_bytes = target.stat().st_size
    if size_bytes <= 0:
        raise DomainError(code="EMPTY_FILE", message=f"媒体文件为空（0 字节）：{target.name}", status_code=400)

    sha256 = compute_file_sha256(target)
    if deduplicate:
        existing = _find_reusable_media(db, sha256)
        if existing is not None:
            return IngestResult(media=existing, deduplicated=True)

    probe = probe_media_file(target, media_kind, settings)
    media_id = str(uuid4())
    thumb_path = settings.thumbs_dir / f"{media_id}.jpg"
    has_thumb = generate_media_thumbnail(target, thumb_path, media_kind, probe.duration_ms, settings)
    probe.metadata["thumbnail_path"] = str(thumb_path) if has_thumb else None
    probe.metadata["has_thumbnail"] = has_thumb
    probe.metadata["quality_audit"] = inspect_media_quality(target, media_kind, probe.width, probe.height)
    if source_tag and source_tag.strip():
        probe.metadata["source_tag"] = source_tag.strip()
    if project_id and project_id.strip():
        probe.metadata["project_id"] = project_id.strip()

    record = MediaFile(
        id=media_id,
        sha256=sha256,
        original_name=target.name,
        storage_mode="local_mount",
        abs_path=str(target),
        mime_type=mime_type,
        size_bytes=size_bytes,
        duration_ms=probe.duration_ms,
        width=probe.width,
        height=probe.height,
        fps=probe.fps,
        license_status=license_status,
        license_holder=license_holder,
        license_expires_at=license_expires_at,
        metadata_json=json.dumps(probe.metadata, ensure_ascii=False),
        created_at=utc_now_iso(),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return IngestResult(media=record, deduplicated=False)


def mount_local_directory(
    db: Session,
    settings: Settings,
    raw_dir: str,
    *,
    recursive: bool = False,
    license_status: str = "unverified",
    license_holder: str | None = None,
    license_expires_at: str | None = None,
    source_tag: str | None = None,
    project_id: str | None = None,
    deduplicate: bool = True,
) -> dict[str, Any]:
    """批量零拷贝挂载整个客户素材文件夹（自然排序优先保留无副本后缀原名 + 自动入库体检 + 区分新增与重复）。"""
    root_dir = Path(raw_dir).expanduser().resolve()
    if not root_dir.exists() or not root_dir.is_dir():
        raise NotFoundError("本地素材目录", str(root_dir))

    iterator = root_dir.rglob("*") if recursive else root_dir.iterdir()
    effective_tag = (source_tag or root_dir.name).strip()
    mounted: list[MediaFile] = []
    dedup_count = 0
    skipped: list[str] = []
    failed: list[dict[str, str]] = []

    for entry in sorted(iterator, key=_natural_dedup_sort_key):
        if not entry.is_file():
            continue
        if entry.suffix.lower() not in EXTENSION_TO_MIME:
            skipped.append(entry.name)
            continue
        try:
            res = mount_local_file(
                db,
                settings,
                str(entry),
                license_status=license_status,
                license_holder=license_holder,
                license_expires_at=license_expires_at,
                source_tag=effective_tag,
                project_id=project_id,
                deduplicate=deduplicate,
            )
            mounted.append(res.media)
            if res.deduplicated:
                dedup_count += 1
        except Exception as exc:
            failed.append({"file": str(entry), "error": str(exc)})

    newly_mounted = max(0, len(mounted) - dedup_count)
    return {
        "directory": str(root_dir),
        "mounted_count": len(mounted),
        "newly_mounted_count": newly_mounted,
        "deduplicated_count": dedup_count,
        "skipped_count": len(skipped),
        "failed_count": len(failed),
        "skipped_files": skipped[:50],
        "failed_files": failed[:50],
        "items": mounted,
    }


async def ingest_streaming_upload(
    db: Session,
    settings: Settings,
    upload: UploadFile,
    *,
    license_status: str = "unverified",
    license_holder: str | None = None,
    license_expires_at: str | None = None,
    deduplicate: bool = True,
) -> IngestResult:
    """
    流式 Multipart 上传至内容寻址存储（CAS）：
    - 1 MiB 边写盘边算 SHA-256，恒定内存占用，彻底废除 V1 Base64 与 15MB 天花板；
    - 相同哈希自动共享同一份 CAS 物理文件（0 字节冗余拷贝）。
    """
    settings.ensure_storage_layout()
    safe_name = Path(upload.filename or "unnamed").name
    ext, mime_type, media_kind = resolve_extension_info(safe_name)

    tmp_path = settings.cas_dir / f".upload_{uuid4().hex}{ext}.tmp"
    hasher = hashlib.sha256()
    total_size = 0

    try:
        with tmp_path.open("wb") as out:
            while True:
                chunk = await upload.read(settings.upload_chunk_bytes)
                if not chunk:
                    break
                total_size += len(chunk)
                if total_size > settings.max_upload_size_bytes:
                    raise DomainError(
                        code="FILE_TOO_LARGE",
                        message=f"上传文件超过单文件流式上限（{settings.max_upload_size_bytes} bytes）",
                        status_code=413,
                    )
                hasher.update(chunk)
                out.write(chunk)

        if total_size == 0:
            raise DomainError(code="EMPTY_FILE", message="上传文件不能为空（0 字节）", status_code=400)

        sha256 = hasher.hexdigest()
        cas_bucket = settings.cas_dir / sha256[:2]
        cas_bucket.mkdir(parents=True, exist_ok=True)
        cas_target = cas_bucket / f"{sha256}{ext}"

        if cas_target.is_file():
            # 物理内容已存在于 CAS，直接丢弃临时副本实现 0 冗余存储
            tmp_path.unlink(missing_ok=True)
        else:
            os.replace(tmp_path, cas_target)

        if deduplicate:
            existing = _find_reusable_media(db, sha256)
            if existing is not None:
                return IngestResult(media=existing, deduplicated=True)

        probe = probe_media_file(cas_target, media_kind, settings)
        media_id = str(uuid4())
        thumb_path = settings.thumbs_dir / f"{media_id}.jpg"
        has_thumb = generate_media_thumbnail(cas_target, thumb_path, media_kind, probe.duration_ms, settings)
        probe.metadata["thumbnail_path"] = str(thumb_path) if has_thumb else None
        probe.metadata["has_thumbnail"] = has_thumb

        record = MediaFile(
            id=media_id,
            sha256=sha256,
            original_name=safe_name,
            storage_mode="cas_copy",
            abs_path=str(cas_target),
            mime_type=mime_type,
            size_bytes=total_size,
            duration_ms=probe.duration_ms,
            width=probe.width,
            height=probe.height,
            fps=probe.fps,
            license_status=license_status,
            license_holder=license_holder,
            license_expires_at=license_expires_at,
            metadata_json=json.dumps(probe.metadata, ensure_ascii=False),
            created_at=utc_now_iso(),
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return IngestResult(media=record, deduplicated=False)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()


def delete_media_safely(db: Session, settings: Settings, media: MediaFile) -> dict[str, Any]:
    """
    工业级安全删除：
    - local_mount：绝对不删用户外部磁盘原文件！
    - cas_copy：执行引用计数 GC，仅当没有任何其他记录共用同一 CAS 路径时才回收物理文件。
    """
    media_id = media.id
    storage_mode = media.storage_mode
    abs_path = Path(media.abs_path)

    # 先清理该记录专属缩略图
    thumb_path = settings.thumbs_dir / f"{media_id}.jpg"
    thumb_path.unlink(missing_ok=True)

    db.delete(media)
    db.commit()

    physical_deleted = False
    if storage_mode == "cas_copy":
        remaining_refs = db.execute(
            select(func.count(MediaFile.id)).where(MediaFile.abs_path == str(abs_path))
        ).scalar_one()
        if remaining_refs == 0 and abs_path.is_file():
            abs_path.unlink(missing_ok=True)
            physical_deleted = True

    return {
        "deleted_id": media_id,
        "storage_mode": storage_mode,
        "physical_file_deleted": physical_deleted,
    }
