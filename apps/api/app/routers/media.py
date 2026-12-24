from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import and_, not_, or_, select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.core.media_ingest import (
    delete_media_safely,
    ingest_streaming_upload,
    mount_local_directory,
    mount_local_file,
)
from app.core.range_streaming import build_range_stream_response
from app.deps import get_db
from app.models.domain import MediaFile
from app.schemas.domain import (
    LicenseStatus,
    MediaDeleteResponse,
    MediaDirectoryMountResponse,
    MediaFileRead,
    MediaIngestResponse,
    MediaKindLiteral,
    MediaLicenseUpdate,
    MediaMountDirectoryRequest,
    MediaMountRequest,
    StorageModeLiteral,
)

router = APIRouter(prefix="/api/v1/media", tags=["media-assets"])


def _get_media_or_404(db: Session, media_id: str) -> MediaFile:
    media = db.get(MediaFile, media_id)
    if not media:
        raise NotFoundError("媒体素材", media_id)
    return media


@router.post(
    "/mount",
    response_model=MediaIngestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="零拷贝挂载本地单个大文件（SHA-256 去重 + FFprobe 探测 + 自动封面）",
)
def mount_file(
    payload: MediaMountRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MediaIngestResponse:
    res = mount_local_file(
        db,
        request.app.state.settings,
        payload.path,
        license_status=payload.license_status,
        license_holder=payload.license_holder,
        license_expires_at=payload.license_expires_at,
        deduplicate=payload.deduplicate,
    )
    return MediaIngestResponse(media=MediaFileRead.from_orm_obj(res.media), deduplicated=res.deduplicated)


@router.post(
    "/mount-directory",
    response_model=MediaDirectoryMountResponse,
    status_code=status.HTTP_201_CREATED,
    summary="批量零拷贝挂载整个本地素材文件夹",
)
def mount_directory(
    payload: MediaMountDirectoryRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MediaDirectoryMountResponse:
    res = mount_local_directory(
        db,
        request.app.state.settings,
        payload.directory,
        recursive=payload.recursive,
        license_status=payload.license_status,
        license_holder=payload.license_holder,
        license_expires_at=payload.license_expires_at,
        source_tag=payload.source_tag,
        project_id=payload.project_id,
        deduplicate=payload.deduplicate,
    )
    return MediaDirectoryMountResponse(
        directory=res["directory"],
        mounted_count=res["mounted_count"],
        newly_mounted_count=res["newly_mounted_count"],
        deduplicated_count=res["deduplicated_count"],
        skipped_count=res["skipped_count"],
        failed_count=res["failed_count"],
        skipped_files=res["skipped_files"],
        failed_files=res["failed_files"],
        items=[MediaFileRead.from_orm_obj(m) for m in res["items"]],
    )


@router.post(
    "/upload",
    response_model=MediaIngestResponse,
    status_code=status.HTTP_201_CREATED,
    summary="流式 Multipart 上传至 CAS 内容寻址存储（支持大文件零内存膨胀与自动去重）",
)
async def upload_media(
    request: Request,
    file: UploadFile = File(...),
    license_status: LicenseStatus = Form(default="unverified"),
    license_holder: str | None = Form(default=None),
    license_expires_at: str | None = Form(default=None),
    deduplicate: bool = Form(default=True),
    db: Session = Depends(get_db),
) -> MediaIngestResponse:
    res = await ingest_streaming_upload(
        db,
        request.app.state.settings,
        file,
        license_status=license_status,
        license_holder=license_holder,
        license_expires_at=license_expires_at,
        deduplicate=deduplicate,
    )
    return MediaIngestResponse(media=MediaFileRead.from_orm_obj(res.media), deduplicated=res.deduplicated)


@router.get("", response_model=list[MediaFileRead], summary="列出与筛选媒体素材库")
def list_media(
    license_status: LicenseStatus | None = None,
    storage_mode: StorageModeLiteral | None = None,
    media_kind: MediaKindLiteral | None = None,
    project_id: str | None = Query(default=None, max_length=80),
    tag: str | None = Query(default=None, max_length=80),
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[MediaFileRead]:
    stmt = select(MediaFile).order_by(MediaFile.created_at.desc())
    if license_status:
        stmt = stmt.where(MediaFile.license_status == license_status)
    if storage_mode:
        stmt = stmt.where(MediaFile.storage_mode == storage_mode)
    if q and q.strip():
        stmt = stmt.where(MediaFile.original_name.ilike(f"%{q.strip()}%"))
    if tag and tag.strip():
        stmt = stmt.where(MediaFile.metadata_json.ilike(f"%{tag.strip()}%"))
    if project_id and project_id.strip():
        pid = project_id.strip()
        from app.models.domain import BibleAsset, PlanVersion, Shot, ShotTake

        ref_ids: set[str] = set()
        for b in db.execute(select(BibleAsset).where(BibleAsset.project_id == pid)).scalars().all():
            try:
                for mid in json.loads(b.anchor_media_ids_json or "[]"):
                    ref_ids.add(str(mid))
            except Exception:
                pass
        pvs = db.execute(select(PlanVersion).where(PlanVersion.project_id == pid)).scalars().all()
        pv_ids = [pv.id for pv in pvs]
        for pv in pvs:
            if pv.audio_master_media_id:
                ref_ids.add(pv.audio_master_media_id)
        if pv_ids:
            shots = db.execute(select(Shot).where(Shot.plan_version_id.in_(pv_ids))).scalars().all()
            shot_ids = [s.id for s in shots]
            for s in shots:
                if s.keyframe_media_id:
                    ref_ids.add(s.keyframe_media_id)
                if s.endframe_media_id:
                    ref_ids.add(s.endframe_media_id)
            if shot_ids:
                for tk in db.execute(select(ShotTake).where(ShotTake.shot_id.in_(shot_ids))).scalars().all():
                    if tk.media_id:
                        ref_ids.add(tk.media_id)

        pid_conds = [
            MediaFile.abs_path.ilike(f"%{pid}%"),
            MediaFile.metadata_json.ilike(f"%{pid}%"),
        ]
        if ref_ids:
            pid_conds.append(MediaFile.id.in_(ref_ids))
        stmt = stmt.where(or_(*pid_conds))

    if media_kind == "video":
        stmt = stmt.where(MediaFile.mime_type.like("video/%"))
    elif media_kind == "image":
        stmt = stmt.where(MediaFile.mime_type.like("image/%"))
    elif media_kind == "audio":
        stmt = stmt.where(MediaFile.mime_type.like("audio/%"))
    elif media_kind == "document":
        stmt = stmt.where(
            and_(
                not_(MediaFile.mime_type.like("video/%")),
                not_(MediaFile.mime_type.like("image/%")),
                not_(MediaFile.mime_type.like("audio/%")),
            )
        )

    rows = db.execute(stmt.limit(limit).offset(offset)).scalars().all()
    return [MediaFileRead.from_orm_obj(r) for r in rows]


@router.get("/{media_id}", response_model=MediaFileRead, summary="获取单个媒体元数据与流式地址")
def get_media(media_id: str, db: Session = Depends(get_db)) -> MediaFileRead:
    return MediaFileRead.from_orm_obj(_get_media_or_404(db, media_id))


@router.patch("/{media_id}/license", response_model=MediaFileRead, summary="更新素材版权授权状态（联动合规水印门禁）")
def update_media_license(
    media_id: str,
    payload: MediaLicenseUpdate,
    db: Session = Depends(get_db),
) -> MediaFileRead:
    media = _get_media_or_404(db, media_id)
    media.license_status = payload.license_status
    media.license_holder = payload.license_holder
    media.license_expires_at = payload.license_expires_at
    db.add(media)
    db.commit()
    db.refresh(media)
    return MediaFileRead.from_orm_obj(media)


@router.api_route(
    "/{media_id}/stream",
    methods=["GET", "HEAD"],
    summary="RFC 9110 HTTP Range (206 Partial Content) 视频/音频流式拖动播放",
)
def stream_media(
    media_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    media = _get_media_or_404(db, media_id)
    target = Path(media.abs_path)
    if not target.is_file():
        raise NotFoundError("媒体物理文件（源路径可能已被外部移动或删除）", media.abs_path)

    return build_range_stream_response(
        request,
        target,
        mime_type=media.mime_type,
        etag=media.sha256,
        chunk_size=request.app.state.settings.stream_chunk_bytes,
    )


@router.get("/{media_id}/thumbnail", summary="获取自动生成的 640px JPEG 封面缩略图")
def get_media_thumbnail(
    media_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> FileResponse:
    media = _get_media_or_404(db, media_id)
    meta = json.loads(media.metadata_json or "{}")
    thumb_raw = meta.get("thumbnail_path")
    thumb_path = Path(thumb_raw) if thumb_raw else (request.app.state.settings.thumbs_dir / f"{media.id}.jpg")
    if not thumb_path.is_file():
        raise NotFoundError("媒体缩略图", media_id)
    return FileResponse(path=thumb_path, media_type="image/jpeg")


@router.get("/{media_id}/download", summary="以原始中文文件名安全下载媒体素材")
def download_media(media_id: str, db: Session = Depends(get_db)) -> FileResponse:
    media = _get_media_or_404(db, media_id)
    target = Path(media.abs_path)
    if not target.is_file():
        raise NotFoundError("媒体物理文件", media.abs_path)
    headers = {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(media.original_name)}"}
    return FileResponse(path=target, media_type=media.mime_type, headers=headers)


@router.delete("/{media_id}", response_model=MediaDeleteResponse, summary="安全删除素材记录（不删挂载原盘文件，CAS 引用计数回收）")
def delete_media(
    media_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> MediaDeleteResponse:
    media = _get_media_or_404(db, media_id)
    info = delete_media_safely(db, request.app.state.settings, media)
    return MediaDeleteResponse(**info)
