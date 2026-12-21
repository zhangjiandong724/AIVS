from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.comfyui_workflows import (
    COMFYUI_WORKFLOW_CATALOG,
    LIGHTING_PRESETS,
    LightingPresetId,
    WorkflowTemplateId,
    compile_comfyui_workflow_graph,
    probe_comfyui_server,
)
from app.core.errors import NotFoundError
from app.core.job_engine import JobEngine
from app.core.vram_arbiter import MODEL_VRAM_BUDGETS, VRAMLeaseManager
from app.deps import get_db, get_job_engine, get_vram_arbiter
from app.models.domain import MediaFile, Project

router = APIRouter(prefix="/api/v1/gpu", tags=["gpu-vram-comfyui"])


class ComfyRenderRequest(BaseModel):
    project_id: str | None = None
    shot_id: str | None = None
    template_id: WorkflowTemplateId = "iclight_product_relight"
    prompt: str = Field(..., min_length=2, max_length=1500)
    anchor_media_id: str | None = None
    lighting_preset: LightingPresetId = "obsidian_gold"
    width: int = Field(default=720, ge=256, le=2048)
    height: int = Field(default=1280, ge=256, le=2048)
    seed: int = Field(default=42026, ge=0, le=2147483647)
    steps: int | None = Field(default=None, ge=4, le=50)
    cfg: float | None = Field(default=None, ge=1.0, le=12.0)
    identity_weight: float = Field(default=0.85, ge=0.2, le=1.0)
    strict_vram_check: bool = False


class StressTestRequest(BaseModel):
    project_id: str | None = None
    task_count: int = Field(default=10, ge=2, le=16)
    hold_ms_per_task: int = Field(default=80, ge=20, le=1000)


class VRAMGuardProbeRequest(BaseModel):
    model_family: str = "comfyui_iclight_relight"
    required_vram_gb: float = Field(..., gt=0.1, le=64.0)
    strict_vram_check: bool = True


@router.get("/status", summary="获取 RTX 4080 显存仲裁状态、ComfyUI 节点健康与模型预算表")
def get_gpu_studio_status(
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
    job_engine: JobEngine = Depends(get_job_engine),
) -> dict[str, Any]:
    arb_status = vram_arbiter.get_status()
    comfy_status = probe_comfyui_server(vram_arbiter.settings.comfyui_base_url)
    queue_status = job_engine.get_queue_status()
    return {
        **arb_status,
        "comfyui": comfy_status,
        "job_queue": {
            "gpu_concurrency_limit": queue_status["gpu_concurrency_limit"],
            "active_gpu_job_id": queue_status["active_gpu_job_id"],
            "queued_gpu": queue_status["queued_gpu"],
            "gpu_peak_concurrency_observed": queue_status["gpu_peak_concurrency_observed"],
        },
    }


