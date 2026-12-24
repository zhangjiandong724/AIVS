from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.comfyui_video_workflows import compile_wan_video_workflow_graph
from app.core.drama_studio import (
    DramaGenerationChannel,
    bootstrap_drama_episode,
    get_drama_studio_overview,
    load_drama_state,
    save_drama_state,
)
from app.core.errors import ConflictError, NotFoundError
from app.core.job_engine import JobEngine
from app.deps import get_db, get_job_engine, get_provider_gateway
from app.models.domain import Project
from app.providers.billing import BillableProviderGateway

router = APIRouter(prefix="/api/v1/projects/{project_id}/drama", tags=["aivs-4.0-drama-studio"])


class DramaBootstrapRequest(BaseModel):
    premise: str = Field(default="", max_length=2000)
    episode_no: int = Field(default=1, ge=1, le=200)


class DramaCharacterPatchRequest(BaseModel):
    name: str | None = None
    role_title: str | None = None
    appearance_anchor_en: str | None = None
    voice_id: str | None = None
    voice_label: str | None = None
    view_front_media_id: str | None = None
    view_closeup_media_id: str | None = None
    view_side_media_id: str | None = None
    view_detail_media_id: str | None = None
    locked: bool | None = None


class DramaShotPatchRequest(BaseModel):
    duration_ms: int | None = Field(default=None, ge=1800, le=8000)
    shot_size: str | None = None
    camera_angle: str | None = None
    camera_motion: str | None = None
    staging_axis: str | None = None
    action_start: str | None = None
    action_middle: str | None = None
    action_end: str | None = None
    speaker_character_id: str | None = None
    speaker_name: str | None = None
    dialogue: str | None = None
    sfx_cue: str | None = None
    first_frame_prompt: str | None = None
    negative_prompt: str | None = None
    video_motion_prompt: str | None = None
    generation_channel: DramaGenerationChannel | None = None
    first_frame_media_id: str | None = None
    director3d_ref_media_id: str | None = None
    selected_video_take_id: str | None = None
    trim_in_ms: int | None = Field(default=None, ge=0)
    trim_out_ms: int | None = Field(default=None, ge=500)
    transition_out: Literal["cut", "crossfade_200ms", "flash_black_150ms"] | None = None


class DramaGenerateVideosRequest(BaseModel):
    shot_ids: list[str] | None = None
    allow_local_fallback: bool = True


class DramaGenerateKeyframesRequest(BaseModel):
    overwrite_existing: bool = False


class DramaGenerateVoicesRequest(BaseModel):
    shot_ids: list[str] | None = None
    overwrite_existing: bool = True


class DramaFullAutoRequest(BaseModel):
    overwrite_voices: bool = True
    allow_local_fallback: bool = True


def _get_project_or_404(db: Session, project_id: str) -> Project:
    proj = db.get(Project, project_id)
    if not proj:
        raise NotFoundError("制片项目", project_id)
    return proj


