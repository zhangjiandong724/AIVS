from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.budget import BudgetReservationRegistry, assert_within_budget_cap
from app.core.errors import AnimaticNotLockedError, NotFoundError
from app.core.job_engine import JobEngine
from app.core.upscale_4080 import (
    InterpMode,
    LutPresetId,
    UpscaleCodec,
    UpscaleFactoryOverviewResponse,
    build_upscale_factory_overview,
    validate_upscale_targets,
)
from app.core.video_factory import (
    VideoFactoryOverviewResponse,
    VideoTier,
    build_video_factory_overview,
    mark_shot_take_wasted,
    select_shot_take,
    update_shot_anchor_frames,
)
from app.core.vram_arbiter import VRAMLeaseManager
from app.deps import (
    get_db,
    get_job_engine,
    get_provider_registry,
    get_reservation_registry_dep,
    get_vram_arbiter,
)
from app.models.domain import MediaFile, PlanVersion, Project, Shot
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


class SubmitUpscale4080Request(BaseModel):
    take_ids: list[str] | None = None
    lut_preset: LutPresetId = "obsidian_gold_cinema"
    target_fps: int = Field(default=60, ge=24, le=60)
    interp_mode: InterpMode = "mci_optical_flow"
    grain_strength: int = Field(default=4, ge=0, le=12)
    cas_strength: float = Field(default=0.28, ge=0.0, le=0.6)
    codec: UpscaleCodec = "h264_nvenc"
    force_rerun: bool = False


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


# ============================================================================
# Phase 3 Step 3.4：本地 RTX 4080 电影级 4K/60fps/LUT 升格工厂（边际云费 ¥0.00）
# ============================================================================
@router.get(
    "/upscale-4080",
    response_model=UpscaleFactoryOverviewResponse,
    summary="获取本地 RTX 4080 4K/60fps/LUT 升格工厂总览、硬件能力与已定稿镜头升格对照表",
)
def get_upscale_4080_overview(
    project_id: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> UpscaleFactoryOverviewResponse:
    project = _get_project_or_404(db, project_id)
    return build_upscale_factory_overview(
        db,
        project=project,
        settings=vram_arbiter.settings,
        vram_arbiter=vram_arbiter,
    )


@router.post(
    "/upscale-4080",
    status_code=status.HTTP_202_ACCEPTED,
    summary="提交本地 RTX 4080 独占 4K 超分 + 60fps 光流补帧 + 全局电影 LUT 批处理任务（¥0 云费）",
)
def submit_upscale_4080_batch(
    project_id: str,
    payload: SubmitUpscale4080Request,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
) -> dict[str, Any]:
    # 前置红队硬校验：必须已锁 Animatic 且目标 Take 必须已星标定稿，严防空烧显卡
    project, bundles = validate_upscale_targets(db, project_id=project_id, take_ids=payload.take_ids)

    job = job_engine.enqueue(
        job_type="upscale_4080_factory",
        project_id=project.id,
        requires_local_gpu=True,
        payload={
            "project_id": project.id,
            "take_ids": payload.take_ids,
            "lut_preset": payload.lut_preset,
            "target_fps": payload.target_fps,
            "interp_mode": payload.interp_mode,
            "grain_strength": payload.grain_strength,
            "cas_strength": payload.cas_strength,
            "codec": payload.codec,
            "force_rerun": payload.force_rerun,
        },
        max_retries=0,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "project_id": project.id,
        "target_take_count": len(bundles),
        "lut_preset": payload.lut_preset,
        "target_fps": payload.target_fps,
        "requires_local_gpu": True,
        "marginal_cloud_cost_cny": 0.0,
        "sse_url": f"/api/v1/jobs/events?job_id={job.id}",
    }


@router.get(
    "/upscale-4080/{media_id}/download",
    summary="下载本地 4080 升格生成的 4K 60fps 电影级 MP4 文件",
)
def download_upscaled_4k_video(
    project_id: str,
    media_id: str,
    db: Session = Depends(get_db),
) -> FileResponse:
    _get_project_or_404(db, project_id)
    mf = db.get(MediaFile, media_id)
    if not mf or not Path(mf.abs_path).is_file():
        raise NotFoundError("4K 升格视频文件", media_id)
    return FileResponse(
        path=mf.abs_path,
        media_type="video/mp4",
        filename=mf.original_name or f"aivs_4k60_{media_id[:8]}.mp4",
    )
