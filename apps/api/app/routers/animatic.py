from __future__ import annotations

import json

from pathlib import Path

from fastapi import APIRouter, Depends, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.animatic_renderer import SAFE_ZONE_CATALOG, AnimaticRenderResult, PlatformSafeZoneSpec
from app.core.budget import BudgetReservationRegistry, assert_within_budget_cap
from app.core.errors import ConflictError, NotFoundError
from app.core.job_engine import JobEngine
from app.deps import (
    get_db,
    get_job_engine,
    get_provider_gateway,
    get_provider_registry,
    get_reservation_registry_dep,
)
from app.models.domain import Job, MediaFile, PlanVersion, Project, Shot
from app.providers.billing import BillableProviderGateway
from app.providers.registry import ProviderRegistry
from app.schemas.domain import CostLedgerRead

router = APIRouter(prefix="/api/v1/projects/{project_id}/animatic", tags=["animatic"])


class AnimaticRenderRequest(BaseModel):
    plan_version_id: str | None = None
    regenerate_keyframes: bool = False
    fps: int = Field(default=24, ge=12, le=30)


class AnimaticRenderQueuedResponse(BaseModel):
    render_id: str
    job_id: str
    project_id: str
    plan_version_id: str
    shot_count: int
    keyframes_to_generate: int
    estimated_cost_cny: float
    status: str
    sse_url: str


class AnimaticRenderRecordRead(BaseModel):
    render_id: str
    job_id: str
    project_id: str
    plan_version_id: str
    status: str
    progress_pct: int
    error_message: str | None = None
    created_at: str
    updated_at: str
    result: AnimaticRenderResult | None = None


class AnimaticOverviewResponse(BaseModel):
    project_id: str
    animatic_locked: bool
    safe_zones: dict[str, PlatformSafeZoneSpec]
    records: list[AnimaticRenderRecordRead]


class VideoGateProbeResponse(BaseModel):
    allowed: bool
    message: str
    video_path: str
    cost_cny: float
    ledger_entries: list[CostLedgerRead] = Field(default_factory=list)


