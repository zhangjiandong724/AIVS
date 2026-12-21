from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.budget import BudgetReservationRegistry, assert_within_budget_cap
from app.core.errors import AnimaticNotLockedError, NotFoundError
from app.core.job_engine import JobEngine
from app.core.video_factory import (
    VideoFactoryOverviewResponse,
    VideoTier,
    build_video_factory_overview,
    mark_shot_take_wasted,
    select_shot_take,
    update_shot_anchor_frames,
)
from app.deps import (
    get_db,
    get_job_engine,
    get_provider_registry,
    get_reservation_registry_dep,
)
from app.models.domain import PlanVersion, Project, Shot
from app.providers.registry import ProviderRegistry

router = APIRouter(prefix="/api/v1/projects/{project_id}", tags=["video-factory"])


class UpdateShotFramesRequest(BaseModel):
    keyframe_media_id: str | None = None
    endframe_media_id: str | None = None
    clear_endframe: bool = False


class GenerateShotTakesRequest(BaseModel):
    take_count: int = Field(default=3, ge=1, le=4)
    tier: VideoTier = "draft_720p"
    custom_prompt: str | None = Field(default=None, max_length=2000)
    use_endframe: bool = True


class MarkTakeWasteRequest(BaseModel):
    wasted: bool = True


def _get_project_or_404(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise NotFoundError("制片项目", project_id)
    return p


@router.get(
    "/video-factory",
    response_model=VideoFactoryOverviewResponse,
    summary="获取项目视频工厂总览：全部分镜首尾帧锚定、Multi-Take 抽卡池与废片率实时复盘",
)
def get_video_factory_overview(
    project_id: str,
    db: Session = Depends(get_db),
    provider_registry: ProviderRegistry = Depends(get_provider_registry),
) -> VideoFactoryOverviewResponse:
    project = _get_project_or_404(db, project_id)
    vid_adapter = provider_registry.get_video()
    return build_video_factory_overview(
        db,
        project=project,
        video_provider=vid_adapter.provider_name,
        video_model=vid_adapter.model_name,
        video_is_mock=vid_adapter.is_mock,
    )


@router.put(
    "/shots/{shot_id}/frames",
    response_model=VideoFactoryOverviewResponse,
    summary="绑定或更新单镜头的首帧（First Frame）与尾帧（Last Frame）锚定图",
)
def put_shot_anchor_frames(
    project_id: str,
    shot_id: str,
    payload: UpdateShotFramesRequest,
    db: Session = Depends(get_db),
    provider_registry: ProviderRegistry = Depends(get_provider_registry),
) -> VideoFactoryOverviewResponse:
    project = _get_project_or_404(db, project_id)
    update_shot_anchor_frames(
        db,
        project_id=project.id,
        shot_id=shot_id,
        keyframe_media_id=payload.keyframe_media_id,
        endframe_media_id=payload.endframe_media_id,
        clear_endframe=payload.clear_endframe,
    )
    vid_adapter = provider_registry.get_video()
    return build_video_factory_overview(
        db,
        project=project,
        video_provider=vid_adapter.provider_name,
        video_model=vid_adapter.model_name,
        video_is_mock=vid_adapter.is_mock,
    )


@router.post(
    "/shots/{shot_id}/takes/generate",
    status_code=status.HTTP_202_ACCEPTED,
    summary="对单镜头发起 N=1..4 路并发视频抽卡（严格执行 Animatic 409 门禁与预算 402 熔断）",
)
def submit_shot_takes_generate(
    project_id: str,
    shot_id: str,
    payload: GenerateShotTakesRequest,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
    provider_registry: ProviderRegistry = Depends(get_provider_registry),
    reservations: BudgetReservationRegistry = Depends(get_reservation_registry_dep),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    # 红线 1：Animatic-First 未锁稿硬拦截 409
    if not project.animatic_locked:
        raise AnimaticNotLockedError(project.id, project.stage)

    shot = db.get(Shot, shot_id)
    if not shot:
        raise NotFoundError("原子镜头", shot_id)
    pv = db.get(PlanVersion, shot.plan_version_id)
    if not pv or pv.project_id != project.id:
        raise NotFoundError("原子镜头", shot_id)

    # 红线 2：预算熔断器前置整批估算（N 路总估算超标直接 402 熔断，零入队零扣费）
    vid_adapter = provider_registry.get_video()
    dur_s = max(1.5, min(10.0, shot.duration_ms / 1000.0))
    single_est = float(vid_adapter.estimate_cost_cny(duration_s=dur_s, tier=payload.tier))
    batch_est = round(single_est * payload.take_count, 4)
    if batch_est > 0:
        assert_within_budget_cap(db, project, batch_est, reservation_registry=reservations)

    job = job_engine.enqueue(
        job_type="shot_takes_generate",
        project_id=project.id,
        requires_local_gpu=False,
        payload={
            "project_id": project.id,
            "shot_id": shot.id,
            "take_count": payload.take_count,
            "tier": payload.tier,
            "custom_prompt": payload.custom_prompt,
            "use_endframe": payload.use_endframe,
        },
        max_retries=0,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "shot_id": shot.id,
        "take_count": payload.take_count,
        "tier": payload.tier,
        "estimated_total_cny": batch_est,
        "sse_url": f"/api/v1/jobs/events?job_id={job.id}",
    }


@router.post(
    "/shots/{shot_id}/takes/{take_id}/select",
    response_model=VideoFactoryOverviewResponse,
    summary="盲选星标定稿指定 Take，自动将同镜其余未采用 Take 标记为废片 (is_wasted=true)",
)
def select_winning_take(
    project_id: str,
    shot_id: str,
    take_id: str,
    db: Session = Depends(get_db),
    provider_registry: ProviderRegistry = Depends(get_provider_registry),
) -> VideoFactoryOverviewResponse:
    project = _get_project_or_404(db, project_id)
    select_shot_take(db, project_id=project.id, shot_id=shot_id, take_id=take_id)
    vid_adapter = provider_registry.get_video()
    return build_video_factory_overview(
        db,
        project=project,
        video_provider=vid_adapter.provider_name,
        video_model=vid_adapter.model_name,
        video_is_mock=vid_adapter.is_mock,
    )


@router.post(
    "/shots/{shot_id}/takes/{take_id}/waste",
    response_model=VideoFactoryOverviewResponse,
    summary="手动标记或取消标记某 Take 为废片 (is_wasted)",
)
def toggle_take_waste(
    project_id: str,
    shot_id: str,
    take_id: str,
    payload: MarkTakeWasteRequest,
    db: Session = Depends(get_db),
    provider_registry: ProviderRegistry = Depends(get_provider_registry),
) -> VideoFactoryOverviewResponse:
    project = _get_project_or_404(db, project_id)
    mark_shot_take_wasted(db, project_id=project.id, shot_id=shot_id, take_id=take_id, wasted=payload.wasted)
    vid_adapter = provider_registry.get_video()
    return build_video_factory_overview(
        db,
        project=project,
        video_provider=vid_adapter.provider_name,
        video_model=vid_adapter.model_name,
        video_is_mock=vid_adapter.is_mock,
    )
