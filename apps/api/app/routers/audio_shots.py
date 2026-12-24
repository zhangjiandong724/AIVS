from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.audio_aligner import (
    AudioAlignmentPayload,
    create_atomic_shot,
    delete_atomic_shot,
    execute_audio_lock_pipeline,
    get_audio_alignment_state,
    merge_adjacent_shots,
    reorder_atomic_shots,
    split_atomic_shot,
    sync_shots_duration_to_audio,
    update_atomic_shot,
)
from app.core.errors import NotFoundError
from app.core.shootability_linter import ShootabilityLintReport
from app.deps import get_db, get_provider_gateway
from app.models.domain import PlanVersion, Project
from app.providers.billing import BillableProviderGateway
from app.routers.plans import ShotRead
from app.schemas.domain import CostLedgerRead

router = APIRouter(prefix="/api/v1/projects/{project_id}/plans/{version_id}", tags=["audio-lock-and-shots"])


class AudioLockRequest(BaseModel):
    source_mode: Literal["ai_tts", "uploaded_voice"] = "ai_tts"
    uploaded_audio_media_id: str | None = None
    voice_id: str = Field(default="zh_commercial_warm_male", min_length=1, max_length=120)
    speed: float = Field(default=1.0, ge=0.6, le=1.6)
    emotion: str = Field(default="confident", max_length=60)
    include_bgm: bool = False
    bgm_media_id: str | None = None
    bgm_mood: str = Field(default="暗黑影棚高定电子律动", max_length=120)
    allow_ad_law_override: bool = False


class AudioLockResponse(BaseModel):
    plan_version_id: str
    alignment: AudioAlignmentPayload
    shots: list[ShotRead]
    lint_report: ShootabilityLintReport
    ledger_entries: list[CostLedgerRead] = Field(default_factory=list)


class AudioAlignmentReadResponse(BaseModel):
    plan_version_id: str
    locked: bool
    alignment: AudioAlignmentPayload | None = None


class ShotCreateRequest(BaseModel):
    beat_label: str = Field(default="新增原子镜", min_length=1, max_length=60)
    duration_ms: int = Field(default=3000, ge=500, le=10000)
    shot_size: str = Field(default="中景", min_length=1, max_length=30)
    camera_motion: str = Field(default="微推镜头", min_length=1, max_length=40)
    visual_desc: str = Field(..., min_length=2, max_length=600)
    narration_text: str = Field(default="", max_length=300)
    insert_at: int | None = Field(default=None, ge=0)


class ShotUpdateRequest(BaseModel):
    beat_label: str | None = Field(default=None, min_length=1, max_length=60)
    duration_ms: int | None = Field(default=None, ge=500, le=10000)
    shot_size: str | None = Field(default=None, min_length=1, max_length=30)
    camera_motion: str | None = Field(default=None, min_length=1, max_length=40)
    visual_desc: str | None = Field(default=None, min_length=2, max_length=600)
    narration_text: str | None = Field(default=None, max_length=300)
    bible_asset_ids: list[str] | None = None
    keyframe_media_id: str | None = Field(default=None, max_length=120)


class ShotSplitRequest(BaseModel):
    split_ratio: float = Field(default=0.5, ge=0.2, le=0.8)


class ShotMergeRequest(BaseModel):
    shot_id_a: str = Field(..., min_length=1)
    shot_id_b: str = Field(..., min_length=1)


class ShotReorderRequest(BaseModel):
    shot_ids: list[str] = Field(..., min_length=1)


class ShotMutationResponse(BaseModel):
    plan_version_id: str
    shots: list[ShotRead]
    lint_report: ShootabilityLintReport
    sync_delta_ms: int | None = None


def _get_project_and_plan(db: Session, project_id: str, version_id: str) -> tuple[Project, PlanVersion]:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    pv = db.get(PlanVersion, version_id)
    if not pv or pv.project_id != project_id:
        raise NotFoundError("策划版本快照", version_id)
    return project, pv