@router.get("", summary="获取 AIVS 4.0 真短剧全流程制片工坊总览（角色资产、分场站位、10字段分镜、双轨状态与剪片成片）")
def read_drama_studio(
    project_id: str,
    request: Request,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    return get_drama_studio_overview(db, project=project, settings=request.app.state.settings, gateway=gateway)


@router.post(
    "/bootstrap",
    status_code=status.HTTP_201_CREATED,
    summary="按 GitHub 成熟短剧 SOP 一键建剧（分场多角色对白 + 开场站位 Staging + 角色/场景/道具库 + 逐镜10字段提示词卡）",
)
async def run_drama_bootstrap(
    project_id: str,
    payload: DramaBootstrapRequest,
    request: Request,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    await bootstrap_drama_episode(
        db,
        project=project,
        settings=request.app.state.settings,
        gateway=gateway,
        premise=payload.premise,
        episode_no=payload.episode_no,
    )
    return get_drama_studio_overview(db, project=project, settings=request.app.state.settings, gateway=gateway)


@router.patch("/characters/{char_id}", summary="更新短剧角色资产（多视图锚定图、外貌锚定词与专属中文声线）")
def patch_drama_character(
    project_id: str,
    char_id: str,
    payload: DramaCharacterPatchRequest,
    request: Request,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    state = load_drama_state(request.app.state.settings, project)
    if not state:
        raise ConflictError("请先初始化短剧制片工坊。")
    target = next((c for c in state.characters if c.id == char_id), None)
    if not target:
        raise NotFoundError("短剧角色资产", char_id)

    for field in (
        "name",
        "role_title",
        "appearance_anchor_en",
        "voice_id",
        "voice_label",
        "view_front_media_id",
        "view_closeup_media_id",
        "view_side_media_id",
        "view_detail_media_id",
        "locked",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(target, field, val)
    save_drama_state(request.app.state.settings, state)
    return get_drama_studio_overview(db, project=project, settings=request.app.state.settings, gateway=gateway)


@router.patch("/shots/{shot_id}", summary="编辑短剧分镜 10 字段细节提示词、双轨生成通道、首帧锚图或剪片入出点")
def patch_drama_shot(
    project_id: str,
    shot_id: str,
    payload: DramaShotPatchRequest,
    request: Request,
    db: Session = Depends(get_db),
    gateway: BillableProviderGateway = Depends(get_provider_gateway),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    state = load_drama_state(request.app.state.settings, project)
    if not state:
        raise ConflictError("请先初始化短剧制片工坊。")
    shot = next((s for s in state.shots if s.shot_id == shot_id), None)
    if not shot:
        raise NotFoundError("短剧分镜", shot_id)

    for field in (
        "duration_ms",
        "shot_size",
        "camera_angle",
        "camera_motion",
        "staging_axis",
        "action_start",
        "action_middle",
        "action_end",
        "speaker_character_id",
        "speaker_name",
        "dialogue",
        "sfx_cue",
        "first_frame_prompt",
        "negative_prompt",
        "video_motion_prompt",
        "generation_channel",
        "first_frame_media_id",
        "director3d_ref_media_id",
        "selected_video_take_id",
        "trim_in_ms",
        "trim_out_ms",
        "transition_out",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(shot, field, val)
    save_drama_state(request.app.state.settings, state)
    return get_drama_studio_overview(db, project=project, settings=request.app.state.settings, gateway=gateway)


@router.get(
    "/shots/{shot_id}/comfyui-workflow",
    summary="导出单镜标准 ComfyUI-WanVideoWrapper (Wan2.1/2.2 I2V/T2V + RTX 4080 Block Swap) 工作流 JSON",
)
def export_shot_comfyui_workflow(
    project_id: str,
    shot_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    state = load_drama_state(request.app.state.settings, project)
    if not state:
        raise ConflictError("请先初始化短剧制片工坊。")
    shot = next((s for s in state.shots if s.shot_id == shot_id), None)
    if not shot:
        raise NotFoundError("短剧分镜", shot_id)
    mode = shot.generation_channel if shot.generation_channel in ("comfyui_i2v", "comfyui_t2v", "director3d_ref") else "comfyui_i2v"
    wf = compile_wan_video_workflow_graph(
        mode=mode,  # type: ignore[arg-type]
        prompt=shot.video_motion_prompt,
        negative_prompt=shot.negative_prompt,
        width=480 if project.aspect_ratio != "16:9" else 832,
        height=832 if project.aspect_ratio != "16:9" else 480,
        num_frames=max(33, min(81, int(round((shot.duration_ms / 1000.0) * 16)))),
    )
    return {
        "shot_id": shot.shot_id,
        "shot_no": shot.shot_no,
        "mode": mode,
        "workflow_graph": wf,
    }


@router.post(
    "/generate-keyframes",
    status_code=status.HTTP_202_ACCEPTED,
    summary="调用本机 ComfyUI Qwen-Image 2.1 一键生成角色定妆图 + 逐镜保脸独立电影首帧",
)
def submit_drama_keyframes_generation(
    project_id: str,
    payload: DramaGenerateKeyframesRequest,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    job = job_engine.enqueue(
        job_type="drama_generate_keyframes",
        project_id=project.id,
        requires_local_gpu=False,
        payload={
            "project_id": project.id,
            "overwrite_existing": payload.overwrite_existing,
        },
        max_retries=0,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "project_id": project.id,
        "sse_url": f"/api/v1/jobs/events?job_id={job.id}",
    }


@router.post(
    "/generate-videos",
    status_code=status.HTTP_202_ACCEPTED,
    summary="双轨派发短剧分镜视频资产生成（ComfyUI Wan2.2 I2V/T2V / 3D 导演台 / 云端聚合站）",
)
def submit_drama_video_generation(
    project_id: str,
    payload: DramaGenerateVideosRequest,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    job = job_engine.enqueue(
        job_type="drama_generate_videos",
        project_id=project.id,
        requires_local_gpu=False,
        payload={
            "project_id": project.id,
            "shot_ids": payload.shot_ids,
            "allow_local_fallback": payload.allow_local_fallback,
        },
        max_retries=0,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "project_id": project.id,
        "sse_url": f"/api/v1/jobs/events?job_id={job.id}",
    }


@router.post(
    "/generate-voices",
    status_code=status.HTTP_202_ACCEPTED,
    summary="全自动多角色情绪配音工坊（Edge-TTS 神经网络声线 + 自动语速情绪 + 音量门禁质检落盘）",
)
def submit_drama_voices_generation(
    project_id: str,
    payload: DramaGenerateVoicesRequest,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    job = job_engine.enqueue(
        job_type="drama_generate_voices",
        project_id=project.id,
        requires_local_gpu=False,
        payload={
            "project_id": project.id,
            "shot_ids": payload.shot_ids,
            "overwrite_existing": payload.overwrite_existing,
        },
        max_retries=0,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "project_id": project.id,
        "sse_url": f"/api/v1/jobs/events?job_id={job.id}",
    }


@router.post(
    "/run-full-auto",
    status_code=status.HTTP_202_ACCEPTED,
    summary="一键全自动一条龙短剧制片（自动补齐首帧 + 自动双轨真视频 + 自动多角色情绪配音 + 无串音精剪成剧）",
)
def submit_drama_full_auto_pipeline(
    project_id: str,
    payload: DramaFullAutoRequest,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    job = job_engine.enqueue(
        job_type="drama_full_auto_pipeline",
        project_id=project.id,
        requires_local_gpu=False,
        payload={
            "project_id": project.id,
            "overwrite_voices": payload.overwrite_voices,
            "allow_local_fallback": payload.allow_local_fallback,
        },
        max_retries=0,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "project_id": project.id,
        "sse_url": f"/api/v1/jobs/events?job_id={job.id}",
    }


@router.post(
    "/assemble",
    status_code=status.HTTP_202_ACCEPTED,
    summary="从视频资产池剪片合成真正多角色对白短剧成片 MP4（分角色声线 + 场景音效 + 史诗 BGM 闪避 + 电影字幕）",
)
def submit_drama_episode_assembly(
    project_id: str,
    db: Session = Depends(get_db),
    job_engine: JobEngine = Depends(get_job_engine),
) -> dict[str, Any]:
    project = _get_project_or_404(db, project_id)
    job = job_engine.enqueue(
        job_type="drama_assemble_episode",
        project_id=project.id,
        requires_local_gpu=False,
        payload={"project_id": project.id},
        max_retries=0,
    )
    return {
        "job_id": job.id,
        "status": job.status,
        "project_id": project.id,
        "sse_url": f"/api/v1/jobs/events?job_id={job.id}",
    }
