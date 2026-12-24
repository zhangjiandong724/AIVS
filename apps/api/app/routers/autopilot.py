from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.autopilot_orchestrator import (
    AutopilotStageId,
    load_autopilot_state,
    save_autopilot_state,
)
from app.core.errors import NotFoundError
from app.core.job_engine import JobEngine
from app.deps import get_db, get_job_engine
from app.models.domain import Project

router = APIRouter(prefix="/api/v1/projects/{project_id}/autopilot", tags=["aivs-3.1-autopilot"])


class AutopilotRunRequest(BaseModel):
    seed_prompt: str = Field(default="", max_length=2500, description="一句话创意或核心主题提示词")
    mode: Literal["full_to_animatic", "single_stage"] = "full_to_animatic"
    target_stage: AutopilotStageId | None = None
    enable_web_search: bool = True
    auto_lock_bible: bool = True
    generate_bible_images: bool = True


class AutopilotDossierPatchRequest(BaseModel):
    seed_prompt: str | None = Field(default=None, max_length=2500)
    core_premise: str | None = Field(default=None, max_length=600)
    master_style_prompt: str | None = Field(default=None, max_length=900)
    visual_authenticity_rules: list[str] | None = None
    forbidden_anachronisms: list[str] | None = None


def _get_project_or_404(db: Session, project_id: str) -> Project:
    proj = db.get(Project, project_id)
    if not proj:
        raise NotFoundError("制片项目", project_id)
    return proj


@router.get("", summary="获取项目 AI 全自动制片总控 5 阶段实时状态与全部阶段产物")
def get_autopilot_overview(
    project_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    rec = load_autopilot_state(db, request.app.state.settings, project)
    return rec.model_dump()


@router.post(
    "/run",
    status_code=status.HTTP_202_ACCEPTED,
    summary="启动 AI 全自动制片总控流水线（联网搜资料 → 扩写提示词与剧本 → 自动建圣经 → 分镜与四模型 Prompt → 动态预演）",
)
def trigger_autopilot_run(
    project_id: str,
    payload: AutopilotRunRequest,
    request: Request,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    rec = load_autopilot_state(db, request.app.state.settings, project)
    if payload.seed_prompt.strip():
        rec.seed_prompt = payload.seed_prompt.strip()
        save_autopilot_state(request.app.state.settings, rec)

    job = job_engine.enqueue(
        job_type="autopilot_run",
        project_id=project.id,
        requires_local_gpu=False,
        payload={
            "project_id": project.id,
            "seed_prompt": payload.seed_prompt.strip() or rec.seed_prompt or project.brief_text or project.title,
            "mode": payload.mode,
            "target_stage": payload.target_stage,
            "enable_web_search": payload.enable_web_search,
            "auto_lock_bible": payload.auto_lock_bible,
            "generate_bible_images": payload.generate_bible_images,
        },
        max_retries=0,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "project_id": project.id,
        "mode": payload.mode,
        "target_stage": payload.target_stage,
        "sse_url": f"/api/v1/jobs/events?job_id={job.id}",
    }


@router.patch("/dossier", summary="手动微调 Stage 1 考据白皮书或全局电影风格提示词（供后续阶段重跑）")
def patch_autopilot_dossier(
    project_id: str,
    payload: AutopilotDossierPatchRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    rec = load_autopilot_state(db, request.app.state.settings, project)
    if payload.seed_prompt is not None:
        rec.seed_prompt = payload.seed_prompt.strip()
    if rec.dossier is not None:
        if payload.core_premise is not None:
            rec.dossier.core_premise = payload.core_premise.strip()
        if payload.master_style_prompt is not None:
            rec.dossier.master_style_prompt = payload.master_style_prompt.strip()
        if payload.visual_authenticity_rules is not None:
            rec.dossier.visual_authenticity_rules = [x.strip() for x in payload.visual_authenticity_rules if x.strip()]
        if payload.forbidden_anachronisms is not None:
            rec.dossier.forbidden_anachronisms = [x.strip() for x in payload.forbidden_anachronisms if x.strip()]
    save_autopilot_state(request.app.state.settings, rec)
    return rec.model_dump()
