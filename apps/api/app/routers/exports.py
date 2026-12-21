from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.dual_exporter import (
    DualExportOverviewResponse,
    DualExportRecord,
    build_dual_export_overview,
    export_jianying_draft,
    export_otio_and_fcpxml_bundle,
    load_export_records,
)
from app.core.errors import NotFoundError
from app.core.vram_arbiter import VRAMLeaseManager
from app.deps import get_db, get_vram_arbiter
from app.models.domain import Project

router = APIRouter(prefix="/api/v1/projects/{project_id}/exports", tags=["dual-export-escape-hatch"])


class ExportJianyingRequest(BaseModel):
    draft_name: str | None = Field(default=None, max_length=60)
    copy_media_into_draft: bool = False
    install_to_local_jianying: bool = True
    require_clean_export: bool = False


class ExportOtioRequest(BaseModel):
    bundle_name: str | None = Field(default=None, max_length=60)
    copy_media_into_bundle: bool = False
    require_clean_export: bool = False


def _get_project_or_404(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise NotFoundError("制片项目", project_id)
    return p


@router.get(
    "",
    response_model=DualExportOverviewResponse,
    summary="获取双轨导出总览：本机剪映草稿目录探测、otiotool 状态、版权门禁与导出台账",
)
def get_dual_export_overview(
    project_id: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> DualExportOverviewResponse:
    project = _get_project_or_404(db, project_id)
    return build_dual_export_overview(db, project=project, settings=vram_arbiter.settings)


@router.post(
    "/jianying",
    response_model=DualExportRecord,
    status_code=status.HTTP_201_CREATED,
    summary="一键导出剪映专业版草稿（draft_content.json + draft_meta_info.json + .srt + .zip，可选直装本机剪映）",
)
def create_jianying_draft_export(
    project_id: str,
    payload: ExportJianyingRequest,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> DualExportRecord:
    _get_project_or_404(db, project_id)
    return export_jianying_draft(
        db,
        settings=vram_arbiter.settings,
        project_id=project_id,
        draft_name=payload.draft_name,
        copy_media_into_draft=payload.copy_media_into_draft,
        install_to_local_jianying=payload.install_to_local_jianying,
        require_clean_export=payload.require_clean_export,
    )


@router.post(
    "/otio",
    response_model=DualExportRecord,
    status_code=status.HTTP_201_CREATED,
    summary="一键导出 OpenTimelineIO (.otio) + Apple FCPXML v1.9 (.fcpxml) + .srt 并执行官方 otiotool 校验",
)
def create_otio_fcpxml_export(
    project_id: str,
    payload: ExportOtioRequest,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> DualExportRecord:
    _get_project_or_404(db, project_id)
    return export_otio_and_fcpxml_bundle(
        db,
        settings=vram_arbiter.settings,
        project_id=project_id,
        bundle_name=payload.bundle_name,
        copy_media_into_bundle=payload.copy_media_into_bundle,
        require_clean_export=payload.require_clean_export,
    )


@router.get(
    "/{export_id}/download",
    summary="下载剪映草稿或 OTIO/FCPXML 工程 ZIP 打包文件",
)
def download_export_zip(
    project_id: str,
    export_id: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> FileResponse:
    _get_project_or_404(db, project_id)
    records = load_export_records(vram_arbiter.settings, project_id)
    rec = next((r for r in records if r.export_id == export_id), None)
    if not rec or not Path(rec.zip_path).is_file():
        raise NotFoundError("工程导出包", export_id)
    return FileResponse(
        path=rec.zip_path,
        media_type="application/zip",
        filename=Path(rec.zip_path).name,
    )


@router.post(
    "/{export_id}/open-folder",
    summary="在 Windows 资源管理器中打开已导出的草稿/工程所在目录",
)
def open_export_folder_locally(
    project_id: str,
    export_id: str,
    dry_run: bool = False,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> dict[str, Any]:
    _get_project_or_404(db, project_id)
    records = load_export_records(vram_arbiter.settings, project_id)
    rec = next((r for r in records if r.export_id == export_id), None)
    if not rec:
        raise NotFoundError("工程导出记录", export_id)
    target = Path(rec.installed_jianying_dir or rec.output_dir)
    if not target.is_dir():
        raise NotFoundError("导出目录", str(target))
    if dry_run:
        return {"ok": True, "dry_run": True, "path": str(target)}
    if sys.platform == "win32":
        subprocess.Popen(["explorer", str(target)])
        return {"ok": True, "path": str(target), "message": f"已在资源管理器打开目录：{target.name}"}
    return {"ok": False, "path": str(target), "message": "非 Windows 环境请点击下载 ZIP 包。"}
