from __future__ import annotations

from enum import StrEnum

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.budget import get_budget_snapshot
from app.core.compliance import evaluate_compliance_gate
from app.core.errors import (
    AnimaticNotLockedError,
    AssetBibleIncompleteError,
    BudgetExceededError,
    ComplianceGateError,
    StateTransitionError,
)
from app.models.domain import BibleAsset, Project, utc_now_iso


class ProjectStage(StrEnum):
    INTAKE = "INTAKE"
    BIBLE_LOCKED = "BIBLE_LOCKED"
    SCRIPT_APPROVED = "SCRIPT_APPROVED"
    AUDIO_LOCKED = "AUDIO_LOCKED"
    ANIMATIC_REVIEW = "ANIMATIC_REVIEW"
    SHOT_PRODUCTION = "SHOT_PRODUCTION"
    POST_COMPOSE = "POST_COMPOSE"
    QC_GATE = "QC_GATE"
    CLIENT_DELIVERY = "CLIENT_DELIVERY"
    ARCHIVED = "ARCHIVED"


# 严格遵循 AIVS 2.0 工业状态机流转图（含合法返工回路与归档路径）
LEGAL_TRANSITIONS: dict[ProjectStage, set[ProjectStage]] = {
    ProjectStage.INTAKE: {ProjectStage.BIBLE_LOCKED, ProjectStage.ARCHIVED},
    ProjectStage.BIBLE_LOCKED: {ProjectStage.SCRIPT_APPROVED, ProjectStage.INTAKE, ProjectStage.ARCHIVED},
    ProjectStage.SCRIPT_APPROVED: {ProjectStage.AUDIO_LOCKED, ProjectStage.BIBLE_LOCKED, ProjectStage.ARCHIVED},
    ProjectStage.AUDIO_LOCKED: {ProjectStage.ANIMATIC_REVIEW, ProjectStage.SCRIPT_APPROVED, ProjectStage.ARCHIVED},
    ProjectStage.ANIMATIC_REVIEW: {
        ProjectStage.SHOT_PRODUCTION,
        ProjectStage.SCRIPT_APPROVED,  # 客户审预演片退回改脚本节奏
        ProjectStage.ARCHIVED,
    },
    ProjectStage.SHOT_PRODUCTION: {ProjectStage.POST_COMPOSE, ProjectStage.ANIMATIC_REVIEW, ProjectStage.ARCHIVED},
    ProjectStage.POST_COMPOSE: {ProjectStage.QC_GATE, ProjectStage.SHOT_PRODUCTION, ProjectStage.ARCHIVED},
    ProjectStage.QC_GATE: {
        ProjectStage.CLIENT_DELIVERY,
        ProjectStage.SHOT_PRODUCTION,  # 质检局部返工（仅重抽坏镜头）
        ProjectStage.POST_COMPOSE,
        ProjectStage.ARCHIVED,
    },
    ProjectStage.CLIENT_DELIVERY: {ProjectStage.QC_GATE, ProjectStage.ARCHIVED},
    ProjectStage.ARCHIVED: {ProjectStage.INTAKE},
}

# 触发“商业改稿轮次 +1”的返工回退边
REVISION_TRIGGER_EDGES: set[tuple[ProjectStage, ProjectStage]] = {
    (ProjectStage.ANIMATIC_REVIEW, ProjectStage.SCRIPT_APPROVED),
    (ProjectStage.QC_GATE, ProjectStage.SHOT_PRODUCTION),
    (ProjectStage.CLIENT_DELIVERY, ProjectStage.QC_GATE),
}

# 按蓝图类型执行 Asset-First 圣经锁定硬检查
BLUEPRINT_REQUIRED_LOCKED_BIBLE_ANY: dict[str, list[str]] = {
    "product_ad": ["product", "brand_kit"],  # 商业产品广告/企业宣传片至少锁定产品或品牌VI圣经
    "short_drama": ["character"],            # 短剧连载至少锁定 1 名主角圣经防换脸
    "talking_head": ["voice", "character"],  # 口播至少锁定人设/声纹圣经
    "viral_ab": [],                          # 热点赛马允许轻圣经快跑
}


