from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.creative_director_v3 import (
    HybridMixStyle,
    ShotSourceMode,
    generate_hybrid_creative_plan,
    get_hybrid_studio_overview,
    patch_shot_hybrid_source,
)
from app.core.errors import NotFoundError
from app.core.job_engine import JobEngine
from app.core.visual_indexer import index_media_assets_v3
from app.deps import get_db, get_job_engine, get_provider_gateway
from app.models.domain import Project
from app.providers.billing import BillableProviderGateway

router = APIRouter(prefix="/api/v1/projects/{project_id}/hybrid", tags=["aivs-3.0-hybrid-creative"])


class HybridIndexMediaRequest(BaseModel):
    media_ids: list[str] | None = None
    creative_context: str = Field(default="", max_length=1200)
    force_reindex: bool = False


class HybridGeneratePlanRequest(BaseModel):
    creative_prompt: str = Field(
        default="",
        max_length=2500,
        description="导演创意指令（风格/情绪/反转钩子/重点画面/特效脑洞）",
    )
    media_ids: list[str] | None = None
    mix_style: HybridMixStyle = "balanced_hybrid"
    target_duration_sec: int | None = Field(default=None, ge=10, le=180)
    auto_index_missing: bool = True


class HybridPatchShotRequest(BaseModel):
    source_mode: ShotSourceMode | None = None
    source_media_id: str | None = None
    clear_source_media: bool = False
    trim_in_ms: int | None = Field(default=None, ge=0)
    trim_out_ms: int | None = Field(default=None, ge=500)
    camera_motion: str | None = Field(default=None, max_length=40)
    ai_generation_prompt: str | None = Field(default=None, max_length=1200)
    visual_desc: str | None = Field(default=None, max_length=800)
    narration_text: str | None = Field(default=None, max_length=300)


class HybridProduceRequest(BaseModel):
    shot_ids: list[str] | None = None
    prefer_t2i_plus_motion: bool = True
    auto_lock_animatic: bool = True


def _get_project_or_404(db: Session, project_id: str) -> Project:
    proj = db.get(Project, project_id)
    if not proj:
        raise NotFoundError("制片项目", project_id)
    return proj


@router.get("", summary="获取 AIVS 3.0 创意混剪导演台总览（视觉素材库、四源分镜表与实时预算预估）")
def read_hybrid_studio_overview(
    project_id: str,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    return get_hybrid_studio_overview(db, project=project, gateway=gateway)


@router.post("/index-media", summary="AIVS 3.0 第一层：AI 一键看图 & 看原片视频建立视觉语义与高光时间码索引")
async def run_hybrid_media_indexing(
    project_id: str,
    payload: HybridIndexMediaRequest,
    request: Request,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    result = await index_media_assets_v3(
        db,
        project=project,
        gateway=gateway,
        settings=request.app.state.settings,
        media_ids=payload.media_ids,
        creative_context=payload.creative_context,
        force_reindex=payload.force_reindex,
    )
    result["overview"] = get_hybrid_studio_overview(db, project=project, gateway=gateway)
    return result


@router.post(
    "/plan",
    status_code=status.HTTP_201_CREATED,
    summary="AIVS 3.0 第二层：综合「创意提示词 + 实拍图 + 原片视频」由导演大脑生成四源混剪分镜",
)
async def create_hybrid_creative_plan(
    project_id: str,
    payload: HybridGeneratePlanRequest,
    request: Request,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    result = await generate_hybrid_creative_plan(
        db,
        project=project,
        gateway=gateway,
        settings=request.app.state.settings,
        creative_prompt=payload.creative_prompt,
        media_ids=payload.media_ids,
        mix_style=payload.mix_style,
        target_duration_sec=payload.target_duration_sec,
        auto_index_missing=payload.auto_index_missing,
    )
    result["overview"] = get_hybrid_studio_overview(db, project=project, gateway=gateway)
    return result


@router.patch(
    "/shots/{shot_id}",
    summary="单镜自由切换四源模式（原片实剪 / 实拍图 I2V / AI 创意生成 / 4080 虚摄）与裁剪时间码",
)
def update_hybrid_shot_source(
    project_id: str,
    shot_id: str,
    payload: HybridPatchShotRequest,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    patch_shot_hybrid_source(
        db,
        project_id=project.id,
        shot_id=shot_id,
        source_mode=payload.source_mode,
        source_media_id=payload.source_media_id,
        clear_source_media=payload.clear_source_media,
        trim_in_ms=payload.trim_in_ms,
        trim_out_ms=payload.trim_out_ms,
        camera_motion=payload.camera_motion,
        ai_generation_prompt=payload.ai_generation_prompt,
        visual_desc=payload.visual_desc,
        narration_text=payload.narration_text,
    )
    return get_hybrid_studio_overview(db, project=project, gateway=gateway)


@router.post(
    "/produce",
    status_code=status.HTTP_202_ACCEPTED,
    summary="AIVS 3.0 第三层：派发四源混合镜头异步批量生产（原片精准实剪 + 云端 I2V/AI 创意 + 4080 虚摄）",
)
def submit_hybrid_production_job(
    project_id: str,
    payload: HybridProduceRequest,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    job = job_engine.enqueue(
        job_type="hybrid_v3_produce",
        project_id=project.id,
        requires_local_gpu=False,
        payload={
            "project_id": project.id,
            "shot_ids": payload.shot_ids,
            "prefer_t2i_plus_motion": payload.prefer_t2i_plus_motion,
            "auto_lock_animatic": payload.auto_lock_animatic,
        },
        max_retries=0,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "project_id": project.id,
        "sse_url": f"/api/v1/jobs/events?job_id={job.id}",
    }
