from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.budget import BudgetReservationRegistry, assert_within_budget_cap
from app.core.errors import ConflictError, DomainError, NotFoundError
from app.core.job_engine import JobEngine
from app.core.reference_analyzer import ReferenceAnalysisResult
from app.deps import (
    get_db,
    get_job_engine,
    get_provider_registry,
    get_reservation_registry_dep,
)
from app.models.domain import Job, MediaFile, Project, utc_now_iso
from app.providers.registry import ProviderRegistry
from app.schemas.domain import ProjectRead

router = APIRouter(prefix="/api/v1/projects/{project_id}/reference-analysis", tags=["reference-analysis"])

_BRIEF_MARKER_RE = re.compile(
    r"\n*--- AIVS 参考片节奏骨架（自动注入） ---[\s\S]*?--- 参考片节奏骨架结束 ---",
    re.MULTILINE,
)


class ReferenceAnalysisCreateRequest(BaseModel):
    media_id: str = Field(..., min_length=1, max_length=120)
    scene_threshold: float = Field(default=0.20, ge=0.05, le=0.95)
    custom_focus: str = Field(default="", max_length=600)
    model_tier: Literal["fast", "balanced", "pro"] = "balanced"


class ReferenceAnalysisQueuedResponse(BaseModel):
    analysis_id: str
    job_id: str
    project_id: str
    media_id: str
    media_name: str
    status: str
    estimated_cost_cny: float
    provider: str
    model_name: str
    is_mock: bool
    sse_url: str


class ReferenceAnalysisRecordRead(BaseModel):
    analysis_id: str
    job_id: str
    project_id: str
    media_id: str
    status: str
    progress_pct: int
    error_message: str | None = None
    created_at: str
    updated_at: str
    result: ReferenceAnalysisResult | None = None


