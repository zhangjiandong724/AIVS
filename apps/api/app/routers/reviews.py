from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.budget import BudgetReservationRegistry
from app.core.errors import NotFoundError
from app.core.job_engine import JobEngine
from app.core.review_portal import (
    ChangeOrderRecord,
    CommentShotReworkResponse,
    MilestoneLockCertificate,
    ProjectReviewOverviewResponse,
    PublicReviewPortalPayload,
    ReviewCommentRead,
    ReviewMilestone,
    ReviewSessionRecord,
    RevisionSubmitResponse,
    approve_and_lock_milestone,
    apply_comment_rework_and_resolve,
    build_project_review_overview,
    create_review_session,
    dispatch_comment_shot_rework,
    get_public_review_portal_payload,
    revoke_review_session,
    submit_portal_pin_comment,
    submit_portal_revision_round,
    toggle_review_comment_resolved,
    update_change_order_status,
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

router = APIRouter(prefix="/api/v1", tags=["client-review-portal"])


class CreateReviewSessionRequest(BaseModel):
    client_name: str = Field(..., min_length=1, max_length=60)
    milestone: ReviewMilestone = "rough_cut"
    media_id: str | None = None
    expires_hours: int = Field(default=72, ge=1, le=720)
    burn_physical_watermark: bool = False


class SubmitPinCommentRequest(BaseModel):
    timestamp_ms: int = Field(..., ge=0)
    coord_x_norm: float | None = Field(default=None, ge=0.0, le=1.0)
    coord_y_norm: float | None = Field(default=None, ge=0.0, le=1.0)
    author_name: str | None = Field(default=None, max_length=60)
    comment_text: str = Field(..., min_length=1, max_length=600)


class SubmitRevisionRoundRequest(BaseModel):
    reason: str = Field(default="客户提交本轮修改清单", max_length=300)


class ApproveMilestoneRequest(BaseModel):
    approved_by: str | None = Field(default=None, max_length=60)
    approval_note: str = Field(default="确认画面、配音与节奏无误，同意锁定本里程碑。", max_length=300)


class ToggleCommentResolvedRequest(BaseModel):
    resolved: bool


class CommentShotReworkRequest(BaseModel):
    take_count: int = Field(default=2, ge=1, le=4)


class UpdateChangeOrderStatusRequest(BaseModel):
    status: Literal["pending_client_approval", "approved", "waived", "paid"]


def _get_project_or_404(db: Session, project_id: str) -> Project:
    p = db.get(Project, project_id)
    if not p:
        raise NotFoundError("制片项目", project_id)
    return p


# ============================================================================
# A. 内部制片工作台管理端点
# ============================================================================
@router.get(
    "/projects/{project_id}/reviews",
    response_model=ProjectReviewOverviewResponse,
    summary="获取项目外部审片外链、实时回流打点批注、锁稿凭证与超次变更增补单",
)
def get_project_reviews_endpoint(
    project_id: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> ProjectReviewOverviewResponse:
    project = _get_project_or_404(db, project_id)
    return build_project_review_overview(db, settings=vram_arbiter.settings, project=project)


@router.post(
    "/projects/{project_id}/reviews/sessions",
    response_model=ReviewSessionRecord,
    status_code=status.HTTP_201_CREATED,
    summary="一键生成带动态水印的加密审片外链（支持可选物理烧录防盗水印 MP4）",
)
def create_review_session_endpoint(
    project_id: str,
    payload: CreateReviewSessionRequest,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> ReviewSessionRecord:
    _get_project_or_404(db, project_id)
    return create_review_session(
        db,
        settings=vram_arbiter.settings,
        project_id=project_id,
        client_name=payload.client_name,
        milestone=payload.milestone,
        media_id=payload.media_id,
        expires_hours=payload.expires_hours,
        burn_physical_watermark=payload.burn_physical_watermark,
    )


@router.post(
    "/projects/{project_id}/reviews/sessions/{token}/revoke",
    response_model=ReviewSessionRecord,
    summary="一键吊销外部审片链接",
)
def revoke_review_session_endpoint(
    project_id: str,
    token: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> ReviewSessionRecord:
    return revoke_review_session(db, settings=vram_arbiter.settings, project_id=project_id, token=token)


@router.patch(
    "/projects/{project_id}/reviews/comments/{comment_id}",
    response_model=ReviewCommentRead,
    summary="制片人标记客户打点批注为已解决或重新打开",
)
def toggle_comment_resolved_endpoint(
    project_id: str,
    comment_id: str,
    payload: ToggleCommentResolvedRequest,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> ReviewCommentRead:
    return toggle_review_comment_resolved(
        db,
        settings=vram_arbiter.settings,
        project_id=project_id,
        comment_id=comment_id,
        resolved=payload.resolved,
    )


@router.post(
    "/projects/{project_id}/reviews/comments/{comment_id}/rework-shot",
    response_model=CommentShotReworkResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="一键携带客户打点批注原话派发对应单镜局部重抽返工任务（受 Animatic 与预算熔断保护）",
)
def dispatch_comment_shot_rework_endpoint(
    project_id: str,
    comment_id: str,
    payload: CommentShotReworkRequest | None = None,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
    provider_registry: ProviderRegistry = Depends(get_provider_registry),
    reservations: BudgetReservationRegistry = Depends(get_reservation_registry_dep),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> CommentShotReworkResponse:
    req = payload or CommentShotReworkRequest()
    return dispatch_comment_shot_rework(
        db,
        settings=vram_arbiter.settings,
        job_engine=job_engine,
        provider_registry=provider_registry,
        reservations=reservations,
        project_id=project_id,
        comment_id=comment_id,
        take_count=req.take_count,
    )


@router.post(
    "/projects/{project_id}/reviews/change-orders/{change_order_id}/status",
    response_model=ChangeOrderRecord,
    summary="更新超次改稿商业变更增补单状态",
)
def update_change_order_status_endpoint(
    project_id: str,
    change_order_id: str,
    payload: UpdateChangeOrderStatusRequest,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> ChangeOrderRecord:
    return update_change_order_status(
        db,
        settings=vram_arbiter.settings,
        project_id=project_id,
        change_order_id=change_order_id,
        new_status=payload.status,
    )


@router.post(
    "/projects/{project_id}/reviews/comments/{comment_id}/apply-rework",
    response_model=ReviewCommentRead,
    summary="采纳该批注的 Before/After 精修对比效果：自动定稿最新 Take 并标记已解决同步回客户门户",
)
def apply_comment_rework_endpoint(
    project_id: str,
    comment_id: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> ReviewCommentRead:
    return apply_comment_rework_and_resolve(
        db,
        settings=vram_arbiter.settings,
        project_id=project_id,
        comment_id=comment_id,
    )


# ============================================================================
# B. 外部客户轻量免登录审片门户端点（Token 鉴权）
# ============================================================================
@router.get(
    "/review-portal/{token}",
    response_model=PublicReviewPortalPayload,
    summary="外部客户打开加密审片页获取视频、动态水印、打点批注与免费改稿额度",
)
def get_public_review_portal_endpoint(
    token: str,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> PublicReviewPortalPayload:
    return get_public_review_portal_payload(db, settings=vram_arbiter.settings, token=token)


@router.post(
    "/review-portal/{token}/comments",
    response_model=ReviewCommentRead,
    status_code=status.HTTP_201_CREATED,
    summary="外部客户在任意帧点击画面打点提交批注（实时回流并精准映射本地 Shot）",
)
def submit_portal_comment_endpoint(
    token: str,
    payload: SubmitPinCommentRequest,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> ReviewCommentRead:
    return submit_portal_pin_comment(
        db,
        settings=vram_arbiter.settings,
        token=token,
        timestamp_ms=payload.timestamp_ms,
        coord_x_norm=payload.coord_x_norm,
        coord_y_norm=payload.coord_y_norm,
        author_name=payload.author_name,
        comment_text=payload.comment_text,
    )


@router.post(
    "/review-portal/{token}/request-revision",
    response_model=RevisionSubmitResponse,
    status_code=status.HTTP_201_CREATED,
    summary="外部客户提交一轮正式改稿申请（超合同免费轮次自动触发超次变更预警并生成增补单）",
)
def submit_portal_revision_endpoint(
    token: str,
    payload: SubmitRevisionRoundRequest | None = None,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> RevisionSubmitResponse:
    req = payload or SubmitRevisionRoundRequest()
    return submit_portal_revision_round(
        db,
        settings=vram_arbiter.settings,
        token=token,
        reason=req.reason,
    )


@router.post(
    "/review-portal/{token}/approve-lock",
    response_model=MilestoneLockCertificate,
    status_code=status.HTTP_201_CREATED,
    summary="外部客户点击「确认锁定」写入不可篡改 SHA-256 里程碑确认凭证",
)
def approve_milestone_endpoint(
    token: str,
    payload: ApproveMilestoneRequest | None = None,
    db: Session = Depends(get_db),
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> MilestoneLockCertificate:
    req = payload or ApproveMilestoneRequest()
    return approve_and_lock_milestone(
        db,
        settings=vram_arbiter.settings,
        token=token,
        approved_by=req.approved_by,
        approval_note=req.approval_note,
    )
