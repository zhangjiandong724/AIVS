from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.ad_law_radar import AdLawWarning, auto_sanitize_ad_law_text, scan_ad_law
from app.core.audio_aligner import get_audio_alignment_state
from app.core.creative_experts import (
    CreativeDirection,
    StrategistDiagnosis,
    _load_project_bible_map,
    autofix_persisted_plan_shots,
    compile_visual_director_shots,
    generate_plan_version,
    load_plan_shots_as_specs,
    rollback_plan_version,
    run_strategist_expert,
    save_manual_plan_revision,
)
from app.core.errors import NotFoundError
from app.core.shootability_linter import (
    ShootabilityLintReport,
    ShotSpecInput,
    auto_fix_shots,
    run_shootability_linter,
)
from app.deps import get_db, get_provider_gateway
from app.models.domain import PlanVersion, Project, Shot
from app.providers.billing import BillableProviderGateway
from app.schemas.domain import CostLedgerRead, ProjectRead

router = APIRouter(prefix="/api/v1/projects/{project_id}/plans", tags=["plans-and-linter"])


class StrategizeRequest(BaseModel):
    extra_notes: str = Field(default="", max_length=1000)


class StrategizeResponse(BaseModel):
    diagnosis: StrategistDiagnosis
    ledger_entries: list[CostLedgerRead] = Field(default_factory=list)


class PlanGenerateRequest(BaseModel):
    direction_index: int = Field(default=0, ge=0, le=2)
    custom_instruction: str = Field(default="", max_length=1500)


class PlanManualRevisionRequest(BaseModel):
    script_text: str = Field(..., min_length=5, max_length=20000)
    direction_index: int | None = Field(default=None, ge=0, le=2)
    base_version_id: str | None = None


class PlanVersionRead(BaseModel):
    id: str
    project_id: str
    version_no: int
    direction_index: int
    directions: list[CreativeDirection] = Field(default_factory=list)
    script_text: str
    ad_law_warnings: list[AdLawWarning] = Field(default_factory=list)
    ad_law_error_count: int = 0
    shot_count: int = 0
    is_active: bool = False
    created_by: str
    created_at: str

    @classmethod
    def from_orm_obj(cls, pv: PlanVersion, *, active_id: str | None, shot_count: int = 0) -> PlanVersionRead:
        try:
            raw_dirs = json.loads(pv.directions_json or "[]")
        except Exception:
            raw_dirs = []
        directions: list[CreativeDirection] = []
        if isinstance(raw_dirs, list):
            for item in raw_dirs:
                try:
                    directions.append(CreativeDirection.model_validate(item))
                except Exception:
                    continue

        try:
            raw_warns = json.loads(pv.ad_law_warnings_json or "[]")
        except Exception:
            raw_warns = []
        warnings: list[AdLawWarning] = []
        if isinstance(raw_warns, list):
            for item in raw_warns:
                try:
                    warnings.append(AdLawWarning.model_validate(item))
                except Exception:
                    continue

        return cls(
            id=pv.id,
            project_id=pv.project_id,
            version_no=pv.version_no,
            direction_index=pv.direction_index,
            directions=directions,
            script_text=pv.script_text,
            ad_law_warnings=warnings,
            ad_law_error_count=sum(1 for w in warnings if w.severity == "ERROR"),
            shot_count=shot_count,
            is_active=(active_id == pv.id),
            created_by=pv.created_by,
            created_at=pv.created_at,
        )


class PlanGenerateResponse(BaseModel):
    plan: PlanVersionRead
    project: ProjectRead
    ledger_entries: list[CostLedgerRead] = Field(default_factory=list)


class PlanSanitizeResponse(BaseModel):
    plan: PlanVersionRead
    replaced_count: int
    warnings_before_count: int
    warnings_after_count: int