def _get_project_or_404(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    return project


def _parse_job_to_record(job: Job) -> ReferenceAnalysisRecordRead:
    payload = {}
    try:
        payload = json.loads(job.payload_json or "{}")
    except Exception:
        payload = {}

    parsed_result: ReferenceAnalysisResult | None = None
    if job.result_json:
        try:
            parsed_result = ReferenceAnalysisResult.model_validate_json(job.result_json)
        except Exception:
            parsed_result = None

    return ReferenceAnalysisRecordRead(
        analysis_id=job.id,
        job_id=job.id,
        project_id=job.project_id or str(payload.get("project_id", "")),
        media_id=str(payload.get("media_id", "")),
        status=job.status,
        progress_pct=job.progress_pct,
        error_message=job.error_message,
        created_at=job.created_at,
        updated_at=job.updated_at,
        result=parsed_result,
    )


@router.post(
    "",
    response_model=ReferenceAnalysisQueuedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="提交入口 01 多模态参考片异步拆解任务（FFmpeg 物理硬切 + 音频响度 + Vision 语义融合）",
)
async def submit_reference_analysis(
    project_id: str,
    payload: ReferenceAnalysisCreateRequest,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
    provider_registry: ProviderRegistry = Depends(get_provider_registry),
    reservations: BudgetReservationRegistry = Depends(get_reservation_registry_dep),
) -> ReferenceAnalysisQueuedResponse:
    project = _get_project_or_404(db, project_id)
    media = db.get(MediaFile, payload.media_id)
    if not media:
        raise NotFoundError("参考媒体文件", payload.media_id)

    if not media.mime_type.startswith("video/"):
        raise DomainError(
            code="INVALID_REFERENCE_MEDIA",
            message=f"参考片拆解仅接受视频素材，当前文件「{media.original_name}」类型为 {media.mime_type}。",
            status_code=422,
            detail={"media_id": media.id, "mime_type": media.mime_type},
        )

    if not Path(media.abs_path).is_file():
        raise ConflictError(
            f"参考视频物理文件已丢失或路径不可达：{media.original_name}",
            detail={"media_id": media.id, "abs_path": media.abs_path},
        )

    vision_adapter = provider_registry.get_vision()
    duration_hint = media.duration_ms or 15_000
    est_cost = round(float(vision_adapter.estimate_cost_cny(duration_hint)), 4)

    # 前置预算快速校验（零发包拦阻，后台 @billable_call 还会再做并发互斥锁二次校验）
    assert_within_budget_cap(db, project, est_cost, reservation_registry=reservations)

    job = job_engine.enqueue(
        job_type="reference_video_analyze",
        project_id=project.id,
        requires_local_gpu=False,
        payload={
            "project_id": project.id,
            "media_id": media.id,
            "scene_threshold": payload.scene_threshold,
            "custom_focus": payload.custom_focus,
            "model_tier": payload.model_tier,
        },
        max_retries=1,
    )

    return ReferenceAnalysisQueuedResponse(
        analysis_id=job.id,
        job_id=job.id,
        project_id=project.id,
        media_id=media.id,
        media_name=media.original_name,
        status=job.status,
        estimated_cost_cny=est_cost,
        provider=vision_adapter.provider_name,
        model_name=vision_adapter.model_name,
        is_mock=vision_adapter.is_mock,
        sse_url=f"/api/v1/jobs/events?job_id={job.id}",
    )


@router.get(
    "",
    response_model=list[ReferenceAnalysisRecordRead],
    summary="列出项目历史多模态参考片拆解记录与《爆款节奏骨架 JSON》",
)
def list_reference_analyses(
    project_id: str,
    limit: int = 20,
    db: Session = Depends(get_db),
) -> list[ReferenceAnalysisRecordRead]:
    _get_project_or_404(db, project_id)
    safe_limit = max(1, min(100, limit))
    rows = (
        db.execute(
            select(Job)
            .where(Job.project_id == project_id, Job.job_type == "reference_video_analyze")
            .order_by(Job.created_at.desc())
            .limit(safe_limit)
        )
        .scalars()
        .all()
    )
    return [_parse_job_to_record(r) for r in rows]


@router.get(
    "/{analysis_id}",
    response_model=ReferenceAnalysisRecordRead,
    summary="获取单条参考片拆解记录详情",
)
def get_reference_analysis(
    project_id: str,
    analysis_id: str,
    db: Session = Depends(get_db),
) -> ReferenceAnalysisRecordRead:
    _get_project_or_404(db, project_id)
    job = db.get(Job, analysis_id)
    if not job or job.project_id != project_id or job.job_type != "reference_video_analyze":
        raise NotFoundError("参考片拆解记录", analysis_id)
    return _parse_job_to_record(job)


@router.get(
    "/{analysis_id}/beats/{beat_index}/frame",
    summary="安全只读获取拆解镜头中点真实帧缩略图（防路径穿越校验）",
)
def get_beat_frame_thumbnail(
    project_id: str,
    analysis_id: str,
    beat_index: int,
    request: Request,
    db: Session = Depends(get_db),
) -> FileResponse:
    _get_project_or_404(db, project_id)
    job = db.get(Job, analysis_id)
    if not job or job.project_id != project_id or job.job_type != "reference_video_analyze":
        raise NotFoundError("参考片拆解记录", analysis_id)
    if beat_index < 1 or beat_index > 100:
        raise NotFoundError("镜头缩略图", f"beat_{beat_index}")

    settings = request.app.state.settings
    base_dir = (settings.thumbs_dir / "ref_analysis" / analysis_id).resolve()
    target = (base_dir / f"beat_{beat_index:03d}.jpg").resolve()
    if not target.is_relative_to(base_dir) or not target.is_file():
        raise NotFoundError("镜头缩略图", f"{analysis_id}/beat_{beat_index:03d}.jpg")

    return FileResponse(path=str(target), media_type="image/jpeg")


@router.post(
    "/{analysis_id}/apply-to-brief",
    response_model=ProjectRead,
    summary="将已拆解的《爆款节奏骨架》幂等注入项目需求简报（供后续编剧专家继承）",
)
def apply_reference_to_brief(
    project_id: str,
    analysis_id: str,
    db: Session = Depends(get_db),
) -> ProjectRead:
    project = _get_project_or_404(db, project_id)
    job = db.get(Job, analysis_id)
    if not job or job.project_id != project_id or job.job_type != "reference_video_analyze":
        raise NotFoundError("参考片拆解记录", analysis_id)
    if job.status != "succeeded" or not job.result_json:
        raise ConflictError("参考片拆解任务尚未完成，无法注入简报。", detail={"status": job.status})

    result = ReferenceAnalysisResult.model_validate_json(job.result_json)
    block = (
        "\n\n--- AIVS 参考片节奏骨架（自动注入） ---\n"
        f"{result.brief_injection_snippet}\n"
        f"视觉关键词：{' / '.join(result.dna.visual_keywords)}\n"
        f"拆解来源任务：{result.analysis_id}\n"
        "--- 参考片节奏骨架结束 ---"
    )
    cleaned = _BRIEF_MARKER_RE.sub("", project.brief_text or "").rstrip()
    project.brief_text = f"{cleaned}{block}"
    project.updated_at = utc_now_iso()
    db.add(project)
    db.commit()
    db.refresh(project)
    return ProjectRead.from_orm_obj(project)