def _check_asset_bible_guard(db: Session, project: Project) -> None:
    required_any = BLUEPRINT_REQUIRED_LOCKED_BIBLE_ANY.get(project.blueprint_type, [])
    if not required_any:
        return

    owner_cond = BibleAsset.project_id == project.id
    if project.series_id:
        owner_cond = or_(BibleAsset.project_id == project.id, BibleAsset.series_id == project.series_id)

    matched = db.execute(
        select(BibleAsset.id)
        .where(
            owner_cond,
            BibleAsset.locked == 1,
            BibleAsset.asset_type.in_(required_any),
        )
        .limit(1)
    ).scalar_one_or_none()

    if matched is None:
        raise AssetBibleIncompleteError(
            project_id=project.id,
            blueprint_type=project.blueprint_type,
            missing_types=required_any,
        )


def transition_project_stage(
    db: Session,
    project: Project,
    target_stage_raw: str,
    *,
    allow_watermarked_delivery: bool = False,
) -> tuple[ProjectStage, bool]:
    """
    执行受三大工业定律与物理合规门禁保护的状态机流转。
    返回: (新阶段, 是否触发了商业改稿轮次递增)
    """
    try:
        current = ProjectStage(project.stage)
        target = ProjectStage(target_stage_raw)
    except ValueError as exc:
        raise StateTransitionError(
            current_stage=project.stage,
            target_stage=target_stage_raw,
            reason=f"无效的项目阶段名称：{target_stage_raw}",
        ) from exc

    if current == target:
        raise StateTransitionError(
            current_stage=current.value,
            target_stage=target.value,
            reason=f"项目已处于 {current.value} 阶段，无需重复流转。",
        )

    allowed = LEGAL_TRANSITIONS.get(current, set())
    if target not in allowed:
        raise StateTransitionError(
            current_stage=current.value,
            target_stage=target.value,
            reason=(
                f"禁止跳步或非法状态流转：{current.value} -> {target.value}。"
                f"当前阶段仅允许流转至：{sorted(s.value for s in allowed)}"
            ),
            detail={"allowed_targets": sorted(s.value for s in allowed)},
        )

    # 守卫 1：Asset-First（进入 BIBLE_LOCKED 前校验必需圣经资产已锁定）
    if target == ProjectStage.BIBLE_LOCKED:
        _check_asset_bible_guard(db, project)

    # 守卫 2：Animatic-First + 预算红线（进入 SHOT_PRODUCTION 前必须锁预演且未熔断）
    if target == ProjectStage.SHOT_PRODUCTION:
        if not project.animatic_locked:
            raise AnimaticNotLockedError(project_id=project.id, current_stage=current.value)
        budget = get_budget_snapshot(db, project)
        if budget.circuit_broken_100pct:
            raise BudgetExceededError(
                project_id=project.id,
                spent_cny=budget.spent_cny,
                estimated_cny=0.0,
                budget_cap_cny=budget.budget_cap_cny,
            )

    # 守卫 3：物理级版权合规门禁（进入 CLIENT_DELIVERY 前检查是否存在未核验/过期素材）
    if target == ProjectStage.CLIENT_DELIVERY and not allow_watermarked_delivery:
        gate = evaluate_compliance_gate(db, project)
        if gate.watermark_enforced:
            raise ComplianceGateError(
                project_id=project.id,
                blocked_media_ids=[b.media_id for b in gate.blocked_items],
            )

    # 若从预演审片退回改脚本，自动解除预演锁定，强制重审重锁
    if target == ProjectStage.SCRIPT_APPROVED and current == ProjectStage.ANIMATIC_REVIEW:
        project.animatic_locked = 0

    revision_incremented = False
    if (current, target) in REVISION_TRIGGER_EDGES:
        project.revision_count += 1
        revision_incremented = True

    project.stage = target.value
    project.updated_at = utc_now_iso()
    db.add(project)
    db.commit()
    db.refresh(project)
    return target, revision_incremented