class ShotRead(BaseModel):
    id: str
    plan_version_id: str
    order_index: int
    beat_label: str
    start_ms: int
    duration_ms: int
    shot_size: str
    camera_motion: str
    visual_desc: str
    narration_text: str
    bible_asset_ids: list[str]
    keyframe_media_id: str | None = None
    model_prompts: dict[str, str]
    lint_warnings: list[dict[str, Any]]
    qc_status: str

    @classmethod
    def from_orm_obj(cls, row: Shot) -> ShotRead:
        def _safe_json(raw: str | None, fallback: Any) -> Any:
            try:
                return json.loads(raw or "")
            except Exception:
                return fallback

        b_ids = _safe_json(row.bible_asset_ids_json, [])
        prompts = _safe_json(row.model_prompts_json, {})
        warns = _safe_json(row.lint_warnings_json, [])
        return cls(
            id=row.id,
            plan_version_id=row.plan_version_id,
            order_index=row.order_index,
            beat_label=row.beat_label,
            start_ms=row.start_ms,
            duration_ms=row.duration_ms,
            shot_size=row.shot_size,
            camera_motion=row.camera_motion,
            visual_desc=row.visual_desc,
            narration_text=row.narration_text,
            bible_asset_ids=[str(x) for x in b_ids] if isinstance(b_ids, list) else [],
            keyframe_media_id=row.keyframe_media_id,
            model_prompts={str(k): str(v) for k, v in prompts.items()} if isinstance(prompts, dict) else {},
            lint_warnings=warns if isinstance(warns, list) else [],
            qc_status=row.qc_status,
        )


class CompileShotsRequest(BaseModel):
    auto_fix: bool = True


class CompileShotsResponse(BaseModel):
    plan_version_id: str
    shots: list[ShotRead]
    lint_report: ShootabilityLintReport
    fix_actions: list[str] = Field(default_factory=list)
    ledger_entries: list[CostLedgerRead] = Field(default_factory=list)


class PlanShotsWithLintResponse(BaseModel):
    plan_version_id: str
    shots: list[ShotRead]
    lint_report: ShootabilityLintReport


class LintPreviewRequest(BaseModel):
    shots: list[ShotSpecInput] = Field(..., min_length=1, max_length=60)
    script_text: str = Field(default="", max_length=20000)
    target_duration_ms: int | None = Field(default=None, ge=1000, le=600000)
    apply_auto_fix: bool = False


class LintPreviewResponse(BaseModel):
    ad_law_warnings: list[AdLawWarning] = Field(default_factory=list)
    lint_report_before: ShootabilityLintReport
    fixed_shots: list[ShotSpecInput] | None = None
    lint_report_after: ShootabilityLintReport | None = None
    fix_actions: list[str] = Field(default_factory=list)


