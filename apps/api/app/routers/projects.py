from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.budget import (
    BudgetReservationRegistry,
    assert_within_budget_cap,
    build_budget_circuit_breaker_report,
    get_budget_snapshot,
    record_signed_budget_override,
    round_cny,
)
from app.core.compliance import evaluate_compliance_gate
from app.core.errors import BudgetExceededError, NotFoundError, StateTransitionError
from app.core.state_machine import ProjectStage, transition_project_stage
from app.deps import get_db, get_reservation_registry_dep
from app.models.domain import CostLedger, Project, Series, utc_now_iso
from app.schemas.domain import (
    AnimaticLockRequest,
    BlockedMediaItemRead,
    BlueprintType,
    BudgetSnapshotRead,
    ComplianceGateRead,
    CostLedgerCreate,
    CostLedgerRead,
    ProjectCreate,
    ProjectRead,
    ProjectStageLiteral,
    ProjectTransitionRequest,
    ProjectTransitionResponse,
    ProjectUpdate,
)

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])


def _get_project_or_404(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    return project


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED, summary="创建制片项目")
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)) -> ProjectRead:
    if payload.series_id:
        series = db.get(Series, payload.series_id)
        if not series:
            raise NotFoundError("关联系列", payload.series_id)

    now = utc_now_iso()
    project = Project(
        series_id=payload.series_id,
        episode_no=payload.episode_no,
        title=payload.title,
        blueprint_type=payload.blueprint_type,
        intake_source=payload.intake_source,
        target_platform=payload.target_platform,
        aspect_ratio=payload.aspect_ratio,
        target_duration_ms=payload.target_duration_ms,
        goal=payload.goal,
        brief_text=payload.brief_text,
        stage=ProjectStage.INTAKE.value,
        animatic_locked=0,
        budget_cap_cny=round_cny(payload.budget_cap_cny),
        max_free_revisions=payload.max_free_revisions,
        revision_count=0,
        created_at=now,
        updated_at=now,
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return ProjectRead.from_orm_obj(project)


@router.get("", response_model=list[ProjectRead], summary="列出制片项目（支持按蓝图、阶段与关键词筛选）")
def list_projects(
    blueprint_type: BlueprintType | None = None,
    stage: ProjectStageLiteral | None = None,
    include_archived: bool = False,
    q: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[ProjectRead]:
    stmt = select(Project).order_by(Project.updated_at.desc())
    if blueprint_type:
        stmt = stmt.where(Project.blueprint_type == blueprint_type)
    if stage:
        stmt = stmt.where(Project.stage == stage)
    elif not include_archived:
        stmt = stmt.where(Project.stage != ProjectStage.ARCHIVED.value)
    if q and q.strip():
        like_term = f"%{q.strip()}%"
        stmt = stmt.where(Project.title.ilike(like_term))
    rows = db.execute(stmt.limit(limit).offset(offset)).scalars().all()
    return [ProjectRead.from_orm_obj(r) for r in rows]


@router.get("/{project_id}", response_model=ProjectRead, summary="获取单个项目详情")
def get_project(project_id: str, db: Session = Depends(get_db)) -> ProjectRead:
    return ProjectRead.from_orm_obj(_get_project_or_404(db, project_id))


@router.patch("/{project_id}", response_model=ProjectRead, summary="更新项目资料或负责人提额调整预算上限")
def update_project(project_id: str, payload: ProjectUpdate, db: Session = Depends(get_db)) -> ProjectRead:
    project = _get_project_or_404(db, project_id)
    if payload.title is not None:
        project.title = payload.title
    if payload.target_platform is not None:
        project.target_platform = payload.target_platform
    if payload.aspect_ratio is not None:
        project.aspect_ratio = payload.aspect_ratio
    if payload.target_duration_ms is not None:
        project.target_duration_ms = payload.target_duration_ms
    if payload.goal is not None:
        project.goal = payload.goal
    if payload.brief_text is not None:
        project.brief_text = payload.brief_text
    if payload.budget_cap_cny is not None:
        project.budget_cap_cny = round_cny(payload.budget_cap_cny)
    if payload.max_free_revisions is not None:
        project.max_free_revisions = payload.max_free_revisions

    project.updated_at = utc_now_iso()
    db.add(project)
    db.commit()
    db.refresh(project)
    return ProjectRead.from_orm_obj(project)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除项目（级联清理项目下子记录）")
def delete_project(project_id: str, db: Session = Depends(get_db)) -> Response:
    project = _get_project_or_404(db, project_id)
    db.delete(project)
    db.commit()
    db.expire_all()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{project_id}/transition", response_model=ProjectTransitionResponse, summary="执行受工业定律保护的状态机流转")
def transition_stage(
    project_id: str,
    payload: ProjectTransitionRequest,
    db: Session = Depends(get_db),
) -> ProjectTransitionResponse:
    project = _get_project_or_404(db, project_id)
    previous = project.stage
    new_stage, rev_inc = transition_project_stage(
        db,
        project,
        payload.target_stage,
        allow_watermarked_delivery=payload.allow_watermarked_delivery,
    )
    return ProjectTransitionResponse(
        project=ProjectRead.from_orm_obj(project),
        previous_stage=previous,  # type: ignore[arg-type]
        current_stage=new_stage.value,  # type: ignore[arg-type]
        revision_incremented=rev_inc,
    )


@router.post("/{project_id}/lock-animatic", response_model=ProjectRead, summary="锁定或解锁动态故事板预演（Animatic 网关）")
def lock_animatic(
    project_id: str,
    payload: AnimaticLockRequest,
    db: Session = Depends(get_db),
) -> ProjectRead:
    project = _get_project_or_404(db, project_id)
    if payload.locked and project.stage != ProjectStage.ANIMATIC_REVIEW.value:
        raise StateTransitionError(
            current_stage=project.stage,
            target_stage=ProjectStage.ANIMATIC_REVIEW.value,
            code="ANIMATIC_STAGE_REQUIRED",
            reason=f"仅当项目处于 ANIMATIC_REVIEW 阶段时才能锁定动态预演，当前阶段为 {project.stage}。",
        )
    project.animatic_locked = 1 if payload.locked else 0
    project.updated_at = utc_now_iso()
    db.add(project)
    db.commit()
    db.refresh(project)
    return ProjectRead.from_orm_obj(project)


@router.get("/{project_id}/budget", response_model=BudgetSnapshotRead, summary="实时查看项目算力预算、并发预占、废片损耗与熔断状态")
def get_project_budget(
    project_id: str,
    db: Session = Depends(get_db),
    reservations: BudgetReservationRegistry = Depends(get_reservation_registry_dep),
) -> BudgetSnapshotRead:
    project = _get_project_or_404(db, project_id)
    snap = get_budget_snapshot(db, project, reservation_registry=reservations)
    return BudgetSnapshotRead(**snap.__dict__)


class BudgetOverrideRequest(BaseModel):
    new_budget_cap_cny: float = Field(..., ge=0.0, le=1_000_000.0)
    reason: str = Field(..., min_length=4, max_length=500)
    signed_by: str = Field(..., min_length=2, max_length=80)


class BudgetBreakerDrillRequest(BaseModel):
    simulated_cap_cny: float = Field(default=1.0, ge=0.01, le=100.0)
    probe_video_cost_cny: float = Field(default=1.2, gt=0.0, le=1000.0)


@router.get("/{project_id}/budget/breaker", summary="获取 Phase 3 Step 3.3 预算熔断器全景报告（80%预警 / 100%熔断 / 模态占比 / 签字提额凭证）")
def get_project_budget_breaker(
    project_id: str,
    request: Request,
    db: Session = Depends(get_db),
    reservations: BudgetReservationRegistry = Depends(get_reservation_registry_dep),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    return build_budget_circuit_breaker_report(
        db,
        project=project,
        reservation_registry=reservations,
        settings=request.app.state.settings,
    )


@router.post("/{project_id}/budget/override", summary="负责人填写提额理由并签字放行预算熔断器（写入 SHA-256 不可篡改审计凭证）")
def sign_project_budget_override(
    project_id: str,
    payload: BudgetOverrideRequest,
    request: Request,
    db: Session = Depends(get_db),
    reservations: BudgetReservationRegistry = Depends(get_reservation_registry_dep),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    rec, _snap = record_signed_budget_override(
        db,
        project=project,
        new_budget_cap_cny=payload.new_budget_cap_cny,
        reason=payload.reason,
        signed_by=payload.signed_by,
        reservation_registry=reservations,
        settings=request.app.state.settings,
    )
    report = build_budget_circuit_breaker_report(
        db,
        project=project,
        reservation_registry=reservations,
        settings=request.app.state.settings,
    )
    return {
        "override": asdict(rec),
        "breaker": report,
    }


@router.post("/{project_id}/budget/breaker-drill", summary="红队演练：模拟将预算红线压至 ¥1.00，实时验证 402 硬熔断拦截（无损不改动原项目额度）")
def drill_budget_circuit_breaker(
    project_id: str,
    payload: BudgetBreakerDrillRequest,
    db: Session = Depends(get_db),
    reservations: BudgetReservationRegistry = Depends(get_reservation_registry_dep),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    snap = get_budget_snapshot(db, project, reservation_registry=reservations)
    # 若项目自身已超额或模拟红线压至 ¥1.00 后预估超标，真实抛出 402 BUDGET_CIRCUIT_BREAKER 证明防线生效
    effective_spent = max(snap.spent_cny, 0.0)
    if effective_spent + snap.reserved_cny + payload.probe_video_cost_cny > payload.simulated_cap_cny:
        raise BudgetExceededError(
            project_id=project.id,
            spent_cny=effective_spent,
            reserved_cny=snap.reserved_cny,
            estimated_cny=payload.probe_video_cost_cny,
            budget_cap_cny=payload.simulated_cap_cny,
        )
    return {
        "blocked": False,
        "message": "模拟额度足以放行本次探测调用",
    }


@router.get("/{project_id}/compliance-gate", response_model=ComplianceGateRead, summary="检查项目物理级版权水印门禁状态")
def get_project_compliance_gate(project_id: str, db: Session = Depends(get_db)) -> ComplianceGateRead:
    project = _get_project_or_404(db, project_id)
    gate = evaluate_compliance_gate(db, project)
    return ComplianceGateRead(
        project_id=gate.project_id,
        watermark_enforced=gate.watermark_enforced,
        master_export_allowed=gate.master_export_allowed,
        total_referenced_media=gate.total_referenced_media,
        blocked_items=[BlockedMediaItemRead(**b.__dict__) for b in gate.blocked_items],
    )


@router.post("/{project_id}/costs", response_model=CostLedgerRead, status_code=status.HTTP_201_CREATED, summary="写入算力或制作费用（受预算熔断守卫拦截）")
def record_project_cost(
    project_id: str,
    payload: CostLedgerCreate,
    db: Session = Depends(get_db),
    reservations: BudgetReservationRegistry = Depends(get_reservation_registry_dep),
) -> CostLedgerRead:
    project = _get_project_or_404(db, project_id)
    amount = round_cny(payload.amount_cny)
    if payload.enforce_budget_cap:
        assert_within_budget_cap(db, project, amount, reservation_registry=reservations)

    entry = CostLedger(
        project_id=project.id,
        job_id=payload.job_id,
        stage=payload.stage,
        adapter_type=payload.adapter_type,
        provider=payload.provider,
        model_name=payload.model_name,
        usage_units=payload.usage_units,
        unit_name=payload.unit_name,
        amount_cny=amount,
        is_retry=1 if payload.is_retry else 0,
        created_at=utc_now_iso(),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return CostLedgerRead.from_orm_obj(entry)


@router.get("/{project_id}/costs", response_model=list[CostLedgerRead], summary="列出项目算力与制作费用明细")
def list_project_costs(
    project_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[CostLedgerRead]:
    _get_project_or_404(db, project_id)
    rows = (
        db.execute(
            select(CostLedger)
            .where(CostLedger.project_id == project_id)
            .order_by(CostLedger.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        .scalars()
        .all()
    )
    return [CostLedgerRead.from_orm_obj(r) for r in rows]
