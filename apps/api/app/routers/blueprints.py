from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.blueprint_dags import (
    AxisValidationReport,
    BlueprintCatalogItem,
    DramaSceneSpec,
    ProjectBlueprintOverviewResponse,
    ShortDramaEpisodeRecord,
    TalkingHeadRunRecord,
    ViralABMatrixRecord,
    ViralHookSpec,
    build_blueprints_catalog,
    build_project_blueprint_overview,
    render_short_drama_episode_dag,
    run_talking_head_dag,
    run_viral_ab_matrix_dag,
    validate_180_axis_rules,
)
from app.core.errors import NotFoundError
from app.core.vram_arbiter import VRAMLeaseManager
from app.deps import get_db, get_vram_arbiter
from app.models.domain import Project

router = APIRouter(prefix="/api/v1", tags=["specialized-dag-blueprints"])


class RunTalkingHeadRequest(BaseModel):
    script_lines: list[str] | None = None
    quote_cards: list[str] | None = None
    source_audio_media_id: str | None = None
    host_portrait_media_id: str | None = None
    silence_db: float = Field(default=-32.0, ge=-50.0, le=-15.0)
    min_silence_sec: float = Field(default=0.35, ge=0.15, le=2.0)
    fps: int = Field(default=30, ge=24, le=30)


class ValidateAxisRequest(BaseModel):
    scenes: list[DramaSceneSpec]
    auto_fix_axis: bool = False


class RunShortDramaEpisodeRequest(BaseModel):
    scenes: list[DramaSceneSpec] | None = None
    auto_fix_axis: bool = False
    reject_on_axis_violation: bool = True
    fps: int = Field(default=30, ge=24, le=30)


class RunViralABRequest(BaseModel):
    hooks: list[ViralHookSpec] | None = None
    body_headline: str = Field(default="15Bar 黄金萃取 · 预约立享首发礼遇", max_length=60)
    body_duration_ms: int = Field(default=5000, ge=2500, le=12000)
    body_media_id: str | None = None
    fps: int = Field(default=30, ge=24, le=30)


def _get_project_or_404(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise NotFoundError("制片项目", project_id)
    return p


@router.get(
    "/blueprints/catalog",
    response_model=list[BlueprintCatalogItem],
    summary="获取四大专用 DAG 蓝图全景目录与实跑统计",
)
def get_blueprints_catalog_endpoint(
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> list[BlueprintCatalogItem]:
    return build_blueprints_catalog(db, vram_arbiter.settings)


@router.get(
    "/projects/{project_id}/blueprint",
    response_model=ProjectBlueprintOverviewResponse,
    summary="获取单个项目的专用 DAG 蓝图运行台账与成品列表",
)
def get_project_blueprint_endpoint(
    project_id: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> ProjectBlueprintOverviewResponse:
    project = _get_project_or_404(db, project_id)
    return build_project_blueprint_overview(db, project=project, settings=vram_arbiter.settings)


@router.post(
    "/projects/{project_id}/blueprints/talking-head/run",
    response_model=TalkingHeadRunRecord,
    status_code=status.HTTP_201_CREATED,
    summary="执行口播精剪 DAG：Auto-Jumpcut 静音切口 + 语义匹配本地 B-Roll + 金句卡片 + 零漂移成片",
)
def run_talking_head_endpoint(
    project_id: str,
    payload: RunTalkingHeadRequest | None = None,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> TalkingHeadRunRecord:
    _get_project_or_404(db, project_id)
    req = payload or RunTalkingHeadRequest()
    return run_talking_head_dag(
        db,
        settings=vram_arbiter.settings,
        vram_arbiter=vram_arbiter,
        project_id=project_id,
        script_lines=req.script_lines,
        quote_cards=req.quote_cards,
        source_audio_media_id=req.source_audio_media_id,
        host_portrait_media_id=req.host_portrait_media_id,
        silence_db=req.silence_db,
        min_silence_sec=req.min_silence_sec,
        fps=req.fps,
    )


@router.post(
    "/projects/{project_id}/blueprints/short-drama/validate-axis",
    response_model=AxisValidationReport,
    summary="对短剧场次镜头执行 180° 影视轴线与对话视线校验",
)
def validate_short_drama_axis_endpoint(
    project_id: str,
    payload: ValidateAxisRequest,
    db: Session = Depends(get_db),
) -> AxisValidationReport:
    _get_project_or_404(db, project_id)
    rep, _fixed = validate_180_axis_rules(payload.scenes, auto_fix_axis=payload.auto_fix_axis)
    return rep


@router.post(
    "/projects/{project_id}/blueprints/short-drama/render-episode",
    response_model=ShortDramaEpisodeRecord,
    status_code=status.HTTP_201_CREATED,
    summary="执行连续短剧 DAG：四级树 + 跨集圣经继承 + 180° 轴线门禁 + PCM 口型同步分集出片",
)
def run_short_drama_episode_endpoint(
    project_id: str,
    payload: RunShortDramaEpisodeRequest | None = None,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> ShortDramaEpisodeRecord:
    _get_project_or_404(db, project_id)
    req = payload or RunShortDramaEpisodeRequest()
    return render_short_drama_episode_dag(
        db,
        settings=vram_arbiter.settings,
        vram_arbiter=vram_arbiter,
        project_id=project_id,
        scenes=req.scenes,
        auto_fix_axis=req.auto_fix_axis,
        reject_on_axis_violation=req.reject_on_axis_violation,
        fps=req.fps,
    )


@router.post(
    "/projects/{project_id}/blueprints/viral-ab/run",
    response_model=ViralABMatrixRecord,
    status_code=status.HTTP_201_CREATED,
    summary="执行爆款投流 A/B 赛马矩阵 DAG：1 套共享主体 × 3 套前 3 秒黄金钩子并发批量合成",
)
def run_viral_ab_endpoint(
    project_id: str,
    payload: RunViralABRequest | None = None,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> ViralABMatrixRecord:
    _get_project_or_404(db, project_id)
    req = payload or RunViralABRequest()
    return run_viral_ab_matrix_dag(
        db,
        settings=vram_arbiter.settings,
        vram_arbiter=vram_arbiter,
        project_id=project_id,
        hooks=req.hooks,
        body_headline=req.body_headline,
        body_duration_ms=req.body_duration_ms,
        body_media_id=req.body_media_id,
        fps=req.fps,
    )