def _get_project_or_404(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise NotFoundError("制片项目", project_id)
    return project


def _get_plan_or_404(db: Session, project_id: str, version_id: str) -> PlanVersion:
    pv = db.get(PlanVersion, version_id)
    if not pv or pv.project_id != project_id:
        raise NotFoundError("策划版本快照", version_id)
    return pv


def _count_shots_by_plan(db: Session, plan_ids: list[str]) -> dict[str, int]:
    if not plan_ids:
        return {}
    rows = db.execute(
        select(Shot.plan_version_id, func.count(Shot.id))
        .where(Shot.plan_version_id.in_(plan_ids))
        .group_by(Shot.plan_version_id)
    ).all()
    return {str(pid): int(cnt) for pid, cnt in rows}


@router.post("/strategize", response_model=StrategizeResponse, summary="专家 1 · 制片策略师诊断（缺口 ≤ 3 问 + 三档预算预估）")
async def run_strategist(
    project_id: str,
    payload: StrategizeRequest,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> StrategizeResponse:
    project = _get_project_or_404(db, project_id)
    diagnosis, ledgers = await run_strategist_expert(
        db,
        project=project,
        gateway=gateway,
        extra_notes=payload.extra_notes,
    )
    return StrategizeResponse(
        diagnosis=diagnosis,
        ledger_entries=[CostLedgerRead.from_orm_obj(r) for r in ledgers],
    )


@router.post(
    "/generate",
    response_model=PlanGenerateResponse,
    status_code=status.HTTP_201_CREATED,
    summary="专家 2 · 平台编剧生成 3 差异化方向与新不可变版本快照（自动广告法扫描）",
)
async def generate_plan(
    project_id: str,
    payload: PlanGenerateRequest,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> PlanGenerateResponse:
    project = _get_project_or_404(db, project_id)
    pv, _warnings, ledgers = await generate_plan_version(
        db,
        project=project,
        gateway=gateway,
        direction_index=payload.direction_index,
        custom_instruction=payload.custom_instruction,
    )
    return PlanGenerateResponse(
        plan=PlanVersionRead.from_orm_obj(pv, active_id=project.active_plan_version_id, shot_count=0),
        project=ProjectRead.from_orm_obj(project),
        ledger_entries=[CostLedgerRead.from_orm_obj(r) for r in ledgers],
    )


@router.get("", response_model=list[PlanVersionRead], summary="列出项目全部不可变策划脚本版本快照")
def list_plans(project_id: str, db: Session = Depends(get_db)) -> list[PlanVersionRead]:
    project = _get_project_or_404(db, project_id)
    rows = (
        db.execute(
            select(PlanVersion)
            .where(PlanVersion.project_id == project.id)
            .order_by(PlanVersion.version_no.desc())
        )
        .scalars()
        .all()
    )
    counts = _count_shots_by_plan(db, [r.id for r in rows])
    return [
        PlanVersionRead.from_orm_obj(r, active_id=project.active_plan_version_id, shot_count=counts.get(r.id, 0))
        for r in rows
    ]


@router.post(
    "/manual",
    response_model=PlanVersionRead,
    status_code=status.HTTP_201_CREATED,
    summary="手工编辑脚本并派生全新不可变版本快照（自动广告法实时扫描）",
)
def save_manual_plan(
    project_id: str,
    payload: PlanManualRevisionRequest,
    db: Session = Depends(get_db),
) -> PlanVersionRead:
    project = _get_project_or_404(db, project_id)
    base = _get_plan_or_404(db, project_id, payload.base_version_id) if payload.base_version_id else None
    pv, _warns = save_manual_plan_revision(
        db,
        project=project,
        script_text=payload.script_text,
        direction_index=payload.direction_index,
        base_version=base,
        created_by="user",
    )
    return PlanVersionRead.from_orm_obj(pv, active_id=project.active_plan_version_id, shot_count=0)


@router.post(
    "/{version_id}/sanitize-ad-law",
    response_model=PlanSanitizeResponse,
    summary="一键清洗脚本中命中的《广告法》红线词并派生合规新快照",
)
def sanitize_plan_ad_law(
    project_id: str,
    version_id: str,
    db: Session = Depends(get_db),
) -> PlanSanitizeResponse:
    project = _get_project_or_404(db, project_id)
    pv = _get_plan_or_404(db, project_id, version_id)
    san = auto_sanitize_ad_law_text(pv.script_text)
    if san.replaced_count == 0:
        counts = _count_shots_by_plan(db, [pv.id])
        return PlanSanitizeResponse(
            plan=PlanVersionRead.from_orm_obj(pv, active_id=project.active_plan_version_id, shot_count=counts.get(pv.id, 0)),
            replaced_count=0,
            warnings_before_count=0,
            warnings_after_count=0,
        )

    new_pv, after_warns = save_manual_plan_revision(
        db,
        project=project,
        script_text=san.sanitized_text,
        direction_index=pv.direction_index,
        base_version=pv,
        created_by="ad_law_sanitizer",
    )
    return PlanSanitizeResponse(
        plan=PlanVersionRead.from_orm_obj(new_pv, active_id=project.active_plan_version_id, shot_count=0),
        replaced_count=san.replaced_count,
        warnings_before_count=len(san.warnings_before),
        warnings_after_count=len(after_warns),
    )


@router.post(
    "/{version_id}/rollback",
    response_model=PlanVersionRead,
    summary="一键无损回滚激活策划版本至指定历史快照",
)
def rollback_plan(
    project_id: str,
    version_id: str,
    db: Session = Depends(get_db),
) -> PlanVersionRead:
    project = _get_project_or_404(db, project_id)
    target = rollback_plan_version(db, project=project, target_version_id=version_id)
    counts = _count_shots_by_plan(db, [target.id])
    return PlanVersionRead.from_orm_obj(
        target,
        active_id=project.active_plan_version_id,
        shot_count=counts.get(target.id, 0),
    )


@router.post(
    "/{version_id}/compile-shots",
    response_model=CompileShotsResponse,
    summary="专家 3 · 视觉导演将策划脚本编译为 2–5 秒原子分镜 + 4 模型方言 Prompt + 10 规则全检",
)
async def compile_shots(
    project_id: str,
    version_id: str,
    payload: CompileShotsRequest,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> CompileShotsResponse:
    project = _get_project_or_404(db, project_id)
    pv = _get_plan_or_404(db, project_id, version_id)
    saved, report, fix_log, ledgers = await compile_visual_director_shots(
        db,
        project=project,
        plan_version=pv,
        gateway=gateway,
        auto_fix=payload.auto_fix,
    )
    return CompileShotsResponse(
        plan_version_id=pv.id,
        shots=[ShotRead.from_orm_obj(s) for s in saved],
        lint_report=report,
        fix_actions=fix_log,
        ledger_entries=[CostLedgerRead.from_orm_obj(r) for r in ledgers],
    )


@router.get(
    "/{version_id}/shots",
    response_model=PlanShotsWithLintResponse,
    summary="获取指定策划版本的原子分镜清单与实时 10 条可拍性 Linter 报告",
)
def list_plan_shots(
    project_id: str,
    version_id: str,
    db: Session = Depends(get_db),
) -> PlanShotsWithLintResponse:
    project = _get_project_or_404(db, project_id)
    pv = _get_plan_or_404(db, project_id, version_id)
    rows = (
        db.execute(select(Shot).where(Shot.plan_version_id == pv.id).order_by(Shot.order_index.asc()))
        .scalars()
        .all()
    )
    specs = load_plan_shots_as_specs(db, pv.id)
    bible_map = _load_project_bible_map(db, project)
    align = get_audio_alignment_state(db, pv)
    effective_target_ms = align.audio_duration_ms if (align and align.audio_duration_ms > 0) else project.target_duration_ms
    report = run_shootability_linter(
        specs,
        blueprint_type=project.blueprint_type,
        target_duration_ms=effective_target_ms,
        bible_assets_by_id=bible_map,
    )
    return PlanShotsWithLintResponse(
        plan_version_id=pv.id,
        shots=[ShotRead.from_orm_obj(r) for r in rows],
        lint_report=report,
    )


@router.post(
    "/{version_id}/autofix-shots",
    response_model=CompileShotsResponse,
    summary="对当前策划版本的已落盘分镜执行一键可拍性自动修复并写回",
)
def autofix_shots_route(
    project_id: str,
    version_id: str,
    db: Session = Depends(get_db),
) -> CompileShotsResponse:
    project = _get_project_or_404(db, project_id)
    pv = _get_plan_or_404(db, project_id, version_id)
    saved, report, fix_log = autofix_persisted_plan_shots(db, project=project, plan_version=pv)
    return CompileShotsResponse(
        plan_version_id=pv.id,
        shots=[ShotRead.from_orm_obj(s) for s in saved],
        lint_report=report,
        fix_actions=fix_log,
        ledger_entries=[],
    )


@router.post(
    "/lint-preview",
    response_model=LintPreviewResponse,
    summary="10 条可拍性 Linter & 广告法红队沙盒扫描/自动修复预览（无副作用）",
)
def lint_preview(
    project_id: str,
    payload: LintPreviewRequest,
    db: Session = Depends(get_db),
) -> LintPreviewResponse:
    project = _get_project_or_404(db, project_id)
    bible_map = _load_project_bible_map(db, project)
    target_ms = payload.target_duration_ms or project.target_duration_ms

    ad_warns = scan_ad_law(payload.script_text) if payload.script_text else []
    report_before = run_shootability_linter(
        payload.shots,
        blueprint_type=project.blueprint_type,
        target_duration_ms=target_ms,
        bible_assets_by_id=bible_map,
    )

    fixed_shots: list[ShotSpecInput] | None = None
    report_after: ShootabilityLintReport | None = None
    fix_actions: list[str] = []

    if payload.apply_auto_fix:
        fixed_shots, fix_actions = auto_fix_shots(
            payload.shots,
            blueprint_type=project.blueprint_type,
            target_duration_ms=target_ms,
            bible_assets_by_id=bible_map,
            aspect_ratio=project.aspect_ratio,
        )
        report_after = run_shootability_linter(
            fixed_shots,
            blueprint_type=project.blueprint_type,
            target_duration_ms=target_ms,
            bible_assets_by_id=bible_map,
        )

    return LintPreviewResponse(
        ad_law_warnings=ad_warns,
        lint_report_before=report_before,
        fixed_shots=fixed_shots,
        lint_report_after=report_after,
        fix_actions=fix_actions,
    )
