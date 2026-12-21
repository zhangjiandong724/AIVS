from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError
from app.core.job_engine import JobEngine
from app.core.master_packager import (
    MasterAspectRatio,
    MasterCodec,
    MasterPackagingOverviewResponse,
    PackagingTemplateId,
    ReframeStrategy,
    build_master_packaging_overview,
    validate_master_render_request,
)
from app.core.vram_arbiter import VRAMLeaseManager
from app.deps import get_db, get_job_engine, get_vram_arbiter
from app.models.domain import MediaFile, Project

router = APIRouter(prefix="/api/v1/projects/{project_id}/masters", tags=["master-packaging"])


class SubmitMasterRenderRequest(BaseModel):
    aspects: list[MasterAspectRatio] = Field(default_factory=lambda: ["9:16", "16:9", "1:1"], min_length=1, max_length=3)
    template_id: PackagingTemplateId = "obsidian_gold_luxury"
    reframe_strategy: ReframeStrategy = "blur_pillarbox"
    codec: MasterCodec = "h264_nvenc"
    brand_tagline: str = Field(default="AIVS 2.0 商业影棚级出品", max_length=60)
    require_clean_master: bool = True
    fps: int = Field(default=30, ge=24, le=30)


def _get_project_or_404(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise NotFoundError("制片项目", project_id)
    return p


@router.get(
    "",
    response_model=MasterPackagingOverviewResponse,
    summary="获取多比例商用母版包装总览、4 套商业模板、版权门禁与渲染历史",
)
def get_masters_overview(
    project_id: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> MasterPackagingOverviewResponse:
    project = _get_project_or_404(db, project_id)
    return build_master_packaging_overview(
        db,
        project=project,
        settings=vram_arbiter.settings,
        vram_arbiter=vram_arbiter,
    )


@router.post(
    "/render",
    status_code=status.HTTP_202_ACCEPTED,
    summary="提交 RTX 4080 NVENC 9:16 / 16:9 / 1:1 多比例商业动效母版一键渲染任务",
)
def submit_masters_render(
    project_id: str,
    payload: SubmitMasterRenderRequest,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> dict[str, Any]:
    project, _ir, watermark_enforced = validate_master_render_request(
        db,
        settings=vram_arbiter.settings,
        project_id=project_id,
        require_clean_master=payload.require_clean_master,
    )
    job = job_engine.enqueue(
        job_type="master_package_render",
        project_id=project.id,
        requires_local_gpu=True,
        payload={
            "project_id": project.id,
            "aspects": list(payload.aspects),
            "template_id": payload.template_id,
            "reframe_strategy": payload.reframe_strategy,
            "codec": payload.codec,
            "brand_tagline": payload.brand_tagline,
            "require_clean_master": payload.require_clean_master,
            "fps": payload.fps,
        },
        max_retries=0,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "project_id": project.id,
        "aspects": list(payload.aspects),
        "template_id": payload.template_id,
        "watermark_enforced": watermark_enforced,
        "requires_local_gpu": True,
        "sse_url": f"/api/v1/jobs/events?job_id={job.id}",
    }


@router.get(
    "/{media_id}/download",
    summary="下载已渲染的多比例商用母版 MP4",
)
def download_rendered_master(
    project_id: str,
    media_id: str,
    db: Session = Depends(get_db),
) -> FileResponse:
    _get_project_or_404(db, project_id)
    mf = db.get(MediaFile, media_id)
    if not mf or not Path(mf.abs_path).is_file():
        raise NotFoundError("商用母版视频", media_id)
    return FileResponse(
        path=mf.abs_path,
        media_type="video/mp4",
        filename=mf.original_name or f"aivs_master_{media_id[:8]}.mp4",
    )


@router.post(
    "/{media_id}/open-local",
    summary="调用 Windows 本机默认视频播放器打开有声商用母版 MP4",
)
def open_master_in_local_player(
    project_id: str,
    media_id: str,
    dry_run: bool = False,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _get_project_or_404(db, project_id)
    mf = db.get(MediaFile, media_id)
    if not mf or not Path(mf.abs_path).is_file():
        raise NotFoundError("商用母版视频", media_id)
    if not mf.mime_type.startswith("video/"):
        raise ConflictError("仅支持打开 video/* 成片文件。")
    if dry_run:
        return {"ok": True, "dry_run": True, "media_id": mf.id}
    if sys.platform == "win32":
        os.startfile(str(Path(mf.abs_path).resolve()))  # type: ignore[attr-defined]
        return {"ok": True, "media_id": mf.id, "message": f"已调用本机视频播放器打开「{mf.original_name}」"}
    return {"ok": False, "media_id": mf.id, "message": "非 Windows 环境请点击下载 MP4 本地播放。"}