@router.post(
    "/audio-lock",
    response_model=AudioLockResponse,
    summary="执行 Audio-Locked 音轨优先管线（TTS/实拍人声 + 可选 BGM + 毫秒级强制对齐 + 2–5s 原子切镜）",
)
async def run_audio_lock(
    project_id: str,
    version_id: str,
    payload: AudioLockRequest,
    request: Request,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> AudioLockResponse:
    project, pv = _get_project_and_plan(db, project_id, version_id)
    alignment, saved_shots, report, ledgers = await execute_audio_lock_pipeline(
        db,
        project=project,
        plan_version=pv,
        settings=request.app.state.settings,
        gateway=gateway,
        source_mode=payload.source_mode,
        uploaded_audio_media_id=payload.uploaded_audio_media_id,
        voice_id=payload.voice_id,
        speed=payload.speed,
        emotion=payload.emotion,
        include_bgm=payload.include_bgm,
        bgm_media_id=payload.bgm_media_id,
        bgm_mood=payload.bgm_mood,
        allow_ad_law_override=payload.allow_ad_law_override,
    )
    return AudioLockResponse(
        plan_version_id=pv.id,
        alignment=alignment,
        shots=[ShotRead.from_orm_obj(s) for s in saved_shots],
        lint_report=report,
        ledger_entries=[CostLedgerRead.from_orm_obj(r) for r in ledgers],
    )


@router.get(
    "/audio-lock",
    response_model=AudioAlignmentReadResponse,
    summary="查询策划版本当前已锁定的主配音音轨、BGM 与字词级对齐表",
)
def read_audio_lock(
    project_id: str,
    version_id: str,
    db: Session = Depends(get_db),
) -> AudioAlignmentReadResponse:
    _project, pv = _get_project_and_plan(db, project_id, version_id)
    align = get_audio_alignment_state(db, pv)
    return AudioAlignmentReadResponse(
        plan_version_id=pv.id,
        locked=align is not None,
        alignment=align,
    )


@router.post(
    "/shots",
    response_model=ShotMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="在原子分镜表任意位置新增镜头并重算时间码与 Linter",
)
def add_shot(
    project_id: str,
    version_id: str,
    payload: ShotCreateRequest,
    db: Session = Depends(get_db),
) -> ShotMutationResponse:
    project, pv = _get_project_and_plan(db, project_id, version_id)
    shots, report, delta = create_atomic_shot(
        db,
        project=project,
        plan_version=pv,
        beat_label=payload.beat_label,
        duration_ms=payload.duration_ms,
        shot_size=payload.shot_size,
        camera_motion=payload.camera_motion,
        visual_desc=payload.visual_desc,
        narration_text=payload.narration_text,
        insert_at=payload.insert_at,
    )
    return ShotMutationResponse(
        plan_version_id=pv.id,
        shots=[ShotRead.from_orm_obj(s) for s in shots],
        lint_report=report,
        sync_delta_ms=delta,
    )


@router.patch(
    "/shots/{shot_id}",
    response_model=ShotMutationResponse,
    summary="行内编辑单个原子镜头（自动重编译四方言并重跑 10 规则校验）",
)
def edit_shot(
    project_id: str,
    version_id: str,
    shot_id: str,
    payload: ShotUpdateRequest,
    db: Session = Depends(get_db),
) -> ShotMutationResponse:
    project, pv = _get_project_and_plan(db, project_id, version_id)
    shots, report, delta = update_atomic_shot(
        db,
        project=project,
        plan_version=pv,
        shot_id=shot_id,
        updates=payload.model_dump(exclude_unset=True),
    )
    return ShotMutationResponse(
        plan_version_id=pv.id,
        shots=[ShotRead.from_orm_obj(s) for s in shots],
        lint_report=report,
        sync_delta_ms=delta,
    )


@router.delete(
    "/shots/{shot_id}",
    response_model=ShotMutationResponse,
    summary="删除指定原子镜头（至少保留 1 镜）并重算连续时间码",
)
def remove_shot(
    project_id: str,
    version_id: str,
    shot_id: str,
    db: Session = Depends(get_db),
) -> ShotMutationResponse:
    project, pv = _get_project_and_plan(db, project_id, version_id)
    shots, report, delta = delete_atomic_shot(db, project=project, plan_version=pv, shot_id=shot_id)
    return ShotMutationResponse(
        plan_version_id=pv.id,
        shots=[ShotRead.from_orm_obj(s) for s in shots],
        lint_report=report,
        sync_delta_ms=delta,
    )


@router.post(
    "/shots/{shot_id}/split",
    response_model=ShotMutationResponse,
    summary="拆分单个原子镜头为两段并自动交替景别与旁白",
)
def split_shot(
    project_id: str,
    version_id: str,
    shot_id: str,
    payload: ShotSplitRequest,
    db: Session = Depends(get_db),
) -> ShotMutationResponse:
    project, pv = _get_project_and_plan(db, project_id, version_id)
    shots, report, delta = split_atomic_shot(
        db,
        project=project,
        plan_version=pv,
        shot_id=shot_id,
        split_ratio=payload.split_ratio,
    )
    return ShotMutationResponse(
        plan_version_id=pv.id,
        shots=[ShotRead.from_orm_obj(s) for s in shots],
        lint_report=report,
        sync_delta_ms=delta,
    )


@router.post(
    "/shots/merge",
    response_model=ShotMutationResponse,
    summary="合并两个相邻的原子镜头（时长/旁白/圣经绑定自动合并）",
)
def merge_shots(
    project_id: str,
    version_id: str,
    payload: ShotMergeRequest,
    db: Session = Depends(get_db),
) -> ShotMutationResponse:
    project, pv = _get_project_and_plan(db, project_id, version_id)
    shots, report, delta = merge_adjacent_shots(
        db,
        project=project,
        plan_version=pv,
        shot_id_a=payload.shot_id_a,
        shot_id_b=payload.shot_id_b,
    )
    return ShotMutationResponse(
        plan_version_id=pv.id,
        shots=[ShotRead.from_orm_obj(s) for s in shots],
        lint_report=report,
        sync_delta_ms=delta,
    )


@router.post(
    "/shots/reorder",
    response_model=ShotMutationResponse,
    summary="拖拽或上下移动调整全片原子镜头顺序并重算连续时间码",
)
def reorder_shots(
    project_id: str,
    version_id: str,
    payload: ShotReorderRequest,
    db: Session = Depends(get_db),
) -> ShotMutationResponse:
    project, pv = _get_project_and_plan(db, project_id, version_id)
    shots, report, delta = reorder_atomic_shots(
        db,
        project=project,
        plan_version=pv,
        ordered_shot_ids=payload.shot_ids,
    )
    return ShotMutationResponse(
        plan_version_id=pv.id,
        shots=[ShotRead.from_orm_obj(s) for s in shots],
        lint_report=report,
        sync_delta_ms=delta,
    )


@router.post(
    "/shots/sync-to-audio",
    response_model=ShotMutationResponse,
    summary="一键将手工编辑后的分镜总时长平滑零误差对齐至真实主音轨长度",
)
def sync_shots_to_audio(
    project_id: str,
    version_id: str,
    db: Session = Depends(get_db),
) -> ShotMutationResponse:
    project, pv = _get_project_and_plan(db, project_id, version_id)
    shots, report, delta = sync_shots_duration_to_audio(db, project=project, plan_version=pv)
    return ShotMutationResponse(
        plan_version_id=pv.id,
        shots=[ShotRead.from_orm_obj(s) for s in shots],
        lint_report=report,
        sync_delta_ms=delta,
    )
