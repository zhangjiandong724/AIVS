from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.budget import BudgetReservationRegistry
from app.core.errors import NotFoundError
from app.core.job_engine import JobEngine
from app.core.qc_gate import (
    QCOverviewResponse,
    QCReportRecord,
    QCReworkActionType,
    QCReworkTaskRecord,
    build_qc_overview,
    execute_qc_rework_patch,
    run_project_dual_layer_qc,
    update_timeline_subtitle_position,
)
from app.core.vram_arbiter import VRAMLeaseManager
from app.deps import (
    get_db,
    get_job_engine,
    get_provider_registry,
    get_reservation_registry_dep,
    get_vram_arbiter,
)
from app.models.domain import Project
from app.providers.registry import ProviderRegistry

router = APIRouter(prefix="/api/v1/projects/{project_id}/qc", tags=["dual-layer-qc-gate"])


class RunQCRequest(BaseModel):
    refresh_timeline_if_missing: bool = True


class ExecuteQCReworkRequest(BaseModel):
    report_id: str | None = None
    issue_id: str | None = None
    shot_id: str | None = None
    action: QCReworkActionType | None = None
    dispatch_live_job: bool = True


class UpdateSubtitlePositionRequest(BaseModel):
    shot_id: str | None = None
    clip_id: str | None = None
    safe_zone_y_norm: float = Field(..., ge=0.02, le=0.98)


def _get_project_or_404(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise NotFoundError("制片项目", project_id)
    return p


@router.get(
    "",
    response_model=QCOverviewResponse,
    summary="获取双层自动 QC 质检总览：最新体检报告、历史质检记录与单镜局部返工台账",
)
def get_qc_overview(
    project_id: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> QCOverviewResponse:
    project = _get_project_or_404(db, project_id)
    return build_qc_overview(db, project=project, settings=vram_arbiter.settings)


@router.post(
    "/run",
    response_model=QCReportRecord,
    status_code=status.HTTP_201_CREATED,
    summary="一键执行双层自动 QC 质检（FFmpeg 黑帧/冻帧/响度 + 平台安全区 + 锐度 + VLM 圣经锚图一致度）",
)
def trigger_dual_layer_qc(
    project_id: str,
    payload: RunQCRequest | None = None,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> QCReportRecord:
    _get_project_or_404(db, project_id)
    req = payload or RunQCRequest()
    return run_project_dual_layer_qc(
        db,
        settings=vram_arbiter.settings,
        project_id=project_id,
        refresh_timeline_if_missing=req.refresh_timeline_if_missing,
    )


@router.post(
    "/rework",
    response_model=QCReworkTaskRecord,
    status_code=status.HTTP_201_CREATED,
    summary="执行 Shot-Level 单镜一键局部返工补丁（安全区归位 / 单镜局部重抽 / 三轨响度重混）",
)
def trigger_qc_rework(
    project_id: str,
    payload: ExecuteQCReworkRequest,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
    provider_registry: ProviderRegistry = Depends(get_provider_registry),
    reservations: BudgetReservationRegistry = Depends(get_reservation_registry_dep),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> QCReworkTaskRecord:
    _get_project_or_404(db, project_id)
    return execute_qc_rework_patch(
        db,
        settings=vram_arbiter.settings,
        job_engine=job_engine,
        provider_registry=provider_registry,
        reservations=reservations,
        project_id=project_id,
        report_id=payload.report_id,
        issue_id=payload.issue_id,
        shot_id=payload.shot_id,
        action=payload.action,
        dispatch_live_job=payload.dispatch_live_job,
    )


@router.patch(
    "/subtitle-position",
    summary="微调单镜 V3 字幕纵向归一化坐标（用于安全区微调与越界回归核验）",
)
def patch_subtitle_position(
    project_id: str,
    payload: UpdateSubtitlePositionRequest,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> dict[str, Any]:
    _get_project_or_404(db, project_id)
    return update_timeline_subtitle_position(
        db,
        settings=vram_arbiter.settings,
        project_id=project_id,
        shot_id=payload.shot_id,
        clip_id=payload.clip_id,
        safe_zone_y_norm=payload.safe_zone_y_norm,
    )