@router.post("/vram/free", summary="立即执行 RTX 4080 显存回收（ComfyUI /free + GC + CUDA Cache）")
def free_gpu_vram(
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> dict[str, Any]:
    return vram_arbiter.force_free_vram(reason="manual_free")


@router.post("/vram/guard-probe", summary="红队显存防爆探针：验证超上限或不足显存被 409 硬拦截防 CUDA OOM")
def probe_vram_oom_guard(
    payload: VRAMGuardProbeRequest,
    vram_arbiter: VRAMLeaseManager = Depends(get_vram_arbiter),
) -> dict[str, Any]:
    lease = vram_arbiter.acquire_sync(
        model_family=payload.model_family,
        required_vram_gb=payload.required_vram_gb,
        strict_vram_check=payload.strict_vram_check,
    )
    after = vram_arbiter.release_sync(lease, post_cleanup=True)
    return {
        "allowed": True,
        "lease_id": lease.lease_id,
        "model_family": payload.model_family,
        "required_vram_gb": payload.required_vram_gb,
        "vram_free_after_mib": after.vram_free_mib,
    }


@router.get("/comfyui/templates", summary="列出 ComfyUI 三大商业工作流模板（Flux / PulID / IC-Light）与光影预设")
def list_comfyui_templates(
    preview_template: WorkflowTemplateId = "iclight_product_relight",
    lighting_preset: LightingPresetId = "obsidian_gold",
) -> dict[str, Any]:
    sample_graph = compile_comfyui_workflow_graph(
        template_id=preview_template,
        prompt="AURORA X1 matte black brushed titanium espresso machine on obsidian pedestal",
        lighting_preset=lighting_preset,
    )
    return {
        "templates": [asdict(spec) for spec in COMFYUI_WORKFLOW_CATALOG.values()],
        "lighting_presets": [
            {"id": k, "label": v["label"], "prompt_suffix": v["prompt_suffix"]}
            for k, v in LIGHTING_PRESETS.items()
        ],
        "preview_template_id": preview_template,
        "preview_workflow_graph": sample_graph,
    }


@router.post(
    "/comfyui/render",
    status_code=status.HTTP_202_ACCEPTED,
    summary="提交本地 RTX 4080 独占 ComfyUI 渲染 / 商业产品重打光任务（¥0 云费 + SSE 进度）",
)
def submit_comfyui_render(
    payload: ComfyRenderRequest,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
) -> dict[str, Any]:
    if payload.project_id:
        if not db.get(Project, payload.project_id):
            raise NotFoundError("制片项目", payload.project_id)
    if payload.anchor_media_id:
        mf = db.get(MediaFile, payload.anchor_media_id)
        if not mf:
            raise NotFoundError("圣经参考锚图", payload.anchor_media_id)

    job = job_engine.enqueue(
        job_type="comfyui_studio_render",
        project_id=payload.project_id,
        requires_local_gpu=True,
        payload=payload.model_dump(),
        max_retries=1,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "template_id": payload.template_id,
        "requires_local_gpu": True,
        "marginal_cost_cny": 0.0,
        "sse_url": f"/api/v1/jobs/events?job_id={job.id}",
    }


MIXED_STRESS_SEQUENCE: list[str] = [
    "comfyui_flux_fp8",
    "whisperx_large_v3",
    "comfyui_iclight_relight",
    "esrgan_4k_upscale",
    "rife_60fps_interp",
    "comfyui_pulid_face",
    "demucs_htdemucs",
    "cosyvoice2_tts",
    "esrgan_4k_upscale",
    "comfyui_flux_fp8",
]


@router.post(
    "/stress-test",
    status_code=status.HTTP_202_ACCEPTED,
    summary="提交 10 任务混合重型 GPU 压测队列（验证 RTX 4080 单卡串行互斥 0 OOM + 显存回落基线）",
)
def submit_gpu_stress_test(
    payload: StressTestRequest,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
) -> dict[str, Any]:
    if payload.project_id and not db.get(Project, payload.project_id):
        raise NotFoundError("制片项目", payload.project_id)

    batch_jobs: list[dict[str, Any]] = []
    for i in range(payload.task_count):
        family = MIXED_STRESS_SEQUENCE[i % len(MIXED_STRESS_SEQUENCE)]
        budget = MODEL_VRAM_BUDGETS[family]
        job = job_engine.enqueue(
            job_type="vram_stress_workload",
            project_id=payload.project_id,
            requires_local_gpu=True,
            payload={
                "sequence_index": i + 1,
                "total_in_batch": payload.task_count,
                "model_family": family,
                "label": budget.label,
                "hold_ms": payload.hold_ms_per_task,
            },
            max_retries=0,
        )
        batch_jobs.append(
            {
                "job_id": job.id,
                "sequence_index": i + 1,
                "model_family": family,
                "label": budget.label,
                "required_vram_gb": budget.required_vram_gb,
            }
        )

    return {
        "submitted_count": len(batch_jobs),
        "gpu_concurrency_limit": 1,
        "jobs": batch_jobs,
    }