def _get_project_or_404(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    return project


def _parse_job(job: Job) -> AnimaticRenderRecordRead:
    try:
        payload = json.loads(job.payload_json or "{}")
    except Exception:
        payload = {}
    res_obj: AnimaticRenderResult | None = None
    if job.result_json:
        try:
            res_obj = AnimaticRenderResult.model_validate_json(job.result_json)
        except Exception:
            res_obj = None
    return AnimaticRenderRecordRead(
        render_id=job.id,
        job_id=job.id,
        project_id=job.project_id or str(payload.get("project_id", "")),
        plan_version_id=str(payload.get("plan_version_id", "")),
        status=job.status,
        progress_pct=job.progress_pct,
        error_message=job.error_message,
        created_at=job.created_at,
        updated_at=job.updated_at,
        result=res_obj,
    )


@router.post(
    "/render",
    response_model=AnimaticRenderQueuedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="提交批量关键帧生成 + Animatic 动态预演片 MP4 异步渲染任务（SSE 实时进度）",
)
def submit_animatic_render(
    project_id: str,
    payload: AnimaticRenderRequest,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
    provider_registry: ProviderRegistry = Depends(get_provider_registry),
    reservations: BudgetReservationRegistry = Depends(get_reservation_registry_dep),
) -> AnimaticRenderQueuedResponse:
    project = _get_project_or_404(db, project_id)
    target_plan_id = payload.plan_version_id or project.active_plan_version_id
    if not target_plan_id:
        raise ConflictError("项目尚未生成激活策划版本，请先在 Step 03 生成脚本并完成音轨切镜。")

    pv = db.get(PlanVersion, target_plan_id)
    if not pv or pv.project_id != project.id:
        raise NotFoundError("策划版本快照", target_plan_id)

    shots = (
        db.execute(select(Shot).where(Shot.plan_version_id == pv.id).order_by(Shot.order_index.asc()))
        .scalars()
        .all()
    )
    if not shots:
        raise ConflictError("当前策划版本尚无原子分镜，请先执行「配音与毫秒对齐」或「编译原子分镜」。")

    kf_to_gen = len(shots) if payload.regenerate_keyframes else sum(1 for s in shots if not s.keyframe_media_id)
    image_adapter = provider_registry.get_image()
    est_cost = round(float(image_adapter.estimate_cost_cny(kf_to_gen)) if kf_to_gen > 0 else 0.0, 4)
    if est_cost > 0:
        assert_within_budget_cap(db, project, est_cost, reservation_registry=reservations)

    job = job_engine.enqueue(
        job_type="animatic_render",
        project_id=project.id,
        requires_local_gpu=False,
        payload={
            "project_id": project.id,
            "plan_version_id": pv.id,
            "regenerate_keyframes": payload.regenerate_keyframes,
            "fps": payload.fps,
        },
        max_retries=1,
    )
    return AnimaticRenderQueuedResponse(
        render_id=job.id,
        job_id=job.id,
        project_id=project.id,
        plan_version_id=pv.id,
        shot_count=len(shots),
        keyframes_to_generate=kf_to_gen,
        estimated_cost_cny=est_cost,
        status=job.status,
        sse_url=f"/api/v1/jobs/events?job_id={job.id}",
    )


@router.get(
    "",
    response_model=AnimaticOverviewResponse,
    summary="获取项目 Animatic 渲染历史记录与 4 平台 Safe Zone 安全区归一化规范",
)
def list_animatic_renders(
    project_id: str,
    limit: int = 12,
    db: Session = Depends(get_db),
) -> AnimaticOverviewResponse:
    project = _get_project_or_404(db, project_id)
    rows = (
        db.execute(
            select(Job)
            .where(Job.project_id == project.id, Job.job_type == "animatic_render")
            .order_by(Job.created_at.desc())
            .limit(max(1, min(50, limit)))
        )
        .scalars()
        .all()
    )
    return AnimaticOverviewResponse(
        project_id=project.id,
        animatic_locked=bool(project.animatic_locked),
        safe_zones=SAFE_ZONE_CATALOG,
        records=[_parse_job(r) for r in rows],
    )


@router.get(
    "/{render_id}",
    response_model=AnimaticRenderRecordRead,
    summary="获取单条 Animatic 渲染详情与结果",
)
def get_animatic_render(
    project_id: str,
    render_id: str,
    db: Session = Depends(get_db),
) -> AnimaticRenderRecordRead:
    _get_project_or_404(db, project_id)
    job = db.get(Job, render_id)
    if not job or job.project_id != project_id or job.job_type != "animatic_render":
        raise NotFoundError("Animatic 预演记录", render_id)
    return _parse_job(job)


@router.get(
    "/{render_id}/subtitles.srt",
    summary="导出与 Animatic 毫秒级同步的 SRT 字幕文件",
)
def download_animatic_srt(
    project_id: str,
    render_id: str,
    db: Session = Depends(get_db),
) -> Response:
    _get_project_or_404(db, project_id)
    job = db.get(Job, render_id)
    if not job or job.project_id != project_id or job.job_type != "animatic_render" or not job.result_json:
        raise NotFoundError("Animatic 字幕文件", render_id)
    res = AnimaticRenderResult.model_validate_json(job.result_json)
    return Response(
        content=res.srt_text.encode("utf-8"),
        media_type="application/x-subrip; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="animatic_{render_id[:8]}.srt"'},
    )


@router.get(
    "/{render_id}/download",
    summary="下载完整 Animatic 动态预演片 MP4（含立体声人声与 BGM，便于本机播放器有声审片）",
)
def download_animatic_mp4(
    project_id: str,
    render_id: str,
    db: Session = Depends(get_db),
) -> FileResponse:
    _get_project_or_404(db, project_id)
    job = db.get(Job, render_id)
    if not job or job.project_id != project_id or job.job_type != "animatic_render" or not job.result_json:
        raise NotFoundError("Animatic 预演视频", render_id)
    res = AnimaticRenderResult.model_validate_json(job.result_json)
    mf = db.get(MediaFile, res.video_media_id)
    if not mf or not Path(mf.abs_path).is_file():
        raise NotFoundError("Animatic MP4 物理文件", res.video_media_id)
    return FileResponse(
        path=mf.abs_path,
        media_type="video/mp4",
        filename=f"AIVS_Animatic_{render_id[:8]}.mp4",
    )


@router.post(
    "/video-gate-probe",
    response_model=VideoGateProbeResponse,
    summary="验证 Animatic-First 硬门禁：未锁预演前硬阻断付费视频生成（返回 409）",
)
async def probe_video_generation_gate(
    project_id: str,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> VideoGateProbeResponse:
    project = _get_project_or_404(db, project_id)
    artifact, ledgers = await gateway.invoke_video_generate(
        db,
        project_id=project.id,
        stage="SHOT_PRODUCTION",
        prompt=f"{project.title} Animatic 锁稿放行试产探针镜头",
        duration_s=2.0,
        tier="draft_720p",
    )
    cost = round(sum(float(r.amount_cny) for r in ledgers), 4)
    return VideoGateProbeResponse(
        allowed=True,
        message="Animatic 预演已由负责人签字锁定，付费视频生成门禁已正式放行！",
        video_path=str(artifact.local_path),
        cost_cny=cost,
        ledger_entries=[CostLedgerRead.from_orm_obj(r) for r in ledgers],
    )
